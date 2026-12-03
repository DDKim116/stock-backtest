import types

import numpy as np
import pandas as pd

from sbt import research32 as r32


def _leg():
    d = pd.bdate_range("2024-01-01", periods=10)
    return d, types.SimpleNamespace(
        code=np.array(["A"]), fill=np.array([d[2]], dtype="datetime64[ns]"),
        exit=np.array([d[4]], dtype="datetime64[ns]"), done=np.array([True]),
        ret=np.array([10.0]), value=np.array([1e9]))


def test_cash_only_realizes_trade():
    days, g = _leg()
    r, share, n = r32.v2b_etf(g, days, np.zeros(len(days)), None)
    eq = (1 + r).prod() * r32.CAPITAL
    assert n == 1 and share == 0
    assert abs(eq - (r32.CAPITAL + 5_000_000 * 0.10)) < 1  # 10% 매수금 500만 × +10%


def test_idle_cash_in_etf_and_sold_to_buy():
    days, g = _leg()
    ret = np.full(len(days), 0.01)  # 지수 매일 +1%
    r, share, n = r32.v2b_etf(g, days, ret, np.ones(len(days), bool))
    assert n == 1 and share > 0.8  # 산 날에도 ETF 를 팔아 v2b 종목을 샀음
    eq = (1 + r).prod() * r32.CAPITAL
    assert eq > r32.CAPITAL * 1.08  # ETF 수익 + v2b 수익


def test_filter_off_keeps_cash():
    days, g = _leg()
    r, share, n = r32.v2b_etf(g, days, np.full(len(days), -0.02), np.zeros(len(days), bool))
    assert share == 0 and n == 1
