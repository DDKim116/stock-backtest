"""종가 베팅 — 장 마감 때(종가) 사서 다음 날 판다. 그림 속 조건 그대로 + 더 나은 조합 찾기.

  python -m sbt.data.cli close-bet

매수: 신호일 종가(장 마감 직전 매수를 종가로 근사). 비용 차감(매수 0.015% · 매도 0.015% + 세금 0.2%).
청산: ⓐ 다음날 시가 ⓑ 다음날 종가 ⓒ 다음날 +3% 닿으면 익절·−3% 손절·아니면 종가 ⓓ 3일 뒤 종가
1부. 그림 조건: 회전율(거래대금 ÷ 시가총액) 3~8% · 거래량이 전날보다 많음 · 120일선 위(장기 하락 아님). 시총대별.
2부. 조합 찾기 (과거 ~2020 에서 고르고 2021~ 에서 확인 — 과거에 맞춘 것이 최근에도 통하는지):
     오늘 등락률 구간 × 고가 근처 마감 × 거래량 급증 × 60일선 위 × 시장(지수 20일선 위) — 64가지 × 청산 ⓐⓑ
3부. 2부에서 과거 1~5등을 계좌로 굴리면 (계좌 10% × 하루 10종목 · 1회 최대 2천만 · 판 돈은 다음 거래일부터)
"""
from __future__ import annotations

import datetime as dt
import itertools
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

EXITS = {
    "ⓐ 다음날 시가": "목표 = 없음\n손절 = 없음\n보유기간 = 2\n청산조건 = 종가 > 0",
    "ⓑ 다음날 종가": "목표 = 없음\n손절 = 없음\n보유기간 = 1",
    "ⓒ 다음날 ±3%": "목표 = 3\n손절 = 3\n보유기간 = 1",
    "ⓓ 3일 뒤 종가": "목표 = 없음\n손절 = 없음\n보유기간 = 3",
}
IMAGE = ("거래대금 / 시가총액 * 100 >= 3\n그리고 거래대금 / 시가총액 * 100 <= 8\n"
         "그리고 거래량 > 이전(거래량, 1)\n그리고 종가 > 이평(종가, 120)")
CHG = [("등락 0~5%", "등락률 > 0 그리고 등락률 <= 5"), ("등락 5~10%", "등락률 > 5 그리고 등락률 <= 10"),
       ("등락 10~20%", "등락률 > 10 그리고 등락률 <= 20"), ("등락 20~29%", "등락률 > 20 그리고 등락률 < 29")]
OPTS = [("고가 근처 마감", "종가 >= 고가 * 0.97"), ("거래량 2배", "거래량 >= 이평(거래량, 20) * 2"),
        ("60일선 위", "종가 > 이평(종가, 60)"), ("시장 20일선 위", "지수 > 이평(지수, 20)")]
