"""볼린저 밴드 박스권 매매 — 고점에서 내려와 바닥을 다지며 횡보할 때 밴드 하단에서 산다.

  python -m sbt.data.cli bb-box

볼린저 밴드 = 20일선 ± 2σ(20일). 모두 신호 다음날 시가 매수 · 비용 차감(왕복 0.23%).
박스권(바닥 다지기) 조건:
  고점 대비 30% 넘게 내려와 있음(250일 최고가 ≥ 종가 × 1.3) · 최근 60일 고가/저가 폭 35% 이내 · 20일선이 20일 전과 ±5% 안(평평)
A. 하단 매수 → 중심선(20일선)에서 절반 · 상단에서 나머지 절반 팔기
   신호: 저가가 하단에 닿고 종가는 하단 위로 마감 · 손절: 종가가 하단 아래로 마감하면 다음날 시가 · 최대 30일
B. 전저점 + 하단 매수 → +5% (또는 +10%) 익절, 하단 아래로 마감하면 다음날 시가에 손절 · 최대 20일
   신호: A 신호 + 저가가 60일 전저점의 3% 안 · 종가는 전저점 −2% 위
비교: 같은 신호인데 박스권 조건 없음 → 박스권 조건이 실제로 도움이 되는지
목표가(중심선·상단·+5/10%)는 장중 고가가 닿으면 그 가격(시가가 이미 위면 시가)에 판 것으로, 손절은 종가로 판단해 다음날 시가.
같은 날 목표와 손절(종가)이 함께면 목표가 먼저(장중) — 실제보다 조금 좋게 나올 수 있음.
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

LOW = "(이평(종가, 20) - 표준편차(종가, 20) * 2)"
BOX = ("최고(고가, 250) >= 종가 * 1.3\n그리고 최고(고가, 60) <= 최저(저가, 60) * 1.35\n"
       "그리고 절대값(이평(종가, 20) / 이전(이평(종가, 20), 20) - 1) <= 0.05")
TOUCH = f"저가 <= {LOW}\n그리고 종가 > {LOW}"
PRIOR = "저가 <= 이전(최저(저가, 60), 1) * 1.03\n그리고 종가 >= 이전(최저(저가, 60), 1) * 0.98"
BC, SK = 1.00015, 1 - 0.00215
CUT = np.datetime64("2021-01-01")
CAPITAL = 50_000_000


def walk(p: Panel, sig: np.ndarray, mid: np.ndarray, lo: np.ndarray, up: np.ndarray, mode: str, tgt: float, maxd: int):
    """mode 'A' = 중심선 절반 · 상단 절반, 'B' = +tgt% 전량. 반환 [(신호행, 체결행, 청산행, 수익%, 사유)]."""
    O, H, C = p.cols["open"], p.cols["high"], p.cols["close"]
    out, busy = [], {}
    for s in np.sort(sig):
        g, end = p.gid[s], p.gend[s]
        if busy.get(g, -1) >= s or s + 1 > end:
            continue
        fr = s + 1
        e = O[fr]
        if not (e > 0):
            continue
        left, got, ex, why = 1.0, 0.0, -1, ""
        half = False
        stop_next = False
        for k in range(0, maxd):
            r = fr + k
            if r > end:
                break
            if stop_next:  # 어제 종가가 하단 아래 → 오늘 시가에 전부
                got += left * O[r]
                left, ex, why = 0.0, r, "하단 이탈"
                break
            if mode == "A":
                if not half and H[r] >= mid[r]:
                    px = O[r] if O[r] >= mid[r] else mid[r]
                    got += 0.5 * px
                    left, half = 0.5, True
                if half and H[r] >= up[r]:
                    px = O[r] if O[r] >= up[r] else up[r]
                    got += left * px
                    left, ex, why = 0.0, r, "상단"
                    break
            else:
                t = e * (1 + tgt / 100)
                if H[r] >= t:
                    got += left * (O[r] if O[r] >= t else t)
                    left, ex, why = 0.0, r, f"+{tgt:g}%"
                    break
            if C[r] < lo[r]:
                stop_next = True
            if k == maxd - 1:
                got += left * C[r]
                left, ex, why = 0.0, r, "기간 끝"
        if ex < 0:
            busy[g] = end
            continue
        if mode == "A" and half and why != "상단":
            why = why + "(절반은 중심선)"
        out.append((s, fr, ex, (got * SK / (e * BC) - 1) * 100, why))
        busy[g] = ex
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
    mid = np.asarray(ev.eval(dsl.parse("이평(종가, 20)")), dtype=float)
    sd = np.asarray(ev.eval(dsl.parse("표준편차(종가, 20)")), dtype=float)
    lo, up = mid - 2 * sd, mid + 2 * sd
    alldays = np.unique(p.dates)
    yrs = max((alldays[-1] - alldays[0]).astype(int) / 365.25, 0.5)

    def signals(cond: str) -> np.ndarray:
        spec = _family_spec(f"[신호]\n{cond}\n[매수]\n다음날시가\n[청산]\n보유기간 = 10", ["코스피", "코스닥"])
        return _signals(runner, spec)

    def cell(r, past) -> str:
        if len(r) < 10:
            return f"{len(r):>7}건"
        return (f"{len(r):>7,}건 {len(r) / yrs:>5.0f} {r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}% "
                f"{r[past].mean() if past.any() else 0:>+6.2f}% {r[~past].mean() if (~past).any() else 0:>+6.2f}%")

    variants = [
        ("A 박스권 · 하단 매수 → 중심 반·상단 반", f"{BOX}\n그리고 {TOUCH}", "A", 0, 30),
        ("A' 박스권 조건 없음", TOUCH, "A", 0, 30),
        ("B5 박스권 · 전저점+하단 → +5%", f"{BOX}\n그리고 {TOUCH}\n그리고 {PRIOR}", "B", 5, 20),
        ("B10 박스권 · 전저점+하단 → +10%", f"{BOX}\n그리고 {TOUCH}\n그리고 {PRIOR}", "B", 10, 20),
        ("B5' 박스권 조건 없음 → +5%", f"{TOUCH}\n그리고 {PRIOR}", "B", 5, 20),
    ]
    L = [f"볼린저 밴드 박스권 매매 · {dt.date.today()} · 국내 2010~ · 다음날 시가 매수 · 비용 차감", "",
         "칸: 거래 · 1년 · 평균 · 승률 · ~2020 · 2021~"]
    keep = {}
    for name, cond, mode, tgt, maxd in variants:
        log(name + "…")
        tr = walk(p, signals(cond), mid, lo, up, mode, tgt, maxd)
        if not tr:
            L += ["", f"■ {name}: 거래 없음"]
            continue
        s, fr, ex, r, why = (np.array([x[i] for x in tr]) for i in range(5))
        past = p.dates[s] < CUT
        g = rk[s]
        L += ["", f"■ {name}", f"  {'전체':<10} {cell(r, past)}   평균 보유 {(ex - fr).mean():.1f}일"]
        for gname, a, b in GROUPS:
            m = (g > a) & (g <= b)
            L.append(f"  {gname:<10} {cell(r[m], past[m])}")
        for w in sorted(set(why), key=lambda x: -(why == x).sum()):
            m = why == w
            L.append(f"  청산 {w:<18} {m.mean() * 100:>4.0f}% · 평균 {r[m].mean():+.2f}%")
        win, loss = r[r > 0], r[r <= 0]
        if len(win) and len(loss):
            L.append(f"  이길 때 평균 {win.mean():+.2f}% · 질 때 평균 {loss.mean():+.2f}%")
        ser = pd.Series(r, index=pd.DatetimeIndex(p.dates[s]))
        yy = [f"{y} {x.mean():+.1f}%({len(x)})" for y, x in ser.groupby(ser.index.year)]
        for i in range(0, len(yy), 6):
            L.append("    " + " · ".join(yy[i:i + 6]))
        keep[name] = (s, fr, ex, r)
    L += ["", "계좌 (5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만 · 현금만 · 실현 손익 기준)"]
    for name, (s, fr, ex, r) in keep.items():
        sh = Shim(p.codes[s].astype(str), p.dates[fr], p.dates[ex], r, np.ones(len(r), bool), p.cols["value"][s])
        res = simulate(sh, alldays, CAPITAL, None, 0.10, 10, 20_000_000)
        L.append(f"  {name.split()[0]:<5} 연 {res['cagr']:+.1f}% · 2021~ {res['oos_cagr'] or 0:+.1f}% · 낙폭 {res['mdd']:.1f}% · "
                 f"노는 돈 {res['idle']:.0f}%")
    L += ["", "참고: v2b 는 거래당 +2.53% · 계좌 연 17.6% · 낙폭 −17.7%.",
          "판단: 박스권 조건이 있는 쪽(A·B)이 없는 쪽(A'·B5')보다 확실히 좋아야 '박스권에서 쓸 만하다'가 맞음.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"bb-box-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
