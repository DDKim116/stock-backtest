"""고점 대비 큰 하락 · 120/240일선 첫 터치 — '한 번은 반등한다'가 맞나.

  python -m sbt.data.cli dip-support

신호(그날 종가 기준, 다음날 시가 매수). 모두 '처음 닿은 날' 한 번만:
  고점 하락 — 최근 120일 고점에서 X% 처음 내려온 날. '상승장의 고점' = 그 고점이 250일 최저가의 1.5배 이상(크게 오른 뒤)
     D20 / D30 / D40 : −20% · −30% · −40%
     D30 비교 : −30% 인데 큰 상승 조건 없음
  이평선 터치 — 60일 넘게 그 선 위에 있던 종목이 10일 −10% 넘게 빠지며 저가가 선에 처음 닿은 날
     M120 / M240 : 120일선 · 240일선
     M120↑ / M240↑ : 그 이평선이 20일 전보다 올라가는 중(상승 추세의 지지선)일 때만
보는 것:
  반등 확률 — 산 뒤 10거래일 안에 고가가 산 값보다 +5% · +10% 넘은 비율, 그 전에 −10% 먼저 닿은 비율
  매매 결과 — ① +10/−7/5일 ② +10/−10/20일 · 비용 차감 · 과거(~2020)/검증(2021~) · 시총대별
  계좌 — 같은 날 신호가 많으면 ⓐ 거래대금 작은 순(v2b 방식) ⓑ 시총 큰 순 으로 골라 굴린 결과
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np

from . import breadth, config
from .data.indices import attach as indices_attach
from .data.panel import Panel
from .engine import event
from .engine.run import Runner
from .research import _family_spec
from .research2 import _signals, _sim
from .research10 import simulate
from .research28 import GROUPS, _rank
from .research33 import Shim

RALLY = "최고(고가, 120) >= 최저(저가, 250) * 1.5"


def dd(x: int, rally: bool = True) -> str:
    k = 1 - x / 100
    s = (f"종가 <= 최고(고가, 120) * {k:g}\n그리고 이전(종가, 1) > 이전(최고(고가, 120), 1) * {k:g}")
    return (RALLY + "\n그리고 " + s) if rally else s


def ma(n: int, rising: bool = False) -> str:
    s = (f"이전(종가, 1) > 이전(이평(종가, {n}), 1)\n그리고 저가 <= 이평(종가, {n})\n"
         f"그리고 이전(횟수(종가 < 이평(종가, {n}), 60), 1) == 0\n그리고 수익률(10) <= -10")
    return s + (f"\n그리고 이평(종가, {n}) > 이전(이평(종가, {n}), 20)" if rising else "")


SIGNALS = [("D20 고점 −20%", dd(20)), ("D30 고점 −30%", dd(30)), ("D40 고점 −40%", dd(40)),
           ("D30 비교: 큰 상승 조건 없음", dd(30, False)),
           ("M120 120일선 첫 터치", ma(120)), ("M120↑ 오르는 120일선", ma(120, True)),
           ("M240 240일선 첫 터치", ma(240)), ("M240↑ 오르는 240일선", ma(240, True))]
EXITS = [("① +10/−7/5일", "목표 = 10\n손절 = 7\n보유기간 = 5"), ("② +10/−10/20일", "목표 = 10\n손절 = 10\n보유기간 = 20")]
PROBE = "목표 = 없음\n손절 = 없음\n보유기간 = 10"
CUT = np.datetime64("2021-01-01")
CAPITAL, PCT, CAP, DAILY = 50_000_000, 0.10, 20_000_000, 10


def text(sig: str, ex: str) -> str:
    return f"[신호]\n{sig}\n[매수]\n다음날시가\n[청산]\n{ex}"


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    p = panel
    rk = _rank(p)
    days = np.unique(p.dates)
    yrs = max((days[-1] - days[0]).astype(int) / 365.25, 0.5)
    lo = p.cols["low"]

    def trades(sig: str, ex: str):
        spec = _family_spec(text(sig, ex), ["코스피", "코스닥"])
        return _sim(runner, spec, _signals(runner, spec))

    def cell(r: np.ndarray, past: np.ndarray) -> str:
        if len(r) < 10:
            return f"{len(r):>6}건"
        late = r[~past]
        return (f"{len(r):>6}건 {r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}% "
                f"{r[past].mean() if past.any() else 0:>+6.2f}% {late.mean() if len(late) else 0:>+6.2f}%")

    L = [f"고점 하락 · 이평선 첫 터치 반등 · {dt.date.today()} · 국내 · 다음날 시가 매수 · 비용 차감", "",
         "1. 반등 확률 (산 뒤 10거래일 안 · 고가 기준 · 비용 전)",
         f"  {'신호':<28} {'건수':>7} {'1년':>5} {'+5% 닿음':>8} {'+10% 닿음':>9} {'−10% 먼저':>9} {'10일 뒤':>8}"]
    for name, sig in SIGNALS:
        log(f"{name} 반등…")
        t = trades(sig, PROBE)
        ok = t.fill_row >= 0
        fr, fp = t.fill_row[ok], t.fill_price[ok]
        n = len(fr)
        if not n:
            L.append(f"  {name:<28} {0:>7}")
            continue
        D = 10
        idx = fr[:, None] + np.arange(D + 1)[None, :]
        valid = idx <= p.gend[fr][:, None]
        ii = np.where(valid, idx, 0)
        H = np.where(valid, p.cols["high"][ii], np.nan)
        Lw = np.where(valid, lo[ii], np.nan)
        up5 = H >= fp[:, None] * 1.05
        up10 = H >= fp[:, None] * 1.10
        dn10 = Lw <= fp[:, None] * 0.90
        first = lambda m: np.where(m.any(axis=1), m.argmax(axis=1), 99)  # noqa: E731
        f5, f10, fd = first(up5), first(up10), first(dn10)
        done = ~np.isin(t.outcome_c[ok], [event.NO_FILL, event.OPEN])
        L.append(f"  {name:<28} {n:>7,} {n / yrs:>5.0f} {(f5 < 99).mean() * 100:>7.0f}% {(f10 < 99).mean() * 100:>8.0f}% "
                 f"{((fd < 99) & (fd < f5)).mean() * 100:>8.0f}% {np.nanmean(np.where(done, t.ret_c[ok], np.nan)):>+7.2f}%")
    # 비교: 아무 날 (거래대금 10억 이상 · 종가 1천원 이상인 날 중 무작위 20만)
    rng = np.random.default_rng(0)
    elig = np.flatnonzero((np.nan_to_num(p.cols["value"]) >= 1e9) & (np.nan_to_num(p.cols["close"]) >= 1000)
                          & (np.arange(len(p.dates)) + 11 <= p.gend))
    pick = np.sort(rng.choice(elig, size=min(200_000, len(elig)), replace=False)) if len(elig) else elig
    if len(pick):
        fr = pick + 1
        fp = p.cols["open"][fr]
        idx = fr[:, None] + np.arange(11)[None, :]
        H, Lw = p.cols["high"][idx], lo[idx]
        f5 = np.where((H >= fp[:, None] * 1.05).any(1), (H >= fp[:, None] * 1.05).argmax(1), 99)
        f10 = (H >= fp[:, None] * 1.10).any(1)
        dn = Lw <= fp[:, None] * 0.90
        fd = np.where(dn.any(1), dn.argmax(1), 99)
        r10 = (p.cols["close"][fr + 10] * 0.99785 / (fp * 1.00015) - 1) * 100
        L.append(f"  {'비교: 아무 날 (무작위)':<28} {len(pick):>7,} {'':>5} {(f5 < 99).mean() * 100:>7.0f}% {f10.mean() * 100:>8.0f}% "
                 f"{((fd < 99) & (fd < f5)).mean() * 100:>8.0f}% {np.nanmean(r10):>+7.2f}%")
    L += ["  (−10% 먼저 = +5% 닿기 전에 −10% 먼저 닿은 비율 · 같은 날이면 나쁜 쪽으로 침 · 10일 뒤 = 10거래일 보유 종가 청산, 비용 차감)", "",
          "2. 매매 결과 (칸: 거래 · 평균 · 승률 · ~2020 · 2021~)"]
    acc = []
    for name, sig in SIGNALS:
        L += ["", f"■ {name}"]
        for ename, ex in EXITS:
            log(f"{name} · {ename}…")
            t = trades(sig, ex)
            done = ~np.isin(t.outcome_c, [event.NO_FILL, event.OPEN])
            r, s = t.ret_c[done], t.sig[done]
            past = p.dates[s] < CUT
            grk = rk[s]
            L.append(f"  {ename:<14} {'전체':<10} {cell(r, past)}")
            for gname, a, b in GROUPS:
                m = (grk > a) & (grk <= b)
                L.append(f"  {'':<14} {gname:<10} {cell(r[m], past[m])}")
            ok = t.fill_row >= 0
            er = t.exit_row_c[ok]
            dn = t.outcome_c[ok] != event.OPEN
            base = dict(code=p.codes[t.sig[ok]].astype(str), fill=p.dates[t.fill_row[ok]],
                        exit_=np.where(er >= 0, p.dates[np.maximum(er, 0)], np.datetime64("NaT")),
                        ret=np.where(dn, t.ret_c[ok], 0.0), done=dn)
            val = p.cols["value"][t.sig[ok]]
            cap = p.cols["mktcap"][t.sig[ok]]
            sa = simulate(Shim(value=val, **base), days, CAPITAL, None, PCT, DAILY, CAP)
            sb = simulate(Shim(value=-np.nan_to_num(cap, nan=0.0), **base), days, CAPITAL, None, PCT, DAILY, CAP)
            acc.append((f"{name.split()[0]} {ename}", sa, sb))
    L += ["", "3. 계좌 (5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만 · 현금만 · 실현 손익 기준)",
          f"  {'':<22} {'ⓐ 거래대금 작은 순':>22}   {'ⓑ 시총 큰 순':>22}",
          f"  {'':<22} {'연':>7} {'2021~':>7} {'낙폭':>7}   {'연':>7} {'2021~':>7} {'낙폭':>7}"]
    for name, a, b in acc:
        L.append(f"  {name:<22} {a['cagr']:>+6.1f}% {a['oos_cagr'] or 0:>+6.1f}% {a['mdd']:>6.1f}%   "
                 f"{b['cagr']:>+6.1f}% {b['oos_cagr'] or 0:>+6.1f}% {b['mdd']:>6.1f}%")
    L += ["", "참고: v2b 는 거래당 +2.53% · 승률 60% · 계좌 연 17.6% · 낙폭 −17.7%.",
          "시총대 = 신호 전달 말 코스피+코스닥 합친 시총 순위(우선주·스팩 빼고, 순위 없으면 전체에만). "
          "신호는 '처음 닿은 날'만 잡도록 조건을 짰다(전날은 조건 밖).",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"dip-support-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
