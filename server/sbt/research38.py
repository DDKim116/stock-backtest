"""대형주 240일선 첫 터치 계좌 — dip-support 에서 유일하게 남은 후보가 우연인지, 계좌로 굴리면 어떤지.

  python -m sbt.data.cli bigcap-240

신호: 60일 넘게 N일선 위에 있던 종목이 10일 −10% 넘게 빠지며 저가가 N일선에 처음 닿은 날 → 다음날 시가 매수.
      시총 순위(신호 전달 말, 코스피+코스닥 합친 순위)가 K위 안인 종목만.
1. 우연인지: 이평선(200·240·250일) × 시총(50·100·200·300위) 이웃 숫자에서도 비슷한가 (청산 +10/−10/20일)
2. 청산 비교: 240일선 · 100위 안에서 청산 규칙 5가지
3. 해마다: 거래 수 · 평균 (몇 해에 몰려 있는지)
4. 계좌: ⓐ 혼자(현금만) 계좌 10%·20% ⓑ 지금 앱(v2b + 노는 돈 ETF A2)에 더하면
비용 차감 · 과거(~2020)/검증(2021~).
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
from .engine import event
from .engine.run import Runner
from .research import _family_spec
from .research2 import _signals, _sim
from .research7 import V2B, Leg
from .research10 import simulate
from .research28 import _rank
from .research32 import _state, v2b_etf
from .research33 import Shim
from .research35 import merge
from .research37 import ma

EXIT_MAIN = "목표 = 10\n손절 = 10\n보유기간 = 20"
EXITS = [("+10/−10/20일 (기본)", EXIT_MAIN),
         ("+10/−7/5일", "목표 = 10\n손절 = 7\n보유기간 = 5"),
         ("+15/−10/20일", "목표 = 15\n손절 = 10\n보유기간 = 20"),
         ("목표 없음 · −10 · 20일", "목표 = 없음\n손절 = 10\n보유기간 = 20"),
         ("목표 없음 · −10 · 40일", "목표 = 없음\n손절 = 10\n보유기간 = 40")]
CUT = np.datetime64("2021-01-01")
CAPITAL, DAILY, CAP = 50_000_000, 10, 20_000_000


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    p = panel
    rk = _rank(p)
    alldays = np.unique(p.dates)
    yrs = max((alldays[-1] - alldays[0]).astype(int) / 365.25, 0.5)

    def trades(n: int, ex: str):
        spec = _family_spec(f"[신호]\n{ma(n)}\n[매수]\n다음날시가\n[청산]\n{ex}", ["코스피", "코스닥"])
        return _sim(runner, spec, _signals(runner, spec))

    def shim(t, k: int) -> Shim:
        ok = (t.fill_row >= 0) & (rk[t.sig] <= k)
        er = t.exit_row_c[ok]
        dn = t.outcome_c[ok] != event.OPEN
        return Shim(p.codes[t.sig[ok]].astype(str), p.dates[t.fill_row[ok]],
                    np.where(er >= 0, p.dates[np.maximum(er, 0)], np.datetime64("NaT")),
                    np.where(dn, t.ret_c[ok], 0.0), dn, -np.nan_to_num(p.cols["mktcap"][t.sig[ok]], nan=0.0))

    def stat(t, k: int):
        done = ~np.isin(t.outcome_c, [event.NO_FILL, event.OPEN]) & (rk[t.sig] <= k)
        r = t.ret_c[done]
        past = p.dates[t.sig[done]] < CUT
        return r, past, p.dates[t.sig[done]]

    def cell(r, past) -> str:
        if len(r) < 10:
            return f"{len(r):>5}건"
        return (f"{len(r):>5}건 {len(r) / yrs:>4.0f} {r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}% "
                f"{r[past].mean() if past.any() else 0:>+6.2f}% {r[~past].mean() if (~past).any() else 0:>+6.2f}%")

    L = [f"대형주 240일선 첫 터치 계좌 · {dt.date.today()} · 국내 · 다음날 시가 매수 · 비용 차감", "",
         "1. 우연인지 — 이웃 숫자도 비슷한가 (청산 +10/−10/20일 · 칸: 거래 · 1년 · 평균 · 승률 · ~2020 · 2021~)"]
    cache = {}
    for n in (200, 240, 250):
        log(f"{n}일선…")
        cache[n] = trades(n, EXIT_MAIN)
        for k in (50, 100, 200, 300):
            r, past, _ = stat(cache[n], k)
            L.append(f"  {n}일선 · 시총 {k:>3}위 안  {cell(r, past)}")
    L += ["", "2. 청산 비교 (240일선 · 100위 안)"]
    main_t = cache[240]
    for name, ex in EXITS:
        log(name + "…")
        t = main_t if ex == EXIT_MAIN else trades(240, ex)
        r, past, _ = stat(t, 100)
        L.append(f"  {name:<22} {cell(r, past)}")
    r, past, d = stat(main_t, 100)
    L += ["", "3. 해마다 (240일선 · 100위 안 · +10/−10/20일)"]
    if len(r):
        s = pd.Series(r, index=pd.DatetimeIndex(d))
        g = s.groupby(s.index.year)
        row = [f"{y} {len(x)}건 {x.mean():+.1f}%" for y, x in g]
        for i in range(0, len(row), 6):
            L.append("  " + " · ".join(row[i:i + 6]))
        top = np.sort(r)[::-1]
        L.append(f"  가장 좋았던 5건 빼면 평균 {top[5:].mean():+.2f}% · 10건 빼면 {top[10:].mean():+.2f}%")

    L += ["", "4. 계좌 (5천만 · 1회 최대 2천만 · 실현 손익 기준)"]
    cand = shim(main_t, 100)
    for pct, label in ((0.10, "혼자 · 계좌 10% × 하루 10"), (0.20, "혼자 · 계좌 20% × 하루 5")):
        sres = simulate(cand, alldays, CAPITAL, None, pct, int(1 / pct), CAP)
        L.append(f"  {label:<26} 연 {sres['cagr']:+.1f}% · 2021~ {sres['oos_cagr'] or 0:+.1f}% · 낙폭 {sres['mdd']:.1f}% · "
                 f"노는 돈 {sres['idle']:.0f}% · 산 수 {sres['taken']}")
    log("지금 앱과 합치기…")
    v2b = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    days = pd.DatetimeIndex(alldays)
    first = pd.Timestamp(v2b.fill.min()) if len(v2b.fill) else days[0]
    days = days[days >= max(pd.Timestamp("2011-01-01"), first)]
    k = index_load("KOSPI")
    kospi = k.reindex(k.index.union(days)).ffill().reindex(days)
    kret = kospi.pct_change().fillna(0.0).to_numpy()
    on = _state(kospi, "ma100_40_hi")
    y2 = max((days[-1] - days[0]).days / 365.25, 0.5)

    def acc(rr: pd.Series):
        eq = (1 + rr).cumprod()
        late = rr[rr.index >= "2021-01-01"]
        return ((eq.iloc[-1] ** (1 / y2) - 1) * 100, float((eq / eq.cummax() - 1).min() * 100),
                ((1 + late).prod() - 1) * 100)

    r0, e0, _ = v2b_etf(v2b, days, kret, on)
    r1, e1, _ = v2b_etf(merge(v2b, cand), days, kret, on)
    for label, rr, e in (("지금 앱 (v2b + ETF)", r0, e0), ("지금 앱 + 대형주 240일선", r1, e1)):
        c, m, late = acc(rr)
        L.append(f"  {label:<26} 연 {c:+.1f}% · 낙폭 {m:.1f}% · 2021~ 누적 {late:+.0f}% · ETF 비중 {e * 100:.0f}%")
    L += ["", "판단 기준: 이웃 숫자(200·250일선, 50·200위)에서도 비슷하게 플러스이고, 몇 해·몇 건에 몰려 있지 않으며, "
              "지금 앱에 더했을 때 연 수익이 오르고 낙폭이 크게 나빠지지 않아야 넣을 만함.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"bigcap-240-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
