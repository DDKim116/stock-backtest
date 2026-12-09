"""v2b 분할 매수 · 분할 매도 비교.

  python -m sbt.data.cli split-test

같은 v2b 신호(신호 다음날 시가 진입)에 사는 방법 · 파는 방법만 바꿔 본다.
- 1회 예산(계좌 10%, 최대 2천만)은 진입일에 통째로 잡아 둔다. 안 채워진 분할분은 현금으로 논다(보수적).
- 일봉만 있으므로 같은 날 여러 가격이 닿으면 나쁜 쪽부터: 추가 매수 → 손절 → 목표 순서.
- 갭: 시가가 이미 손절선 아래면 시가에 손절, 목표 위면 시가에 익절, 지정가 매수보다 낮으면 시가에 체결.
- 평단 기준 목표, 손절은 첫 체결가 기준(분할 매수해도 손절선은 그대로).
- 비용은 엔진과 같다(매수 0.015% · 매도 0.015% + 세금 0.2%).
"""
from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import breadth, config
from .data.indices import attach as indices_attach
from .data.panel import Panel
from .engine.run import Runner
from .research import _family_spec
from .research2 import _signals, _sim
from .research7 import V2B
from .research10 import simulate

CAPITAL = 50_000_000
PCT, CAP, DAILY = 0.10, 20_000_000, 10
D = 5  # 보유기간 (체결일 + 5거래일, 마지막 날 종가 정리)


@dataclass
class V:
    name: str
    buys: list = field(default_factory=lambda: [(1.0, "open", 0.0)])  # (예산 비율, 방식, 첫 체결가 대비 %)
    outs: list = field(default_factory=lambda: [(1.0, 10.0)])  # (처음 수량 대비 비율, 평단 대비 목표 %) · 나머지는 만기 종가
    stop: float = 7.0  # 첫 체결가 대비 %
    be_after: bool = False  # 첫 익절 뒤 남은 수량 손절선을 평단으로


VARIANTS = [
    V("1 기본 (시가 전량 · +10 / −7 / 5일)"),
    V("2 반반: 시가 50 + −3% 지정가 50", buys=[(0.5, "open", 0), (0.5, "lim", -3)]),
    V("3 반반: 시가 50 + −5% 지정가 50", buys=[(0.5, "open", 0), (0.5, "lim", -5)]),
    V("4 3분할: 시가 · −3% · −6% (손절 −7)", buys=[(1 / 3, "open", 0), (1 / 3, "lim", -3), (1 / 3, "lim", -6)]),
    V("5 3분할: 시가 · −3% · −6% (손절 −10)", buys=[(1 / 3, "open", 0), (1 / 3, "lim", -3), (1 / 3, "lim", -6)],
      stop=10),
    V("6 코너스식: 시가 50 + 첫날 종가가 더 낮으면 종가 50", buys=[(0.5, "open", 0), (0.5, "loc_lower", 0)]),
    V("7 분할 익절: +5% 절반 · +10% 절반", outs=[(0.5, 5), (0.5, 10)]),
    V("8 +5% 절반 익절 뒤 나머지 본전 손절", outs=[(0.5, 5), (0.5, 10)], be_after=True),
    V("9 +5% 1/3 · +10% 1/3 · 나머지 만기", outs=[(1 / 3, 5), (1 / 3, 10)]),
    V("10 목표 없이 만기 종가 (손절만)", outs=[]),
    V("11 불타기: 시가 50 + +3% 돌파 50", buys=[(0.5, "open", 0), (0.5, "stopbuy", 3)]),
    V("12 반반 −3% + 분할 익절 +5/+10", buys=[(0.5, "open", 0), (0.5, "lim", -3)], outs=[(0.5, 5), (0.5, 10)]),
]


