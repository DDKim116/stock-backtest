"""래리 코너스 RSI(2) — 유튜브 영상('RSI 이렇게 쓰니까 123전 120승') 그대로.

  python -m sbt.data.cli rsi2-video

규칙 (영상 · 제미나이 정리 기준):
  대상: 종가 > 200일선 · 매수: RSI(2) < 5 로 마감한 날 그 종가에
  매도: 종가 > 5일선 으로 마감한 날 그 종가에 · 손절: 종가 < 200일선 이면 그 종가에 · 최대 10거래일(10봉째 종가)
  같은 종목은 들고 있는 동안 새 신호를 받지 않음 · 비용 차감(왕복 0.23%)
비교: ① 영상 그대로 ② + 시장 조건(지수 100일선 위) ③ 영상 그대로인데 다음날 시가 매수·청산도 다음날 시가(지난번 bull-dip 방식)
계좌: 한 종목 1%(영상) · 한 종목 10% × 하루 10종목 — 5천만 · 현금만 · 실현 손익 기준
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import breadth, config
from .data.indices import attach as indices_attach
from .data.panel import Panel
from .engine import dsl
from .engine.run import Runner
from .research import _family_spec
from .research2 import _signals
from .research10 import simulate
from .research28 import GROUPS, _rank
from .research33 import Shim

BASE = "종가 > 이평(종가, 200)\n그리고 rsi(2) < 5"
MKT = "\n그리고 지수 > 이평(지수, 100)"
MAXD = 10
BC, SK = 1.00015, 1 - 0.00215
CUT = np.datetime64("2021-01-01")
CAPITAL = 50_000_000


def walk(p: Panel, sig: np.ndarray, ma5: np.ndarray, ma200: np.ndarray, next_open: bool):
    """종목마다 차례로: 들고 있는 동안 새 신호는 건너뜀. 반환 (신호 행, 체결 행, 청산 행, 수익률%, 사유)."""
    c, o = p.cols["close"], p.cols["open"]
    out = []
    busy_until: dict[int, int] = {}
    for s in np.sort(sig):
        g = p.gid[s]
        if busy_until.get(g, -1) >= s:
            continue
        end = p.gend[s]
        if next_open:
            if s + 1 > end:
                continue
            fr, entry = s + 1, o[s + 1]
        else:
            fr, entry = s, c[s]
        if not (entry > 0):
            continue
        ex, why = -1, ""
        for k in range(1, MAXD + 1):
            r = s + k
            if r > end:
                break
            if c[r] < ma200[r]:
                ex, why = r, "200일선 깸"
            elif c[r] > ma5[r]:
                ex, why = r, "5일선 위"
            elif k == MAXD:
                ex, why = r, "10봉"
            if ex >= 0:
                break
        if ex < 0:
            busy_until[g] = end
            continue
        price = c[ex]
        if next_open:  # 지난번 방식: 조건은 종가로 보고 다음날 시가에 판다
            if ex + 1 > end:
                busy_until[g] = end
                continue
            ex, price = ex + 1, o[ex + 1]
        out.append((s, fr, ex, (price * SK / (entry * BC) - 1) * 100, why))
        busy_until[g] = ex
    return out


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    p = panel
    rk = _rank(p)
    ev = dsl.Evaluator(p)
    ma5 = np.asarray(ev.eval(dsl.parse("이평(종가, 5)")), dtype=float)
    ma200 = np.asarray(ev.eval(dsl.parse("이평(종가, 200)")), dtype=float)
    alldays = np.unique(p.dates)
    yrs = max((alldays[-1] - alldays[0]).astype(int) / 365.25, 0.5)

    def signals(cond: str) -> np.ndarray:
        spec = _family_spec(f"[신호]\n{cond}\n[매수]\n당일종가\n[청산]\n보유기간 = 10", ["코스피", "코스닥"])
        return _signals(runner, spec)

    def cell(r, past) -> str:
        if len(r) < 10:
            return f"{len(r):>7}건"
        return (f"{len(r):>7,}건 {len(r) / yrs:>5.0f} {r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}% "
                f"{r[past].mean() if past.any() else 0:>+6.2f}% {r[~past].mean() if (~past).any() else 0:>+6.2f}%")

    L = [f"래리 코너스 RSI(2) · 영상 그대로 · {dt.date.today()} · 국내 2010~ · 비용 차감", "",
         "칸: 거래 · 1년 · 평균 · 승률 · ~2020 · 2021~"]
    variants = [("① 영상 그대로 (종가 매수·종가 매도)", BASE, False),
                ("② ① + 시장(지수 100일선 위)", BASE + MKT, False),
                ("③ ① 인데 다음날 시가 매수·매도", BASE, True)]
    keep = {}
    for name, cond, nxt in variants:
        log(name + "…")
        tr = walk(p, signals(cond), ma5, ma200, nxt)
        if not tr:
            L += ["", f"■ {name}: 거래 없음"]
            continue
        s, fr, ex, r, why = (np.array([x[i] for x in tr]) for i in range(5))
        past = p.dates[s] < CUT
        g = rk[s]
        hold = ex - fr
        L += ["", f"■ {name}", f"  {'전체':<10} {cell(r, past)}   평균 보유 {hold.mean():.1f}일"]
        for gname, a, b in GROUPS:
            m = (g > a) & (g <= b)
            L.append(f"  {gname:<10} {cell(r[m], past[m])}")
        for w in ("5일선 위", "200일선 깸", "10봉"):
            m = why == w
            if m.any():
                L.append(f"  청산 {w:<8} {m.mean() * 100:>4.0f}% · 평균 {r[m].mean():+.2f}%")
        win, loss = r[r > 0], r[r <= 0]
        if len(win) and len(loss):
            L.append(f"  이길 때 평균 {win.mean():+.2f}% · 질 때 평균 {loss.mean():+.2f}% · 가장 나빴던 거래 {r.min():+.1f}%")
        ser = pd.Series(r, index=pd.DatetimeIndex(p.dates[s]))
        yy = [f"{y} {x.mean():+.1f}%({len(x)})" for y, x in ser.groupby(ser.index.year)]
        for i in range(0, len(yy), 6):
            L.append("    " + " · ".join(yy[i:i + 6]))
        # 하루에 신호가 몰린 날 (영상의 '123전 120승' 같은 날)
        day = ser.groupby(ser.index).agg(["size", "mean", lambda x: (x > 0).mean()])
        day.columns = ["n", "avg", "win"]
        big = day[day["n"] >= 50]
        if len(big):
            L.append(f"  하루 신호 50건 넘은 날 {len(big)}일: 그날들 평균 {big['avg'].mean():+.2f}% · 승률 {big['win'].mean() * 100:.0f}% "
                     f"(가장 좋았던 날 {big['win'].max() * 100:.0f}% · 가장 나빴던 날 {big['win'].min() * 100:.0f}%)")
        keep[name] = (s, fr, ex, r)

    L += ["", "계좌 (5천만 · 현금만 · 실현 손익 기준 · 같은 날 신호는 거래대금 작은 순)"]
    for name, (s, fr, ex, r) in keep.items():
        sh = Shim(p.codes[s].astype(str), p.dates[fr], p.dates[ex], r, np.ones(len(r), bool), p.cols["value"][s])
        for pct, daily, label in ((0.01, 100, "한 종목 1% (영상)"), (0.10, 10, "한 종목 10% × 하루 10")):
            res = simulate(sh, alldays, CAPITAL, None, pct, daily, None)
            L.append(f"  {name[:2]} {label:<20} 연 {res['cagr']:+.1f}% · 2021~ {res['oos_cagr'] or 0:+.1f}% · "
                     f"낙폭 {res['mdd']:.1f}% · 노는 돈 {res['idle']:.0f}%")
    L += ["", "참고: v2b 는 거래당 +2.53% · 계좌 연 17.6% · 낙폭 −17.7%. 지난번 bull-dip 의 RSI2(다음날 시가 · 손절 −7% · 지수 100일선 위)는 "
              "거래당 +0.14%(2021~ −0.08%).",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"rsi2-video-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
