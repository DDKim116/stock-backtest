"""상승장 전용 단타 후보 — v2b 가 쉬는 상승장에 짧게 사고팔 거리가 있나.

  python -m sbt.data.cli bull-dip

모든 후보: 코스피(코스닥 종목은 코스닥) 지수가 100일선 위일 때만 · 신호 다음날 시가 매수 · 비용 차감.
  1 상승장 급락주   : v2b 와 같은 종목 조건(5일 −15% · RSI14 ≤ 25)인데 지수 급락 조건 대신 '지수 100일선 위'
  2 덜 깊은 급락    : 5일 −10% · RSI14 ≤ 30 · 목표 10 / 손절 7 / 5일
  3 RSI2 눌림(코너스): 200일선 위 종목이 RSI2 ≤ 5 · 종가가 5일선 위로 오면 다음날 판다 · 손절 7 · 최대 10일
  4 더블 7          : 200일선 위 종목이 7일 최저 종가 · 7일 최고 종가가 되면 판다 · 손절 7 · 최대 10일
  5 주도주 눌림      : 60일 +30% 넘게 오른 정배열(50일선 > 200일선) 종목이 RSI2 ≤ 10 · 5일선 위 청산 · 손절 7 · 최대 10일
계좌: 지금 앱(v2b + 노는 돈 코스피 ETF, 규칙 A2)에 후보를 더하면? 같은 날은 v2b 먼저, 하루 합쳐 10종목,
      1회 = 계좌 10%(최대 2천만), 돈이 모자라면 ETF 를 팔아 산다. ETF 는 코스피 지수로 계산(연구용).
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
from .research10 import simulate
from .research32 import CAPITAL, CAP, DAILY, PCT, _state, v2b_etf
from .research33 import Shim

BULL = "지수 > 이평(지수, 100)"
CANDS = [
    ("1 상승장 급락주", f"""[신호]
수익률(5) <= -15
그리고 rsi(14) <= 25
그리고 {BULL}
[매수]
다음날시가
[청산]
목표 = 10
손절 = 7
보유기간 = 5"""),
    ("2 덜 깊은 급락", f"""[신호]
수익률(5) <= -10
그리고 rsi(14) <= 30
그리고 {BULL}
[매수]
다음날시가
[청산]
목표 = 10
손절 = 7
보유기간 = 5"""),
    ("3 RSI2 눌림(코너스)", f"""[신호]
종가 > 이평(종가, 200)
그리고 rsi(2) <= 5
그리고 {BULL}
[매수]
다음날시가
[청산]
목표 = 없음
손절 = 7
보유기간 = 10
청산조건 = 종가 > 이평(종가, 5)"""),
    ("4 더블 7", f"""[신호]
종가 > 이평(종가, 200)
그리고 종가 <= 최저(종가, 7)
그리고 {BULL}
[매수]
다음날시가
[청산]
목표 = 없음
손절 = 7
보유기간 = 10
청산조건 = 종가 >= 최고(종가, 7)"""),
    ("5 주도주 눌림", f"""[신호]