def play(o, h, lo, c, v: V, bc: float, sk: float):
    """한 거래. 반환 (예산 대비 수익률 %, 투입 비율, 청산일 인덱스 또는 -1(데이터 끝까지 안 끝남))."""
    n = int(np.isfinite(c).sum())
    p0 = o[0]
    if not (p0 > 0):
        return None
    spent = got = 0.0
    sh = 0.0  # 보유 수량 (예산 1 기준)
    sh0 = 0.0  # 산 수량 합 (익절 비율 기준)
    cost_sum = 0.0  # 평단 계산용 (가격 × 수량)
    pend = []  # [비율, 방식, 가격]
    for frac, kind, x in v.buys:
        if kind == "open":
            q = frac / (p0 * bc)
            sh += q
            sh0 += q
            spent += frac
            cost_sum += q * p0
        else:
            pend.append([frac, kind, p0 * (1 + x / 100)])
    outs = [[f, t, False] for f, t in v.outs]
    stop = p0 * (1 - v.stop / 100)

    def buy(frac, price):
        nonlocal sh, sh0, spent, cost_sum
        q = frac / (price * bc)
        sh += q
        sh0 += q
        spent += frac
        cost_sum += q * price

    def sell(q, price):
        nonlocal sh, got
        q = min(q, sh)
        sh -= q
        got += q * price * sk

    for k in range(min(n, D + 1)):
        ok, hk, lk, ck = o[k], h[k], lo[k], c[k]
        last = k == D
        # 1) 추가 매수 (지정가 · 돌파) — 시가 체결일(0)은 장중만
        for pnd in pend:
            frac, kind, px = pnd
            if frac <= 0 or last and kind != "loc_lower":
                continue
            if kind == "lim" and lk <= px:
                buy(frac, ok if (k > 0 and ok <= px) else px)
                pnd[0] = 0
            elif kind == "stopbuy" and hk >= px:
                buy(frac, ok if (k > 0 and ok >= px) else px)
                pnd[0] = 0
            elif kind == "loc_lower" and k == 1 and ck < p0:
                buy(frac, ck)
                pnd[0] = 0
        if sh <= 0:
            continue
        avg = cost_sum / max(sh0, 1e-12)
        # 2) 손절 (나쁜 쪽 먼저)
        if lk <= stop:
            sell(sh, ok if (k > 0 and ok <= stop) else stop)
            return (got - spent) * 100, spent, k
        # 3) 목표 (분할)
        for out in outs:
            f, t, hit = out
            if hit:
                continue
            tp = avg * (1 + t / 100)
            if hk >= tp:
                sell(f * sh0, ok if (k > 0 and ok >= tp) else tp)
                out[2] = True
                if v.be_after:
                    stop = max(stop, avg)  # 다음 날부터
        if sh <= 1e-12:
            return (got - spent) * 100, spent, k
        if last:
            sell(sh, ck)
            return (got - spent) * 100, spent, k
    return (got - spent) * 100, spent, -1  # 데이터 끝 → 아직 보유


