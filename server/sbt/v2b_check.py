"""v2b 후보가 왜 없는지: 최근 8거래일 조건별 종목 수 (읽기 전용).  python -m sbt.v2b_check"""
import os
import numpy as np
from sbt import config, breadth
from sbt.data.panel import Panel
from sbt.data.indices import attach
from sbt.engine.run import Runner
from sbt.engine import dsl
from sbt.research import _family_spec
p = Panel.load(config.dataset_dir(os.environ.get("DS", "kr")) / "prices.parquet"); attach(p, os.environ.get("DS", "kr")); breadth.attach(p)
r = Runner(p, {"name": "kr", "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
C = {"5일 -15%": "수익률(5) <= -15", "RSI<=25": "rsi(14) <= 25", "지수 5일 -3%": "지수 <= 이전(지수, 5) * 0.97"}
m = {}
for k, c in C.items():
    s = _family_spec(f"[신호]\n{c}\n[매수]\n다음날시가\n[청산]\n목표 = 10\n손절 = 7\n보유기간 = 5", ["코스피", "코스닥"])
    try:
        m[k] = dsl.evaluate(s.signal, p, r.ev) & r._universe(s)
    except dsl.DSLError as e:
        print("!", k, e); m[k] = np.zeros(len(p.dates), bool)
days = np.unique(p.dates)[-8:]
print("날짜        5일-15%  +RSI<=25   코스피지수-3%  코스닥지수-3%  셋 다")
for d in days:
    w = p.dates == d
    a, b, c = m["5일 -15%"][w], m["RSI<=25"][w], m["지수 5일 -3%"][w]
    ks, kq = p.markets[w] == "KOSPI", p.markets[w] == "KOSDAQ"
    yn = lambda x: "예" if x.any() else "아니오"
    print(f"{str(d)[:10]}  {a.sum():7d}  {(a&b).sum():8d}   {yn(c[ks]):>10}  {yn(c[kq]):>11}  {(a&b&c).sum():5d}")