수익률(60) >= 30
그리고 이평(종가, 50) > 이평(종가, 200)
그리고 종가 > 이평(종가, 50)
그리고 rsi(2) <= 10
그리고 {BULL}
[매수]
다음날시가
[청산]
목표 = 없음
손절 = 7
보유기간 = 10
청산조건 = 종가 > 이평(종가, 5)"""),
]


def merge(a: Leg, b: Leg) -> Shim:
    """같은 날은 a(v2b) 먼저 — value 에 큰 값을 더해 b 를 뒤로 보낸다."""
    va = np.nan_to_num(a.value, nan=0.0)
    vb = np.nan_to_num(b.value, nan=0.0) + 1e18
    return Shim(np.r_[a.code, b.code], np.r_[a.fill, b.fill], np.r_[a.exit, b.exit], np.r_[a.ret, b.ret],
                np.r_[a.done, b.done], np.r_[va, vb])


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 계산…")
    v2b = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    days = pd.DatetimeIndex(np.unique(panel.dates))
    days = days[days >= max(pd.Timestamp("2011-01-01"), pd.Timestamp(v2b.fill.min()))]
    s = index_load("KOSPI")
    kospi = s.reindex(s.index.union(days)).ffill().reindex(days)
    kret = kospi.pct_change().fillna(0.0).to_numpy()
    on = _state(kospi, "ma100_40_hi")
    yrs = max((days[-1] - days[0]).days / 365.25, 0.5)
    alldays = np.unique(panel.dates)

    def acc(r: pd.Series) -> tuple[float, float, pd.Series]:
        eq = (1 + r).cumprod()
        by = eq.groupby(eq.index.year).last()
        base = pd.concat([pd.Series({by.index[0]: 1.0}), by.iloc[:-1].set_axis(by.index[1:])])
        return (eq.iloc[-1] ** (1 / yrs) - 1) * 100, float((eq / eq.cummax() - 1).min() * 100), (by / base - 1) * 100

    def seg(r: pd.Series, a: str, b: str) -> str:
        x = r[(r.index >= a) & (r.index <= b)]
        return f"{((1 + x).prod() - 1) * 100:+.0f}%" if len(x) else "-"

    r0, etf0, n0 = v2b_etf(v2b, days, kret, on)
    c0, m0, y0 = acc(r0)
    L = [f"상승장 전용 단타 후보 · {dt.date.today()} · {days[0].date()}~{days[-1].date()} · 비용 차감",
         f"지금 앱(v2b + 노는 돈 ETF A2): 연 {c0:+.1f}% · 최대 낙폭 {m0:.1f}% · ETF 비중 평균 {etf0 * 100:.0f}% · "
         f"2017 {seg(r0, '2017-01-01', '2017-12-31')} · 2025~ {seg(r0, '2025-01-01', '2100-01-01')}", "",
         "1. 후보 혼자 (거래 1건 기준 · 혼자 계좌 = 현금만, 10% × 하루 10종목)",
         f"  {'후보':<20} {'거래':>6} {'1년':>5} {'평균':>7} {'승률':>5} {'보유일':>5} {'2021~':>7}  {'혼자 연':>7} {'낙폭':>7}"]
    years_rows = [("지금 앱", y0)]
    acc_rows = []
    for name, text in CANDS:
        log(name + "…")
        spec = _family_spec(text, ["코스피", "코스닥"])
        g = Leg(name, runner, spec, 0, DAILY)
        m = g.done
        r = g.ret[m]
        hold = np.array([np.busday_count(f.astype("datetime64[D]"), e.astype("datetime64[D]"))
                         for f, e in zip(g.fill[m], g.exit[m])]) if m.any() else np.zeros(0)
        late = m & (g.fill >= np.datetime64("2021-01-01"))
        alone = simulate(g, alldays, CAPITAL, None, PCT, DAILY, CAP)
        L.append(f"  {name:<20} {m.sum():>6,} {m.sum() / yrs:>5.0f} {r.mean() if len(r) else 0:>+6.2f}% "
                 f"{(r > 0).mean() * 100 if len(r) else 0:>4.0f}% {hold.mean() if len(hold) else 0:>5.1f} "
                 f"{g.ret[late].mean() if late.any() else 0:>+6.2f}%  {alone['cagr']:>+6.1f}% {alone['mdd']:>6.1f}%")
        rc, etfc, nc = v2b_etf(merge(v2b, g), days, kret, on)
        cc, mc, yc = acc(rc)
        acc_rows.append((name, cc, mc, etfc, nc - n0, seg(rc, "2017-01-01", "2017-12-31"),
                         seg(rc, "2021-01-01", "2024-12-31"), seg(rc, "2025-01-01", "2100-01-01")))
        years_rows.append((f"+ {name}", yc))
    L += ["", "2. 지금 앱에 더하면 (v2b + 후보 + 노는 돈 ETF A2)",
          f"  {'':<22} {'연':>7} {'최대 낙폭':>8} {'ETF 비중':>7} {'추가 거래':>8} {'2017':>6} {'2021~24':>8} {'2025~':>7}",
          f"  {'지금 앱':<22} {c0:>+6.1f}% {m0:>7.1f}% {etf0 * 100:>6.0f}% {0:>8} {seg(r0, '2017-01-01', '2017-12-31'):>6} "
          f"{seg(r0, '2021-01-01', '2024-12-31'):>8} {seg(r0, '2025-01-01', '2100-01-01'):>7}"]
    for name, cc, mc, etfc, extra, a, b, c in acc_rows:
        L.append(f"  {'+ ' + name:<22} {cc:>+6.1f}% {mc:>7.1f}% {etfc * 100:>6.0f}% {extra:>8,} {a:>6} {b:>8} {c:>7}")
    L += ["", "해마다 (계좌)"]
    for name, y in years_rows:
        yy = [f"{k} {v:+.0f}%" for k, v in y.items()]
        L.append(f"  ■ {name}")
        for k in range(0, len(yy), 9):
            L.append("    " + "  ".join(yy[k:k + 9]))
    L += ["", "읽는 법: 1년 = 1년 평균 거래 수 · 보유일 = 체결부터 청산까지 거래일 · 혼자 연/낙폭 = 그 후보만 현금 계좌로 굴렸을 때 · "
              "2017 = 내내 상승장(v2b 기회 최소)이던 해 · 2025~ = 대형주 랠리",
          "판단 기준: 지금 앱보다 연 수익이 오르고 낙폭이 크게 나빠지지 않으며, 2021 이후(검증 구간)에도 거래당 평균이 플러스여야 넣을 만함.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"bull-dip-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