class Shim:
    def __init__(self, code, fill, exit_, ret, done, value):
        self.code, self.fill, self.exit, self.ret, self.done, self.value = code, fill, exit_, ret, done, value


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 신호 계산…")
    spec = _family_spec(V2B, ["코스피", "코스닥"])
    t = _sim(runner, spec, _signals(runner, spec))
    ok = t.fill_row >= 0
    fr = t.fill_row[ok]
    sig = t.sig[ok]
    p = panel
    O, H, L, C = (p.cols[k] for k in ("open", "high", "low", "close"))
    idx = fr[:, None] + np.arange(D + 1)[None, :]
    valid = idx <= p.gend[fr][:, None]
    ii = np.where(valid, idx, 0)
    Om, Hm, Lm, Cm = (np.where(valid, a[ii], np.nan) for a in (O, H, L, C))
    cs = spec.costs
    bc = 1 + (cs.buy_fee_pct + cs.slippage_pct) / 100
    sk = 1 - (cs.sell_fee_pct + cs.sell_tax_pct + cs.slippage_pct) / 100
    code = p.codes[sig].astype(str)
    fill = p.dates[fr]
    v_ = p.cols.get("value")
    value = v_[sig] if v_ is not None else np.zeros(len(sig))
    days = np.unique(p.dates)
    eng_ret = np.where(~np.isin(t.outcome_c[ok], [0, 4]), t.ret_c[ok], np.nan)

    L_ = [f"v2b 분할 매수 · 분할 매도 · {dt.date.today()} · 자본 5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만 · "
          f"2010~ · 비용 차감 · 신호 {len(sig):,}건", ""]
    hdr = (f"  {'방식':<40} {'평균(예산)':>8} {'평균(투입)':>8} {'승률':>5} {'투입':>5} "
           f"{'연 수익':>7} {'2021~':>7} {'최대 낙폭':>8} {'연속 손실':>14}")
    rows = []
    for v in VARIANTS:
        log(v.name + "…")
        ret = np.zeros(len(sig))
        inv = np.zeros(len(sig))
        ex = np.full(len(sig), np.datetime64("NaT"), dtype="datetime64[D]")
        done = np.zeros(len(sig), dtype=bool)
        for i in range(len(sig)):
            r = play(Om[i], Hm[i], Lm[i], Cm[i], v, bc, sk)
            if r is None:
                continue
            ret[i], inv[i], k = r
            if k >= 0:
                done[i] = True
                ex[i] = p.dates[fr[i] + k]
        m = done
        sim = simulate(Shim(code, fill, ex, np.where(done, ret, 0.0), done, value), days, CAPITAL, None, PCT, DAILY, CAP)
        avg_inv = float(np.mean(ret[m] / np.maximum(inv[m], 1e-9))) if m.any() else 0.0
        rows.append((v.name, float(ret[m].mean()), avg_inv, float((ret[m] > 0).mean() * 100),
                     float(inv[m].mean() * 100), sim))
        if v is VARIANTS[0]:
            e = eng_ret[m & np.isfinite(eng_ret)]
            log(f"  확인: 엔진 평균 {np.nanmean(e):+.3f}% · 여기 기본 평균 {ret[m].mean():+.3f}%")
            L_.append(f"확인용: 같은 규칙 엔진 결과 평균 {np.nanmean(e):+.2f}% · 이 계산 {ret[m].mean():+.2f}% "
                      "(거의 같아야 정상)")
            L_.append("")
    L_.append(hdr)
    for name, a, ai, w, iv, s in rows:
        L_.append(f"  {name:<40} {a:>+7.2f}% {ai:>+7.2f}% {w:>4.0f}% {iv:>4.0f}% {s['cagr']:>+6.1f}% "
                  f"{s['oos_cagr'] or 0:>+6.1f}% {s['mdd']:>7.1f}% {s['worst_n']:>3}번 {s['worst_sum'] / 1e4:>7,.0f}만")
    L_ += ["", "해마다 수익률"]
    for name, *_, s in rows:
        yy = [f"{y} {v:+.0f}%" for y, v in s["by_year"].items()]
        L_.append(f"  ■ {name}")
        for k in range(0, len(yy), 9):
            L_.append("    " + "  ".join(yy[k:k + 9]))
    L_ += ["", "읽는 법: 평균(예산) = 1회 예산 대비 거래당 손익 · 평균(투입) = 실제 산 금액 대비 · 투입 = 예산 중 실제로 "
               "산 비율 평균 · 연 수익/최대 낙폭은 계좌 시뮬레이션(실현 손익 기준, research10 과 같은 방식)",
           "일봉만 쓰므로 같은 날 위아래가 다 닿으면 나쁜 쪽(손절)이 먼저 난 걸로 친다 → 분할 익절·지정가 매수가 실제보다 "
           "약간 불리하게 나올 수 있다.",
           f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L_)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"split-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path