CUT = np.datetime64("2021-01-01")
CAPITAL, PCT, CAP, DAILY = 50_000_000, 0.10, 20_000_000, 10
MIN_N = 300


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
    p_yrs = max((CUT - alldays[0]).astype(int) / 365.25, 0.5)
    l_yrs = max((alldays[-1] - CUT).astype(int) / 365.25, 0.5)

    def trades(sig: str, ex: str):
        spec = _family_spec(f"[신호]\n{sig}\n[매수]\n당일종가\n[청산]\n{ex}", ["코스피", "코스닥"])
        return _sim(runner, spec, _signals(runner, spec))

    def parts(t):
        done = ~np.isin(t.outcome_c, [event.NO_FILL, event.OPEN])
        r, s = t.ret_c[done], t.sig[done]
        return r, p.dates[s] < CUT, rk[s]

    def cell(r, past) -> str:
        if len(r) < 10:
            return f"{len(r):>7}건"
        return (f"{len(r):>7,}건 {len(r) / yrs:>5.0f} {r.mean():>+6.2f}% {(r > 0).mean() * 100:>4.0f}% "
                f"{r[past].mean() if past.any() else 0:>+6.2f}% {r[~past].mean() if (~past).any() else 0:>+6.2f}%")

    def shim(t) -> Shim:
        ok = t.fill_row >= 0
        er = t.exit_row_c[ok]
        dn = t.outcome_c[ok] != event.OPEN
        return Shim(p.codes[t.sig[ok]].astype(str), p.dates[t.fill_row[ok]],
                    np.where(er >= 0, p.dates[np.maximum(er, 0)], np.datetime64("NaT")),
                    np.where(dn, t.ret_c[ok], 0.0), dn, p.cols["value"][t.sig[ok]])

    L = [f"종가 베팅 · {dt.date.today()} · 국내 · 신호일 종가 매수 · 비용 차감(왕복 0.23%)", "",
         "1부. 그림 조건 (회전율 3~8% · 거래량 전날보다 많음 · 120일선 위)",
         "  칸: 거래 · 1년 · 평균 · 승률 · ~2020 · 2021~"]
    for ename, ex in EXITS.items():
        log(f"그림 조건 · {ename}…")
        r, past, g = parts(trades(IMAGE, ex))
        L.append(f"  {ename:<14} {'전체':<9} {cell(r, past)}")
        for gname, a, b in GROUPS:
            m = (g > a) & (g <= b)
            L.append(f"  {'':<14} {gname:<9} {cell(r[m], past[m])}")

    log("조합 찾기 (128가지)…")
    rows = []
    for (cname, ccond), flags in itertools.product(CHG, itertools.product([0, 1], repeat=len(OPTS))):
        conds = [ccond] + [c for (n, c), f in zip(OPTS, flags) if f]
        label = " · ".join([cname] + [n for (n, _), f in zip(OPTS, flags) if f])
        sig = "\n그리고 ".join(conds)
        for ename in ("ⓐ 다음날 시가", "ⓑ 다음날 종가"):
            r, past, _ = parts(trades(sig, EXITS[ename]))
            if past.sum() < MIN_N or (~past).sum() < 30:
                continue
            rows.append((label, ename, sig, r[past].mean(), r[~past].mean(), past.sum() / p_yrs, (~past).sum() / l_yrs,
                         (r[past] > 0).mean(), (r[~past] > 0).mean()))
    rows.sort(key=lambda x: -x[3])
    L += ["", f"2부. 조합 찾기 — 과거(~2020) 평균 순 상위 15 (과거 {MIN_N}건 이상) · 2021~ 에서 확인",
          f"  {'조건':<44} {'청산':<12} {'과거 평균':>8} {'승률':>5} {'1년':>5}   {'2021~ 평균':>9} {'승률':>5} {'1년':>5}"]
    for label, ename, _, pm, lm, pn, ln, pw, lw in rows[:15]:
        L.append(f"  {label:<44} {ename:<12} {pm * 1:>+7.2f}% {pw * 100:>4.0f}% {pn:>5.0f}   {lm:>+8.2f}% {lw * 100:>4.0f}% {ln:>5.0f}")
    if rows:
        pm = np.array([x[3] for x in rows])
        lm = np.array([x[4] for x in rows])
        corr = float(np.corrcoef(pm, lm)[0, 1]) if len(rows) > 2 else float("nan")
        L.append(f"  (전체 {len(rows)}가지 · 과거 평균과 2021~ 평균의 상관 {corr:+.2f} — 높을수록 과거에 좋던 게 최근에도 좋음)")
        best_late = sorted(rows, key=lambda x: -x[4])[:5]
        L.append("  참고: 2021~ 만 보고 고른 1~5등 (이렇게 고르면 과대평가됨)")
        for label, ename, _, pm_, lm_, *_ in best_late:
            L.append(f"    {label:<44} {ename:<12} 과거 {pm_:+.2f}% · 2021~ {lm_:+.2f}%")

    L += ["", "3부. 과거 1~5등을 계좌로 (5천만 · 계좌 10% × 하루 10 · 1회 최대 2천만 · 거래대금 작은 순 · 현금만)"]
    for label, ename, sig, *_ in rows[:5]:
        log(f"계좌: {label} {ename}…")
        s = simulate(shim(trades(sig, EXITS[ename])), alldays, CAPITAL, None, PCT, DAILY, CAP)
        L.append(f"  {label:<44} {ename:<12} 연 {s['cagr']:+.1f}% · 2021~ {s['oos_cagr'] or 0:+.1f}% · 낙폭 {s['mdd']:.1f}% · "
                 f"노는 돈 {s['idle']:.0f}%")
    L += ["", "읽는 법: 평균 = 거래 1건 수익(비용 뺀 뒤) · 그날 마감 직전에 실제로 종가에 살 수 있다고 가정(동시호가 매수). "
              "모의투자 수수료(0.35%)면 평균이 0.12%p 더 낮아짐. 계좌는 판 돈을 다음 거래일부터 쓰게 계산해 매일 회전하는 전략엔 "
              "조금 불리함. 상한가(29%↑)는 종가에 못 사는 경우가 많아 뺐음.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"close-bet-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
