"""v2b 노는 돈을 지수 ETF 로 · 주도주 계좌 다시 확인.

  python -m sbt.data.cli idle-test

1부. v2b 계좌(5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만 = 지금 설정)에서 신호가 없어 노는 현금을
     코스피200(또는 코스닥150) ETF 에 넣어 두면? 매수 신호가 나오면 필요한 만큼 ETF 를 팔아 산다.
     ETF 는 지수로 대신 계산(배당 제외), 사고팔 때 0.05% (국내 주식형 ETF 는 거래세 없음).
     안전장치: 지수가 200일선(또는 60일선) 위일 때만 ETF, 아래면 현금.
     평가는 v2b 종목은 매수금(청산 때 실현), ETF 는 매일 시세 — 최대 낙폭은 이 평가액 기준.
2부. 주도주 계좌(bull-plan) 결과가 운인지: 고르는 종목 수 3·5·7·10 × 모멘텀 기간 3·6·12개월 × 정리 규칙.
     매달 말 코스피 시총 상위 100 중 최근 N개월 가장 많이 오른 종목을 똑같이 나눠 한 달 · 코스피 200일선 필터(매일).
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import breadth, config
from .data.indices import attach as indices_attach
from .data.indices import load as index_load
from .data.panel import Panel
from .engine.run import Runner
from .research import _family_spec
from .research7 import V2B, Leg
from .research14 import PERIODS, kospi_frame
from .research16 import _row, leader_path, picks_by_month

CAPITAL = 50_000_000
PCT, CAP, DAILY = 0.10, 20_000_000, 10
ETF_COST = 0.0005


def v2b_etf(g: Leg, days: pd.DatetimeIndex, idx_ret: np.ndarray, on: np.ndarray | None,
            cost: float = ETF_COST) -> tuple[pd.Series, float, int]:
    """v2b + 노는 돈 ETF. on=None 이면 ETF 안 씀(지금처럼 현금). on[i] = 어제 종가 기준 ETF 들어도 되는지.
    반환: 일간 수익률, ETF 비율 평균, 산 종목 수."""
    by_day: dict = {}
    for k in np.lexsort((np.nan_to_num(g.value, nan=np.inf), g.fill)):
        by_day.setdefault(pd.Timestamp(g.fill[k]), []).append(k)
    cash, etf = float(CAPITAL), 0.0
    open_: list[list] = []  # [청산일, 매수금, 수익률%, 코드]
    held: set[str] = set()
    out = np.zeros(len(days))
    in_etf = np.zeros(len(days))
    taken = 0
    for i, d in enumerate(days):
        start = cash + etf + sum(x[1] for x in open_)
        etf *= 1 + idx_ret[i]
        keep = []
        for e, paid, r, code in open_:
            if pd.notna(e) and pd.Timestamp(e) < d:
                cash += paid * (1 + r / 100)
                held.discard(code)
            else:
                keep.append([e, paid, r, code])
        open_ = keep
        eq = cash + etf + sum(x[1] for x in open_)
        n = 0
        for k in by_day.get(d, []):
            if n >= DAILY or g.code[k] in held:
                continue
            amt = min(eq * PCT, CAP)
            if cash < amt and etf > 0:  # 모자라면 ETF 를 팔아 채운다
                sell = min((amt - cash) / (1 - cost), etf)
                etf -= sell
                cash += sell * (1 - cost)
            if cash < amt:
                continue
            cash -= amt
            n += 1
            taken += 1
            held.add(g.code[k])
            open_.append([g.exit[k] if g.done[k] else pd.NaT, amt, float(g.ret[k]), g.code[k]])
        if on is not None:
            frac = float(on[i])  # True/False 또는 0~1 (일부만 ETF)
            want = frac * (cash + etf)
            if want > etf + 1 and cash > 1:
                buy = min(want - etf, cash)
                etf += buy * (1 - cost)
                cash -= buy
            elif want < etf - 1:
                sell = etf - want
                etf -= sell
                cash += sell * (1 - cost)
        end = cash + etf + sum(x[1] for x in open_)
        out[i] = end / start - 1 if start > 0 else 0.0
        in_etf[i] = etf / end if end > 0 else 0.0
    return pd.Series(out, index=days), float(in_etf.mean()), taken


def _years(series: dict[str, pd.Series], start: pd.Timestamp) -> list[str]:
    ys = {k: (1 + s[s.index >= start]).groupby(s[s.index >= start].index.year).prod() - 1 for k, s in series.items()}
    years = sorted(set().union(*[set(v.index) for v in ys.values()]))
    L = ["    해    " + "".join(f"{k[:12]:>14}" for k in ys)]
    for y in years:
        L.append(f"    {y}  " + "".join(f"{ys[k].get(y, np.nan) * 100:>+13.0f}%" for k in ys))
    return L


def _head() -> str:
    return f"  {'':<34} {'배수':>6} {'연':>7} {'최대 낙폭':>8} {'ETF/투자':>5}" + "".join(f"{n[:10]:>13}" for n, _, _ in PERIODS[:-1])


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    log("데이터 읽는 중…")
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다. 먼저 index-update 를 실행하세요.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 거래 계산 중…")
    g = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    days = pd.DatetimeIndex(np.unique(panel.dates))
    start = max(pd.Timestamp("2011-01-01"), pd.Timestamp(g.fill.min()))
    days = days[days >= start]
    idx = {}
    for key in ("KOSPI", "KOSDAQ"):
        s = index_load(key)
        if s is None:
            raise SystemExit(f"{key} 지수 데이터가 없습니다.")
        idx[key] = s.reindex(s.index.union(days)).ffill().reindex(days)

    L = [f"v2b 노는 돈 ETF · 주도주 다시 확인 · {dt.date.today()} · 데이터 ~{days[-1].date()} · {days[0].date()}~ 매일",
         "v2b = 지금 설정(5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만) · ETF 는 지수로 계산(배당 제외) · 사고팔 때 0.05%",
         "", "1부. v2b + 노는 돈 지수 ETF", _head()]
    series: dict[str, pd.Series] = {}
    variants: list[tuple[str, str | None, int | None]] = [
        ("v2b 그대로 (노는 돈 현금)", None, None),
        ("+ 코스피200 늘 보유", "KOSPI", 0),
        ("+ 코스피200 · 200일선 위만", "KOSPI", 200),
        ("+ 코스피200 · 60일선 위만", "KOSPI", 60),
        ("+ 코스닥150 늘 보유", "KOSDAQ", 0),
        ("+ 코스닥150 · 200일선 위만", "KOSDAQ", 200),
    ]
    for label, key, ma in variants:
        log(label + "…")
        if key is None:
            r, share, n = v2b_etf(g, days, np.zeros(len(days)), None)
        else:
            k = idx[key]
            ret = k.pct_change().fillna(0.0).to_numpy()
            on = np.ones(len(days), bool) if not ma else (k > k.rolling(ma).mean()).shift(1, fill_value=False).to_numpy()
            r, share, n = v2b_etf(g, days, ret, on)
        series[label] = r
        L.append(_row(label, r, share) + f"   산 것 {n:,}")
    for key, name in (("KOSPI", "코스피 지수만 그냥 보유"), ("KOSDAQ", "코스닥 지수만 그냥 보유")):
        r = idx[key].pct_change().fillna(0.0)
        series[name] = r
        L.append(_row(name, r, None))
    L += ["  ETF/투자 = 계좌 중 ETF 에 들어가 있던 비율 평균 · 산 것 = v2b 종목 산 수 (ETF 를 팔아 사니 지금과 거의 같아야 함)",
          "", "  해마다 (v2b 그대로 / +코스피200 늘 / +코스피200 200일선 / 코스피만)"]
    pick = ["v2b 그대로 (노는 돈 현금)", "+ 코스피200 늘 보유", "+ 코스피200 · 200일선 위만", "코스피 지수만 그냥 보유"]
    L += _years({k: series[k] for k in pick}, days[0])

    # 2부
    log("주도주 표 만드는 중…")
    if "mktcap" not in panel.cols:
        L += ["", "2부. 시가총액 데이터가 없어 건너뜀"]
    else:
        df = kospi_frame(panel, ("KOSPI",))
        df["close"] = panel.cols["close"][df["row"].to_numpy()]
        R = df.pivot_table(index="date", columns="code", values="ret")
        C = df.pivot_table(index="date", columns="code", values="close").reindex(R.index)
        MA = C.rolling(50, min_periods=50).mean()
        k = index_load("KOSPI")
        k = k.reindex(R.index.union(k.index)).ffill().reindex(R.index)
        k_on = k > k.rolling(200).mean()
        L += ["", "2부. 주도주 계좌 다시 확인 (매달 말 코스피 시총 상위 100 중 최근 N개월 가장 많이 오른 종목 · 코스피 200일선 필터)",
              _head()]
        s0 = pd.Timestamp("2012-01-01")  # 12개월 모멘텀이 생기는 때부터 모두 같은 기간으로
        L.append(_row("코스피 지수 그냥 보유", k.pct_change().fillna(0.0)[lambda x: x.index >= s0], None))
        beat: list[tuple[str, int, int]] = []
        for look in (3, 6, 12):
            for top in (3, 5, 7, 10):
                picks = picks_by_month(df, top, look)
                for tag, stop, ma in (("50일선 정리", None, True), ("-15% 정리", 0.15, False)):
                    label = f"주도주 {top} · {look}개월 · {tag}"
                    short = f"{top}종목/{look}개월/{'50일선' if ma else '-15%'}"
                    log(label + "…")
                    s, inv = leader_path(R, C, MA, k_on, picks, stop, ma)
                    s = s[s.index >= s0]
                    L.append(_row(label, s, inv))
                    kk = k.pct_change().fillna(0.0)
                    w = 0
                    for _, a, b in PERIODS[:-1]:
                        seg_s = s[(s.index >= a) & (s.index <= b)]
                        seg_k = kk[(kk.index >= a) & (kk.index <= b)]
                        if len(seg_s) and (1 + seg_s).prod() > (1 + seg_k).prod():
                            w += 1
                    beat.append((short, w, len(PERIODS) - 1))
        good = sum(1 for _, w, n in beat if w >= n - 1)
        L += ["", f"  구간별로 코스피 지수를 이긴 횟수 (6개 구간): {good}/{len(beat)}개 설정이 5구간 이상 이김",
              "  " + " · ".join(f"{lab} {w}" for lab, w, _ in beat)]

    L += ["", "읽는 법:",
          "1부: '+ 코스피200' 줄의 연 수익이 v2b 그대로보다 높고 최대 낙폭이 감당할 만하면(예: −20% 안쪽) 노는 돈을 ETF 로.",
          "     200일선 안전장치가 낙폭을 크게 줄이면서 수익을 덜 깎으면 그쪽. '산 것'이 v2b 그대로와 비슷해야 v2b 를 방해하지 않은 것.",
          "2부: 숫자(종목 수·기간)를 바꿔도 대부분 지수를 이기면 운이 아님. 한두 설정만 좋으면 운 → 주도주 계좌는 보류.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"idle-test-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path


def run_ma(dataset: str = "kr", log=print) -> Path:
    """노는 돈 코스피200 ETF 의 이동평균 기간·비용을 바꿔도 좋은지 (60일선이 운인지)."""
    t0 = time.time()
    log("데이터 읽는 중…")
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다. 먼저 index-update 를 실행하세요.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 거래 계산 중…")
    g = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    days = pd.DatetimeIndex(np.unique(panel.dates))
    days = days[days >= max(pd.Timestamp("2011-01-01"), pd.Timestamp(g.fill.min()))]
    s = index_load("KOSPI")
    k = s.reindex(s.index.union(days)).ffill().reindex(days)
    ret = k.pct_change().fillna(0.0).to_numpy()
    L = [f"노는 돈 코스피200 ETF · 이동평균·비용 바꿔 보기 · {dt.date.today()} · 데이터 ~{days[-1].date()} · {days[0].date()}~",
         "v2b 지금 설정 + 신호 없을 때 현금을 코스피200(지수로 계산)에 · '○일선 위만' = 어제 종가가 이동평균 위일 때만 ETF",
         "", f"  {'':<26} {'연':>7} {'최대 낙폭':>8} {'ETF':>5} {'바꿈/년':>7} {'산 것':>6}"
         + "".join(f"{n[:10]:>13}" for n, _, _ in PERIODS[:-1])]

    def row(label: str, r: pd.Series, share: float | None, n: int | None, flips: float | None) -> str:
        eq = (1 + r).cumprod()
        yrs = max((r.index[-1] - r.index[0]).days / 365.25, 0.5)
        cagr = (eq.iloc[-1] ** (1 / yrs) - 1) * 100
        mdd = float((eq / eq.cummax() - 1).min() * 100)
        cells = []
        for _, a, b in PERIODS[:-1]:
            seg = r[(r.index >= a) & (r.index <= b)]
            cells.append(f"{((1 + seg).prod() - 1) * 100:+.0f}%" if len(seg) else "-")
        return (f"  {label:<26} {cagr:>+6.1f}% {mdd:>7.1f}% {'' if share is None else f'{share * 100:.0f}%':>5} "
                f"{'' if flips is None else f'{flips:.1f}':>7} {'' if n is None else f'{n:,}':>6}" + "".join(f"{c:>13}" for c in cells))

    yrs = max((days[-1] - days[0]).days / 365.25, 0.5)
    base, _, n0 = v2b_etf(g, days, np.zeros(len(days)), None)
    L.append(row("v2b 그대로 (현금)", base, 0.0, n0, 0.0))
    for cost in (ETF_COST, 0.002):
        L.append(f"  — ETF 사고팔 때 {cost * 100:.2f}%")
        log(f"비용 {cost}…")
        r, share, n = v2b_etf(g, days, ret, np.ones(len(days), bool), cost)
        L.append(row("늘 보유", r, share, n, 0.0))
        for ma in (20, 40, 60, 80, 100, 120, 150, 200):
            on = (k > k.rolling(ma).mean()).shift(1, fill_value=False).to_numpy()
            flips = float(np.abs(np.diff(on.astype(int))).sum()) / yrs
            r, share, n = v2b_etf(g, days, ret, on, cost)
            L.append(row(f"{ma}일선 위만", r, share, n, flips))
        for ma, band in ((60, 0.02), (120, 0.02)):  # 들락날락 줄이기: 선보다 2% 위에서 사고 2% 아래에서 판다
            m = k.rolling(ma).mean().to_numpy()
            kv = k.to_numpy()
            state = np.zeros(len(days), bool)
            for i in range(1, len(days)):
                prev = state[i - 1]
                if np.isnan(m[i - 1]):
                    state[i] = False
                elif prev:
                    state[i] = kv[i - 1] >= m[i - 1] * (1 - band)
                else:
                    state[i] = kv[i - 1] > m[i - 1] * (1 + band)
            flips = float(np.abs(np.diff(state.astype(int))).sum()) / yrs
            r, share, n = v2b_etf(g, days, ret, state, cost)
            L.append(row(f"{ma}일선 ±{band * 100:.0f}% 띠", r, share, n, flips))
    L += ["  바꿈/년 = ETF 를 넣었다 뺐다 한 횟수(한 해 평균) · 산 것 = v2b 종목 산 수",
          "", "읽는 법: 60일선만 튀고 40·80·100일선이 v2b 그대로와 비슷하면 운. 여러 기간이 고르게 좋으면 진짜.",
          "비용 0.20% 에서도 좋아야 실제 체결(호가 차이)을 견딤. 띠는 들락날락을 줄여 박스장 손해를 덜 수 있는지.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"idle-ma-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path


# ------------------------------------------------------------ 3. 이익 지키기 · 코스피200 신호 (idle-exit)
def _k200_proxy(panel: Panel) -> pd.Series:
    """코스피200 대용: 매달 말 코스피 시총 상위 200 을 다음 달에 시총 가중 (전날 시총 비중)."""
    df = kospi_frame(panel, ("KOSPI",))
    d = df.dropna(subset=["ret", "cap"]).copy()
    last = d.groupby("ym")["date"].transform("max")
    me = d[d["date"] == last]
    top = {m: set(g.nlargest(200, "cap")["code"]) for m, g in me.groupby("ym")}
    months = sorted(top)
    nxt = {m: top[p] for p, m in zip(months, months[1:])}
    d["pick"] = [c in nxt.get(m, ()) for c, m in zip(d["code"], d["ym"])]
    d = d[d["pick"]].sort_values(["code", "date"])
    d["w"] = d.groupby("code")["cap"].shift(1)
    d = d.dropna(subset=["w"])
    r = (d["w"] * d["ret"]).groupby(d["date"]).sum() / d["w"].groupby(d["date"]).sum()
    return (1 + r.sort_index()).cumprod() * 100


def _state(k: pd.Series, rule: str, x: float = 0.0) -> np.ndarray:
    """그날(어제 종가 기준) ETF 비중 0~1. rule: ma100 / ma100_40 / trail / half."""
    kv = k.to_numpy()
    m100 = k.rolling(100).mean().to_numpy()
    m40 = k.rolling(40).mean().to_numpy()
    hi20 = k.rolling(20).max().to_numpy()
    n = len(kv)
    out = np.zeros(n)
    w, peak, entry, cooled = 0.0, 0.0, 0.0, False
    for i in range(1, n):
        c, j = kv[i - 1], i - 1
        if np.isnan(m100[j]):
            out[i] = 0.0
            continue
        above = c > m100[j]
        if rule == "ma100":
            w = 1.0 if above else 0.0
        elif rule == "ma100_40":  # 100일선 위로 오면 사고, 40일선 아래로 내려가면 판다
            if w == 0 and above and c > m40[j]:
                w = 1.0
            elif w > 0 and c < m40[j]:
                w = 0.0
        elif rule == "ma100_40_bull":  # A + 정배열(40일선 > 100일선)일 때만 산다
            if w == 0 and above and c > m40[j] and m40[j] > m100[j]:
                w = 1.0
            elif w > 0 and c < m40[j]:
                w = 0.0
        elif rule == "ma100_40_hi":  # A 인데 파는 선 = 두 선 중 높은 쪽 (역배열이면 100일선에서 판다)
            if w == 0 and above and c > m40[j]:
                w = 1.0
            elif w > 0 and c < max(m40[j], m100[j]):
                w = 0.0
        elif rule == "trail":  # 산 뒤 가장 높았던 종가보다 x 빠지면 판다 · 다시 사는 건 100일선 위 + 20일 신고가
            if w > 0:
                peak = max(peak, c)
                if not above or c <= peak * (1 - x):
                    w, cooled = 0.0, above
            else:
                if above and (not cooled or c >= hi20[j]):
                    w, peak, cooled = 1.0, c, False
                elif not above:
                    cooled = False
        elif rule == "half":  # 산 값보다 x 오르면 절반 팔고, 100일선 아래면 전부
            if not above:
                w = 0.0
            elif w == 0:
                w, entry = 1.0, c
            elif w == 1.0 and c >= entry * (1 + x):
                w = 0.5
        out[i] = w
    return out


def _episodes(w: np.ndarray, ret: np.ndarray, cost: float) -> dict:
    """ETF 를 들고 있던 한 번(비중>0 이 이어진 구간)씩의 수익 (지수 기준, 사고팔 때 비용 포함)."""
    eps, cur, days, prev = [], None, 0, 0.0
    for i in range(len(w)):
        if w[i] > 0:
            if cur is None:
                cur, days = 1.0 - cost * w[i], 0
            elif w[i] != prev:
                cur *= 1 - cost * abs(w[i] - prev)
            cur *= 1 + w[i] * ret[i]
            days += 1
        elif cur is not None:
            eps.append(((cur * (1 - cost * prev)) - 1) * 100)
            cur = None
        prev = w[i]
    if cur is not None:
        eps.append((cur - 1) * 100)
    e = np.array(eps) if eps else np.zeros(0)
    win = e[e > 0]
    loss = e[e <= 0]
    return {"n": len(e), "win": len(win) / len(e) * 100 if len(e) else 0, "avg_w": win.mean() if len(win) else 0,
            "avg_l": loss.mean() if len(loss) else 0, "best": e.max() if len(e) else 0, "worst": e.min() if len(e) else 0}


def run_exit(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    log("데이터 읽는 중…")
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다. 먼저 index-update 를 실행하세요.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 거래 계산 중…")
    g = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    days = pd.DatetimeIndex(np.unique(panel.dates))
    days = days[days >= max(pd.Timestamp("2011-01-01"), pd.Timestamp(g.fill.min()))]
    s = index_load("KOSPI")
    kospi = s.reindex(s.index.union(days)).ffill().reindex(days)
    log("코스피200 받는 중…")
    src = "야후 ^KS200"
    try:
        from .data.indices import yahoo_close
        k2 = yahoo_close("^KS200", start="2010-01-01")
        k2.index = pd.to_datetime(k2.index).tz_localize(None).normalize()
        if len(k2) < 1000 or k2.index[0] > days[0] + pd.Timedelta(days=200):
            raise ValueError("기간이 짧음")
    except Exception as e:  # noqa: BLE001 — 안 되면 우리 데이터로 만든 대용
        log(f"야후 실패({e}) → 시총 상위 200 대용")
        src = "시총 상위 200 대용(우리 데이터)"
        k2 = _k200_proxy(panel)
    k200 = k2.reindex(k2.index.union(days)).ffill().reindex(days)
    yrs = max((days[-1] - days[0]).days / 365.25, 0.5)
    base, _, n0 = v2b_etf(g, days, np.zeros(len(days)), None)

    def stats(r: pd.Series) -> tuple[float, float]:
        eq = (1 + r).cumprod()
        return (eq.iloc[-1] ** (1 / yrs) - 1) * 100, float((eq / eq.cummax() - 1).min() * 100)

    def seg(r: pd.Series, a: str, b: str) -> str:
        x = r[(r.index >= a) & (r.index <= b)]
        return f"{((1 + x).prod() - 1) * 100:+.0f}%" if len(x) else "-"

    cb, mb = stats(base)
    L = [f"노는 돈 ETF · 이익 지키기 · 코스피200 신호 · {dt.date.today()} · 데이터 ~{days[-1].date()} · {days[0].date()}~",
         f"코스피200 = {src} · 계좌 = v2b 지금 설정 + 노는 돈 ETF · 사고팔 때 0.05%",
         f"v2b 그대로(현금): 연 {cb:+.1f}% · 최대 낙폭 {mb:.1f}% · 2021.7~2024 {seg(base, '2021-07-01', '2024-12-31')} · 2025~ {seg(base, '2025-01-01', '2100-01-01')}",
         "", "1. 신호·매매를 어느 지수로 (규칙 = 어제 종가 100일선 위면 보유)",
         f"  {'':<34} {'연':>7} {'최대 낙폭':>8} {'바꿈/년':>7} {'2021.7~24':>10} {'2025~':>8}  같은 날 신호"]
    s_k = _state(kospi, "ma100")
    s_2 = _state(k200, "ma100")
    agree = float((s_k == s_2).mean() * 100)
    for label, sig, rr in (("신호 코스피 · 매매 코스피(연구 계산)", s_k, kospi),
                           ("신호 코스피 · 매매 코스피200(지금 앱)", s_k, k200),
                           ("신호 코스피200 · 매매 코스피200", s_2, k200)):
        ret = rr.pct_change().fillna(0.0).to_numpy()
        r, _, _ = v2b_etf(g, days, ret, sig)
        c, m = stats(r)
        flips = float(np.abs(np.diff(sig)).sum()) / yrs
        L.append(f"  {label:<34} {c:>+6.1f}% {m:>7.1f}% {flips:>7.1f} {seg(r, '2021-07-01', '2024-12-31'):>10} "
                 f"{seg(r, '2025-01-01', '2100-01-01'):>8}  {agree:.0f}%")

    L += ["", "2. 이익 지키기 (신호·매매 모두 코스피200)",
          f"  {'':<30} {'연':>7} {'최대 낙폭':>8} {'바꿈/년':>7} {'2021.7~24':>10} {'2025~':>8} │ {'보유 횟수':>7} {'이익 비율':>7} "
          f"{'평균 이익':>8} {'평균 손해':>8} {'최고':>7} {'최악':>7}"]
    ret2 = k200.pct_change().fillna(0.0).to_numpy()
    rules = [("100일선 그대로", "ma100", 0), ("A. 100일선 사고 · 40일선 팔기", "ma100_40", 0),
             ("A1. A + 정배열일 때만 사기", "ma100_40_bull", 0), ("A2. A + 역배열이면 100일선에서 팔기", "ma100_40_hi", 0),
             ("B. 추적 손절 −5%", "trail", 0.05), ("B. 추적 손절 −8%", "trail", 0.08), ("B. 추적 손절 −12%", "trail", 0.12),
             ("C. +10% 오르면 절반 팔기", "half", 0.10), ("C. +5% 오르면 절반 팔기", "half", 0.05)]
    for label, rule, x in rules:
        log(label + "…")
        w = _state(k200, rule, x)
        r, _, _ = v2b_etf(g, days, ret2, w)
        c, m = stats(r)
        flips = float(np.abs(np.diff(w)).sum()) / yrs
        e = _episodes(w, ret2, ETF_COST)
        L.append(f"  {label:<30} {c:>+6.1f}% {m:>7.1f}% {flips:>7.1f} {seg(r, '2021-07-01', '2024-12-31'):>10} "
                 f"{seg(r, '2025-01-01', '2100-01-01'):>8} │ {e['n']:>7} {e['win']:>6.0f}% {e['avg_w']:>+7.1f}% {e['avg_l']:>+7.1f}% "
                 f"{e['best']:>+6.0f}% {e['worst']:>+6.0f}%")
    L += ["  보유 횟수 = ETF 를 샀다가 다 팔 때까지를 1번 · 이익 비율·평균 이익/손해·최고·최악은 그 1번의 ETF 수익(지수 기준, 비용 포함)",
          "  A1 = 40일선이 100일선 위(정배열)일 때만 삼 · A2 = 파는 선을 두 선 중 높은 쪽으로(정배열이면 40일선, 역배열이면 100일선)",
          "  B 는 추적 손절로 판 뒤 '100일선 위 + 20일 신고가'일 때만 다시 삼 · C 는 절반 판 뒤 100일선 아래로 내려가면 나머지도 팜",
          "", "읽는 법: 1에서 세 줄이 비슷하면 지수·ETF 차이는 무시해도 됨. 2에서 연 수익을 크게 안 깎으면서 최대 낙폭·최악을 줄이는 규칙이 있으면 채택.",
          "이익 비율이 50% 아래여도 평균 이익이 평균 손해보다 훨씬 크면 정상(추세 전략은 작게 자주 잃고 크게 가끔 범).",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"idle-exit-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