def run_freq(dataset: str = "kr", log=print) -> Path:
    """v2b 매수 기회가 1년에 몇 번인지 · 상승장/하락장(코스피 200일선 위/아래) 비교."""
    from .data.indices import load as index_load

    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 신호 계산…")
    spec = _family_spec(V2B, ["코스피", "코스닥"])
    t = _sim(runner, spec, _signals(runner, spec))
    p = panel
    sday = pd.DatetimeIndex(p.dates[t.sig])
    done = ~np.isin(t.outcome_c, [0, 4])
    ret = np.where(done, t.ret_c, np.nan)
    k = index_load("KOSPI").sort_index()
    k.index = pd.to_datetime(k.index)
    ma = k.rolling(200).mean()
    up_day = (k > ma).reindex(sday, method="ffill").to_numpy()
    df = pd.DataFrame({"d": sday, "up": up_day, "ret": ret})
    days = pd.DatetimeIndex(np.unique(p.dates))
    days = days[days >= df["d"].min()]
    reg = (k > ma).reindex(days, method="ffill")
    # 기회 묶음: 신호일 사이가 5거래일 넘게 떨어지면 새 묶음
    sd = np.unique(df["d"].to_numpy())
    pos = np.searchsorted(days.to_numpy(), sd)
    ep_start = np.r_[True, np.diff(pos) > 5]
    ep = pd.Series(np.cumsum(ep_start), index=pd.DatetimeIndex(sd))
    per_day = df.groupby("d").size()
    taken = per_day.clip(upper=DAILY)  # 하루 10종목 한도
    kret = k.groupby(k.index.year).last() / k.groupby(k.index.year).last().shift(1) - 1
    first_year = k[k.index.year == days[0].year]
    kret.loc[days[0].year] = k[k.index.year == days[0].year].iloc[-1] / first_year.iloc[0] - 1

    L = [f"v2b 매수 기회 빈도 · {dt.date.today()} · 신호 {len(df):,}건 · 코스피 200일선 위 = 상승장, 아래 = 하락장", "",
         f"  {'해':<5} {'코스피':>7} {'상승장 일수':>8} {'신호':>6} {'신호 난 날':>8} {'기회 묶음':>8} {'살 수 있는 수':>10} "
         f"{'평균':>7} {'승률':>5}"]
    for y in sorted(set(df["d"].dt.year)):
        m = df["d"].dt.year == y
        dd = per_day[per_day.index.year == y]
        r = df.loc[m, "ret"].dropna()
        upf = reg[reg.index.year == y].mean() * 100
        L.append(f"  {y:<5} {kret.get(y, np.nan) * 100:>+6.0f}% {upf:>7.0f}% {m.sum():>6} {len(dd):>7}일 "
                 f"{ep[ep.index.year == y].nunique():>7}번 {int(taken[taken.index.year == y].sum()):>9}건 "
                 f"{r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}%")
    yrs = (days[-1] - days[0]).days / 365.25
    L += ["", f"  1년 평균: 신호 난 날 {len(per_day) / yrs:.1f}일 · 기회 묶음 {ep.nunique() / yrs:.1f}번 · "
              f"살 수 있는 수 {taken.sum() / yrs:.0f}건", "", "상승장 vs 하락장 (신호 난 날의 코스피가 200일선 위/아래)"]
    for name, flag in (("상승장", True), ("하락장", False)):
        m = df["up"] == flag
        nd = int((reg == flag).sum())
        dd = per_day[per_day.index.isin(df.loc[m, "d"])]
        r = df.loc[m, "ret"].dropna()
        L.append(f"  {name}: 해당 거래일 {nd:,}일 중 신호 난 날 {len(dd)}일 ({len(dd) / max(nd, 1) * 250:.1f}일/250거래일) · "
                 f"신호 {m.sum():,}건 · 살 수 있는 수 {int(dd.clip(upper=DAILY).sum()):,}건 "
                 f"({dd.clip(upper=DAILY).sum() / max(nd, 1) * 250:.0f}건/250거래일) · 평균 {r.mean():+.2f}% · "
                 f"승률 {(r > 0).mean() * 100:.0f}%")
    L += ["", "읽는 법: 신호 = 조건 맞은 종목 수 · 신호 난 날 = 하나라도 신호가 난 날 · 기회 묶음 = 5거래일 안에 이어진 신호일을 "
              "한 번으로 센 것(급락 한 번 = 한 묶음) · 살 수 있는 수 = 하루 10종목 한도만 적용(돈 부족은 무시) · 평균/승률은 "
              "거래당(비용 차감)"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"v2b-freq-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
