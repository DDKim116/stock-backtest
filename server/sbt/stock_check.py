"""한 종목이 v2b 조건에 왜 걸렸는지 최근 12거래일을 보여 준다 (읽기 전용).

  python -m sbt.stock_check 대신밸류리츠      (이름 일부나 종목코드)
"""
import os
import sys

import numpy as np

from sbt import breadth, config
from sbt.data.indices import attach
from sbt.data.indices import load as index_load
from sbt.data.panel import Panel
from sbt.engine import dsl

q = sys.argv[1] if len(sys.argv) > 1 else ""
p = Panel.load(config.dataset_dir(os.environ.get("DS", "kr")) / "prices.parquet")
attach(p, os.environ.get("DS", "kr"))
breadth.attach(p)
names, codes = p.names.astype(str), p.codes.astype(str)
hit = np.flatnonzero((codes == q) | (np.char.find(names, q) >= 0)) if q else np.zeros(0, int)
if not len(hit):
    sys.exit(f"'{q}' 종목을 못 찾음")
code = codes[hit[-1]]
rows = np.flatnonzero(codes == code)
ev = dsl.Evaluator(p)
X = {k: ev.eval(dsl.parse(s)) for k, s in {
    "ret5": "수익률(5)", "rsi": "rsi(14)", "idx": "지수", "idx5": "이전(지수, 5)", "val": "거래대금"}.items()}
print(f"{names[rows[-1]]} ({code}) · 시장 {p.markets[rows[-1]]} · 데이터 마지막 날 {str(p.dates.max())[:10]}")
print(f"{'날짜':<11} {'시가':>8} {'종가':>8} {'5일 수익률':>9} {'RSI14':>6} {'지수':>9} {'5일 전 지수':>10} {'지수 5일':>8}  조건")
for r in rows[-12:]:
    a = X["ret5"][r] <= -15
    b = X["rsi"][r] <= 25
    c = X["idx"][r] <= X["idx5"][r] * 0.97
    ch = (X["idx"][r] / X["idx5"][r] - 1) * 100
    mark = "".join(x if y else "·" for x, y in zip("ABC", (a, b, c)))
    print(f"{str(p.dates[r])[:10]:<11} {p.cols['open'][r]:>8,.0f} {p.cols['close'][r]:>8,.0f} {X['ret5'][r]:>+8.1f}% "
          f"{X['rsi'][r]:>6.1f} {X['idx'][r]:>9,.2f} {X['idx5'][r]:>10,.2f} {ch:>+7.1f}%  {mark}{'  ← v2b' if a and b and c else ''}")
print("조건: A = 5일 수익률 ≤ −15% · B = RSI14 ≤ 25 · C = 지수가 5거래일 전의 97% 이하")
mk = "KOSPI" if p.markets[rows[-1]] == "KOSPI" else "KOSDAQ"
s = index_load(mk)
if s is not None:
    print(f"\n{mk} 지수 파일 최근 8일: " + " · ".join(f"{d:%m-%d} {v:,.2f}" for d, v in s.tail(8).items()))
