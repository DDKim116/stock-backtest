"""RSI 30 회복 매수 — 과매도(RSI ≤ 30 + 볼린저 하단 터치) 뒤 RSI 가 30 위로 다시 올라오는 날 사면?

  python -m sbt.data.cli rsi-bb

신호(그날 종가 기준, 다음날 시가 매수):
  준비: 최근 10거래일 안에 'RSI14 ≤ 30 이면서 저가가 볼린저 하단(20일 · 2σ)에 닿은 날'이 있었다
  방아쇠: 오늘 RSI14 가 30 을 아래에서 위로 넘었다 (어제 ≤ 30 → 오늘 > 30)
조건 묶음:
  A 필터 없음 (비교용)
  B 종가 < 240일선
  C B + 역배열 (20일선 < 60일선 < 120일선 < 240일선)
청산 3가지: ① +10% / −7% / 5일 (v2b 와 같음) ② 20일선(볼린저 중심) 위로 마감하면 다음날 시가 · 손절 −7% · 최대 20일
           ③ 목표 없이 손절 −7% · 20일 보유
시총대: 신호 전달 말 코스피+코스닥 합친 시총 순위 1~100 · 101~300 · 301~800 · 801~.
비용 차감(매수 0.015% · 매도 0.015% + 세금 0.2%). 과거 ~2020 / 검증 2021~ 로 나눠 본다.
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np

from . import breadth, config
from .data.indices import attach as indices_attach
from .data.panel import Panel
from .engine.run import Runner
from .research import _family_spec
from .research2 import _signals, _sim
from .research7 import V2B, Leg
from .research10 import simulate
from .research28 import GROUPS, _rank

SETUP = "횟수(rsi(14) <= 30 그리고 저가 <= 이평(종가, 20) - 표준편차(종가, 20) * 2, 10) >= 1"
TRIGGER = "상향돌파(rsi(14), 30)"
FILTERS = [
    ("A 필터 없음", ""),
    ("B 240일선 아래", "그리고 종가 < 이평(종가, 240)"),
    ("C 240일선 아래 + 역배열", "그리고 종가 < 이평(종가, 240) 그리고 이평(종가, 20) < 이평(종가, 60) "
                            "그리고 이평(종가, 60) < 이평(종가, 120) 그리고 이평(종가, 120) < 이평(종가, 240)"),
]
EXITS = [
    ("① +10/−7/5일", "목표 = 10\n손절 = 7\n보유기간 = 5"),
    ("② 20일선 회복 매도", "목표 = 없음\n손절 = 7\n보유기간 = 20\n청산조건 = 종가 > 이평(종가, 20)"),
    ("③ 20일 보유 (손절만)", "목표 = 없음\n손절 = 7\n보유기간 = 20"),
]
CUT = np.datetime64("2021-01-01")
CAPITAL, PCT, CAP, DAILY = 50_000_000, 0.10, 20_000_000, 10


def spec_text(flt: str, ex: str) -> str:
    return f"[신호]\n{SETUP}\n그리고 {TRIGGER}\n{flt}\n[매수]\n다음날시가\n[청산]\n{ex}"


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    rk = _rank(panel)
    days = np.unique(panel.dates)
    yrs = max((days[-1] - days[0]).astype(int) / 365.25, 0.5)

    def cell(r: np.ndarray, past: np.ndarray) -> str:
        if len(r) < 10:
            return f"{len(r):>6}건{'':>27}"
        late = r[~past]
        return (f"{len(r):>6}건 {r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}% "
                f"{r[past].mean() if past.any() else 0:>+6.2f}% {late.mean() if len(late) else 0:>+6.2f}%")

    L = [f"RSI 30 회복 매수 · {dt.date.today()} · 국내 · 비용 차감 · 거래 1건 기준",
         "신호: 최근 10일 안에 RSI14 ≤ 30 + 볼린저 하단 터치 → 오늘 RSI14 가 30 위로 → 다음날 시가 매수", "",
         "칸: 거래 수 · 평균 · 승률 · 과거(~2020) 평균 · 검증(2021~) 평균"]
    v2b = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    vr = v2b.ret[v2b.done]
    L.append(f"참고 v2b: {len(vr):,}건 · 평균 {vr.mean():+.2f}% · 승률 {(vr > 0).mean() * 100:.0f}%")
    acc = []
    for fname, flt in FILTERS:
        L += ["", f"■ {fname}"]
        L.append(f"  {'청산':<18} {'시총대':<10} {'거래':>7} {'평균':>7} {'승률':>5} {'~2020':>7} {'2021~':>7}")
        for ename, ex in EXITS:
            log(f"{fname} · {ename}…")
            spec = _family_spec(spec_text(flt, ex), ["코스피", "코스닥"])
            t = _sim(runner, spec, _signals(runner, spec))
            done = ~np.isin(t.outcome_c, [0, 4])
            r = t.ret_c[done]
            sig = t.sig[done]
            past = panel.dates[sig] < CUT
            grk = rk[sig]
            L.append(f"  {ename:<18} {'전체':<10} {cell(r, past)}   (1년 {len(r) / yrs:.0f}건)")
            for gname, a, b in GROUPS:
                m = (grk > a) & (grk <= b)
                L.append(f"  {'':<18} {gname:<10} {cell(r[m], past[m])}")
            if fname.startswith("C") or fname.startswith("B"):
                g = Leg(ename, runner, spec, 0, DAILY)
                s = simulate(g, days, CAPITAL, None, PCT, DAILY, CAP)
                acc.append((f"{fname[:1]} {ename}", s))
    L += ["", "계좌로 굴리면 (5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만 · 현금만 · 실현 손익 기준)",
          f"  {'':<26} {'연 수익':>7} {'2021~':>7} {'최대 낙폭':>8} {'노는 돈':>6}"]
    for name, s in acc:
        L.append(f"  {name:<26} {s['cagr']:>+6.1f}% {s['oos_cagr'] or 0:>+6.1f}% {s['mdd']:>7.1f}% {s['idle']:>5.0f}%")
    L += ["", "읽는 법: 시총대 = 신호 전달 말 코스피+코스닥 합친 시총 순위(우선주·스팩 빼고). 시총 순위가 없는 종목은 전체에만 들어감. "
              "같은 종목은 신호가 이어지면 한 번만(엔진 기본). 평균이 +0.5% 아래면 비용·밀림을 생각하면 쓰기 어렵다.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"rsi-bb-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
