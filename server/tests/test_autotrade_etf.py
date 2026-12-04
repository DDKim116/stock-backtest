"""노는 돈 → 코스피200 ETF (autotrade_etf). FakeKw 로 하루 흐름·안전장치를 본다."""
import numpy as np
import pandas as pd
import pytest

from sbt import autotrade
from sbt.api.store import Store
from sbt.broker import kiwoom
from sbt.engine.spec import parse_text

from test_autotrade import TEXT, FakeKw, FakeRunner, T

ETF = "069500"


class EKw(FakeKw):
    """주문가능금액·평가액이 체결을 따라 움직이는 FakeKw + 장전 시간외 종가 매도."""

    def __init__(self):
        super().__init__()
        self.base_cash = 50_000_000
        self.prices = {ETF: 40_000}
        self.pre_reject = False  # 장전 시간외 종가를 거절 (모의가 안 받는 경우)
        self.pre_unsure = False
        self.mkt_unsure = set()  # 이 종목 시장가 매도는 '결과 모름'
        self.proceeds_ok = True  # 판 돈이 주문가능금액에 바로 잡힘

    def sell_preclose(self, mode, code, qty):
        assert mode == "mock"
        if self.pre_reject:
            raise kiwoom.KiwoomError("[2000](모의투자에서는 지원하지 않는 주문유형입니다)")
        if self.pre_unsure:
            raise kiwoom.KiwoomUncertain("주문번호를 받지 못했습니다")
        return self._new(side="sell", kind="pre_close", code=code, qty=qty)

    def sell_market(self, mode, code, qty):
        if code in self.mkt_unsure:
            raise kiwoom.KiwoomUncertain("주문번호를 받지 못했습니다")
        return super().sell_market(mode, code, qty)

    def cash(self, mode):
        c = self.base_cash
        for no, o in self.orders.items():
            f = self.fills.get(no)
            fq = f["qty"] if f else 0
            if o["side"] == "buy":
                c -= fq * f["price"] if f else 0
                if no not in self.dead:
                    c -= (o["qty"] - fq) * o.get("price", 0)
            elif f and self.proceeds_ok:
                c += fq * f["price"]
        return {"orderable": c}

    def balance(self, mode):
        b = super().balance(mode)
        for h in b["holdings"]:
            h["price"] = self.prices.get(h["code"], 10_000)
        b["assets"] = self.cash(mode)["orderable"] + sum(h["qty"] * h["price"] for h in b["holdings"])
        return b

    def etf_orders(self, **kw):
        return self.find(code=ETF, **kw)


def kospi(last="2026-10-23", up=True, n=150):
    idx = pd.bdate_range(end=last, periods=n)
    vals = np.linspace(2500, 3000, n) if up else np.r_[np.linspace(2500, 3000, n - 5), np.linspace(2900, 2400, 5)]
    return pd.Series(vals, index=idx)


@pytest.fixture
def eenv(tmp_path):
    store = Store(tmp_path / "app.sqlite3")
    sid = store.save("급락 반등 v2b · 시험", TEXT)["id"]
    kw, runner, sent = EKw(), FakeRunner(), []
    a = autotrade.Auto(store, kw, lambda ds: runner, lambda t, b: sent.append((t, b)), parse_text)
    a.retry_wait = 0
    a.set_settings(enabled=True, strategy_id=sid, mode="auto")
    a.index_loader = lambda key: kospi(up=True, last=a._idx_last)
    a._idx_last = "2026-10-23"
    return a, kw, runner, sent


def use_index(a, last=None, up=True):
    a._idx_last = last or a._idx_last
    a.index_loader = lambda key: kospi(last=a._idx_last, up=up)
    a._etf_sig = None


def logs(a):
    return [r["text"] for r in a._q("SELECT text FROM at_log ORDER BY id")]


def buy_day26(a, kw):
    """10/26(월) 켜진 날 15:10 매수 → 체결 → 마감."""
    a.set_settings(etf={"enabled": True})
    a.tick(T(26, 15, 10))
    nos = kw.etf_orders(side="buy")
    assert len(nos) == 1
    kw.fill(nos[0], 40_100)
    a.tick(T(26, 15, 32))
    return nos[0]


def plan_day27(a, runner):
    runner.days.append("2026-10-26")
    runner.rows["2026-10-26"] = [{"code": "000001", "name": "가", "signal_date": "2026-10-26", "close": 10_000, "value": 1e9}]
    use_index(a, "2026-10-26")
    a.tick(T(26, 20, 0))
    p = a.plans("2026-10-27")
    assert len(p) == 1 and p[0]["status"] == "approved" and p[0]["qty"] == 500
    return p[0]


def test_defaults_off(eenv):
    a, kw, runner, sent = eenv
    c = a.settings()["etf"]
    assert c["enabled"] is False and c["code"] == "069500" and c["entry_ma"] == 100 and c["exit_ma"] == 40 and c["sell_mode"] == "pre_close"
    with pytest.raises(ValueError):
        a.set_settings(etf={"ma": 5})
    with pytest.raises(ValueError):
        a.set_settings(etf={"sell_mode": "x"})


def test_on_buys_before_close(eenv):
    a, kw, runner, sent = eenv
    no = buy_day26(a, kw)
    o = kw.orders[no]
    assert o["side"] == "buy" and o["price"] == 40_200  # 현재가 +0.5% 지정가
    # 주문가능 5,000만 − 남길 현금(계좌 1% = 50만) − v2b 주문 0 → 4,950만 / 40,200
    assert o["qty"] == int(49_500_000 // (40_200 * 1.00015))
    h = a._etf_hold()
    assert h["qty"] == o["qty"] and h["avg"] == pytest.approx(40_100)
    v = a.view("2026-10-26")["etf"]
    assert v["signal"]["on"] is True and v["hold"]["qty"] == o["qty"]
    eq = a._q("SELECT etf FROM at_equity WHERE date = '2026-10-26'")[0]
    assert eq["etf"] == pytest.approx(o["qty"] * 40_000)


def test_next_day_partial_sell_then_buy(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    held = a._etf_hold()["qty"]
    plan_day27(a, runner)
    cash = kw.cash("mock")["orderable"]
    a.tick(T(27, 8, 31))  # 장전 시간외 종가로 모자란 만큼 +2%
    pre = kw.etf_orders(side="sell", kind="pre_close")
    assert len(pre) == 1
    short = 500 * 10_500 * 1.001 - cash
    assert kw.orders[pre[0]]["qty"] == int(np.ceil(short * 1.02 / 40_000))
    assert not kw.find(side="buy", code="000001")  # 아직 v2b 매수 전
    kw.fill(pre[0], 40_000)
    a.tick(T(27, 8, 50))
    assert len(kw.find(side="buy", code="000001")) == 1  # 판 돈으로 08:50 v2b 매수
    assert len(kw.etf_orders(side="sell")) == 1  # 더 팔지 않음
    assert a._etf_hold()["qty"] == held - kw.orders[pre[0]]["qty"]
    assert a.plans("2026-10-27")[0]["status"] == "ordered"
    days = a.daily()["etf_days"]
    assert days and days[0]["date"] == "2026-10-27" and days[0]["items"][0]["reason"].startswith("v2b 매수 자금")


def test_preclose_rejected_falls_back_to_open_then_buy(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    plan_day27(a, runner)
    kw.pre_reject = True
    a.tick(T(27, 8, 31))
    assert not kw.etf_orders(side="sell")
    assert any("시초가 매도로 바꿉니다" in t for t in logs(a))
    a.tick(T(27, 8, 50))
    mk = kw.etf_orders(side="sell", kind="market")
    assert len(mk) == 1
    assert not kw.find(side="buy", code="000001")  # ETF 매도 체결 전에는 v2b 매수를 내지 않는다
    p = a.plans("2026-10-27")[0]
    assert p["status"] == "approved" and "기다리는" in p["msg"]
    a.tick(T(27, 8, 55))
    assert not kw.find(side="buy", code="000001")
    kw.fill(mk[0], 39_800)  # 09:00 시초가 체결
    a.tick(T(27, 9, 0, 20))
    assert len(kw.find(side="buy", code="000001")) == 1
    assert a.plans("2026-10-27")[0]["status"] == "ordered"
    assert len(kw.etf_orders(side="sell")) == 1


def test_off_sells_all(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    held = a._etf_hold()["qty"]
    use_index(a, "2026-10-26", up=False)  # 어제 종가가 100일선 아래
    a.tick(T(27, 8, 31))
    pre = kw.etf_orders(side="sell")
    assert len(pre) == 1 and kw.orders[pre[0]]["qty"] == held
    kw.fill(pre[0], 39_000)
    a.tick(T(27, 8, 50))
    a.tick(T(27, 15, 10))  # 꺼진 날은 사지 않는다
    assert len(kw.etf_orders(side="buy")) == 1  # 10/26 것뿐
    assert a._etf_hold()["qty"] == 0
    r = a.daily()["etf_days"][0]
    assert r["pnl"] < 0  # 40,100 에 사서 39,000 에 팜


def test_off_open_mode_sells_at_open(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    a.set_settings(etf={"sell_mode": "open_then_buy"})
    use_index(a, "2026-10-26", up=False)
    a.tick(T(27, 8, 31))
    assert not kw.etf_orders(side="sell")  # 장전 매도 안 씀
    a.tick(T(27, 8, 50))
    mk = kw.etf_orders(side="sell", kind="market")
    assert len(mk) == 1 and kw.orders[mk[0]]["qty"] == a._etf_hold()["qty"]


def test_late_index_no_buy(eenv):
    a, kw, runner, sent = eenv
    use_index(a, "2026-10-22")  # 10/26 에는 10/23 지수가 있어야 함
    a.set_settings(etf={"enabled": True})
    a.tick(T(26, 15, 10))
    assert not kw.etf_orders()
    assert any("늦음" in t and "사지 않습니다" in t for t in logs(a))
    v = a.view("2026-10-26")["etf"]
    assert v["signal"]["on"] is None


def test_late_index_keeps_holding(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    use_index(a, "2026-10-22")  # 10/27 인데 10/22 까지만
    a.tick(T(27, 8, 31))
    a.tick(T(27, 8, 50))
    a.tick(T(27, 15, 10))
    assert len(kw.etf_orders()) == 1  # 팔지도 더 사지도 않음
    assert a._etf_hold()["qty"] > 0


def test_unknown_order_never_resent(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    plan_day27(a, runner)
    a.set_settings(etf={"sell_mode": "open_then_buy"})
    kw.mkt_unsure.add(ETF)
    a.tick(T(27, 8, 50))
    rows = a._etf_rows("date = '2026-10-27'")
    assert [r["status"] for r in rows] == ["unknown"]
    assert not kw.find(side="buy", code="000001")
    for hh, mm in ((8, 55), (9, 1), (9, 10), (9, 20)):
        a.tick(T(27, hh, mm))
    assert len(a._etf_rows("date = '2026-10-27'")) == 1  # 다시 내지 않음
    assert not kw.find(side="buy", code="000001")  # 판 돈을 기다림
    a.tick(T(27, 9, 25, 10))  # 09:25 가 지나면 되는 만큼만 (돈이 모자라 오늘만 유효 → 건너뜀)
    p = a.plans("2026-10-27")[0]
    assert p["status"] == "skipped" and "부족" in p["msg"]
    a.tick(T(27, 15, 10))
    assert len(kw.etf_orders(side="buy")) == 1  # 결과 모르는 주문이 있으면 오후에도 안 산다
    assert any("확인하는 중이라" in t for t in logs(a))
    a.tick(T(27, 15, 32))  # 마감: 체결 내역에 없고 잔고 그대로 → 미체결로 판정
    assert a._etf_rows("date = '2026-10-27'")[0]["status"] == "nofill"


def test_preclose_unknown_resolved_by_balance(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    plan_day27(a, runner)
    kw.pre_unsure = True
    a.tick(T(27, 8, 31))
    assert a._etf_rows("date = '2026-10-27'")[0]["status"] == "unknown"
    a.tick(T(27, 8, 35))
    assert len(a._etf_rows("date = '2026-10-27'")) == 1  # 장전 시간외 시간 안에서는 다시 내지 않음


def test_disabled_no_orders(eenv):
    a, kw, runner, sent = eenv
    plan_day27(a, runner)
    for d, hh, mm in ((26, 15, 10), (26, 15, 32), (27, 8, 31), (27, 8, 50), (27, 10, 0), (27, 15, 10)):
        a.tick(T(d, hh, mm))
    assert not kw.etf_orders()
    assert not a._etf_rows()


def test_real_mode_no_orders(eenv):
    a, kw, runner, sent = eenv
    a.set_settings(etf={"enabled": True})
    s = a.settings()
    s["account"] = "real"
    a._save(s)
    for d, hh, mm in ((26, 15, 10), (27, 8, 31), (27, 8, 50)):
        a.tick(T(d, hh, mm))
    assert not kw.orders
    assert kiwoom.ORDER_MODES == {"mock"}
    with pytest.raises(kiwoom.KiwoomError):
        kiwoom.sell_preclose("real", ETF, 1)  # 실전은 주문 함수에서도 막힘 (네트워크 전에)


def test_loss_guard_ignores_etf(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    a.set_settings(daily_loss_pct=8.0)
    kw.prices[ETF] = 35_000  # ETF −12.5% → 계좌 약 −12%
    a.tick(T(27, 10, 0))
    assert not a._state().get("halted")
    # v2b 쪽 손실은 그대로 잡는다: 계좌의 다른 돈이 줄면 멈춤
    kw.base_cash -= 5_000_000
    a._set_state(loss_check=None)
    a.tick(T(27, 10, 6))
    assert a._state().get("halted") == "2026-10-27"


def test_user_sold_in_hts(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    held = a._etf_hold()["qty"]
    a.tick(T(27, 10, 0))
    assert not any(r["code"] == ETF for r in a._state().get("untracked") or [])  # 들고 있는 ETF 는 경고 아님
    kw.manual[ETF] = -held  # 영웅문에서 전부 팜
    a.tick(T(27, 10, 3))
    a.tick(T(27, 10, 6))
    assert a._etf_hold()["qty"] == 0
    r = a._etf_rows("kind = 'manual'")
    assert len(r) == 1 and r[0]["side"] == "sell" and r[0]["filled"] == held
    assert not any("불일치" in t for t, _ in sent)
    assert any("키움 잔고에 맞춤" in t for t in logs(a))
    kw.manual[ETF] = -held + 30  # 다시 30주 직접 삼 → 알리기만, 앱 몫으로 가져오지 않음 (개인 보유)
    a.tick(T(27, 10, 9))
    a.tick(T(27, 10, 12))
    assert a._etf_hold()["qty"] == 0 and a.etf_base() == 30
    assert any("직접 매수로 보임" in t for t, _ in sent)
    assert not any(r["code"] == ETF for r in a._state().get("untracked") or [])


def test_min_order_skips_small_buy_but_not_funding_or_off(eenv):
    a, kw, runner, sent = eenv
    assert a.settings()["etf"]["min_order"] == 500_000
    buy_day26(a, kw)
    # 다음 날 남는 현금이 약 64만 → 최소 주문 100만으로 올리면 오후 매수 건너뜀
    a.set_settings(etf={"min_order": 1_000_000})
    use_index(a, "2026-10-26")
    a.tick(T(27, 15, 10))
    assert len(kw.etf_orders(side="buy")) == 1
    assert any("최소 주문" in t for t in logs(a))
    # v2b 자금용 매도: 모자란 돈이 작아도(최소 주문 미만) 필요한 만큼 1주 단위 올림으로 판다
    a.set_settings(etf={"min_order": 50_000_000})
    runner.days.append("2026-10-27")
    runner.rows["2026-10-27"] = [{"code": "000002", "name": "나", "signal_date": "2026-10-27", "close": 1_300, "value": 1e9}]
    use_index(a, "2026-10-27")
    a.tick(T(27, 20, 0))
    p = a.plans("2026-10-28")[0]
    cash = kw.cash("mock")["orderable"]
    short = p["qty"] * p["limit_price"] * 1.001 - cash
    assert 0 < short < 50_000_000
    a.tick(T(28, 8, 31))
    pre = kw.etf_orders(side="sell", kind="pre_close")
    assert len(pre) == 1 and kw.orders[pre[0]]["qty"] == int(np.ceil(short * 1.02 / 40_000))
    kw.fill(pre[0], 40_000)
    a.tick(T(28, 8, 50))
    # 꺼짐 전환: 금액과 상관없이 전량
    use_index(a, "2026-10-28", up=False)
    a.tick(T(29, 8, 31))
    off = [n for n in kw.etf_orders(side="sell", kind="pre_close") if n not in pre]
    assert len(off) == 1 and kw.orders[off[0]]["qty"] == a._etf_hold()["qty"]


# ---------------------------------------------------------------- 검수(돌돌이) 반영


def test_E1_loss_guard_record_only_when_prev_etf_missing(eenv):
    """전날 마감 ETF 평가액이 비어 있으면 ETF 를 빼지 못한다 → 그날 손실 한도는 기록만 (거짓 발동 없음)."""
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    a.set_settings(daily_loss_pct=8.0)
    a._x("UPDATE at_equity SET etf = NULL WHERE date = '2026-10-26'")
    kw.base_cash -= 5_000_000  # 진짜로 줄어도 이날은 기록만
    a.tick(T(27, 10, 0))
    assert not a._state().get("halted")
    assert any("기록만" in t for t in logs(a))


def test_E1_snapshot_uses_last_price_when_quote_missing(eenv):
    """마감 기록 때 ETF 현재가를 못 읽으면 마지막 가격(또는 평균가)으로 적는다 (NULL 이 아니게)."""
    a, kw, runner, sent = eenv
    a.set_settings(etf={"enabled": True})
    a.tick(T(26, 15, 10))
    no = kw.etf_orders(side="buy")[0]
    kw.fill(no, 40_100)
    real_bal = kw.balance

    def bal(mode):
        b = real_bal(mode)
        for h in b["holdings"]:
            if h["code"] == ETF:
                h["price"] = None
        return b

    kw.balance = bal
    kw.quotes = lambda mode, codes: {}
    a.tick(T(26, 15, 32))
    eq = a._q("SELECT etf FROM at_equity WHERE date = '2026-10-26'")[0]["etf"]
    assert eq == pytest.approx(kw.orders[no]["qty"] * 40_100)  # 마지막 가격이 없어 평균가로


def test_E1_manual_sell_offsets_in_loss_guard(eenv):
    """영웅문에서 ETF 를 직접 판 것은 오늘 흐름에 넣어 상쇄 (ETF 손익 0 으로 봄)."""
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    held = a._etf_hold()["qty"]
    kw.manual[ETF] = -held
    kw.base_cash += held * 40_000  # 판 돈
    a.tick(T(27, 10, 0))
    a.tick(T(27, 10, 3))
    assert a._etf_hold()["qty"] == 0
    assert a._etf_pnl_today(T(27, 10, 4), "mock", "2026-10-27") == pytest.approx(0, abs=1)


def test_E2_personal_069500_never_sold(eenv):
    """켜기 전부터 있던 069500 은 개인 보유(기준값) — 신호가 꺼져도 팔지 않고, 앱 몫으로 가져오지 않는다."""
    a, kw, runner, sent = eenv
    kw.manual = {ETF: 120}
    a.set_settings(etf={"enabled": True})
    assert a.etf_base() == 120 and a._etf_hold()["qty"] == 0
    assert a.view("2026-10-27")["etf"]["base"] == 120
    use_index(a, "2026-10-26", up=False)
    a.tick(T(27, 8, 31))
    a.tick(T(27, 8, 50))
    a.tick(T(27, 10, 0))
    assert not kw.etf_orders(side="sell")
    assert a._etf_hold()["qty"] == 0


def test_E2_sell_never_exceeds_app_share(eenv):
    """개인 120주 + 앱이 산 몫 → OFF 전량 매도는 앱 몫만."""
    a, kw, runner, sent = eenv
    kw.manual = {ETF: 120}
    no = buy_day26(a, kw)
    mine = kw.orders[no]["qty"]
    assert a._etf_hold()["qty"] == mine and a.etf_base() == 120
    use_index(a, "2026-10-26", up=False)
    a.tick(T(27, 8, 31))
    s = kw.etf_orders(side="sell")
    assert len(s) == 1 and kw.orders[s[0]]["qty"] == mine


def test_E2_manual_decrease_cuts_app_share_first(eenv):
    """영웅문에서 일부 줄면 앱 몫부터 줄인다 (보수적: 나중에 개인 보유분을 팔 일이 없게)."""
    a, kw, runner, sent = eenv
    kw.manual = {ETF: 100}
    no = buy_day26(a, kw)
    mine = kw.orders[no]["qty"]
    kw.manual[ETF] = 100 - 150  # 150주 직접 팜
    a.tick(T(27, 10, 0))
    a.tick(T(27, 10, 3))
    assert a._etf_hold()["qty"] == mine - 150 and a.etf_base() == 100


def test_E3_preclose_unknown_unverifiable_blocks_more_sells(eenv):
    """장전 시간외 결과 모름 + 미체결 조회 안 됨 → '확인 필요', 시초가 매도 안 함, v2b 는 현금 되는 만큼 (기다리지 않음)."""
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    plan_day27(a, runner)
    kw.pre_unsure = True  # kw.list_open = False (미체결 조회 안 됨)
    a.tick(T(27, 8, 31))
    a.tick(T(27, 8, 50))
    assert not kw.etf_orders(side="sell")  # 시초가 매도를 새로 내지 않음
    rows = a._etf_rows("date = '2026-10-27'")
    assert [r["status"] for r in rows] == ["unknown"]
    assert any("확인 필요" in t for t in logs(a))
    p = a.plans("2026-10-27")[0]
    assert p["status"] == "skipped" and "부족" in p["msg"]  # 기다리지 않고 지금 현금으로 판단
    a.tick(T(27, 15, 32))  # 마감: 장이 끝났으니 잔고로 판정
    assert a._etf_rows("date = '2026-10-27'")[0]["status"] == "nofill"


def test_E3_preclose_unknown_verified_nofill_then_open_sell(eenv):
    """체결 내역을 정상으로 읽었고 미체결에도 없으면 미체결로 판정 → 08:50 시초가로 부족분 매도."""
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    plan_day27(a, runner)
    kw.pre_unsure = True
    kw.list_open = True
    a.tick(T(27, 8, 31))
    a.tick(T(27, 8, 50))
    assert a._etf_rows("date = '2026-10-27'")[0]["status"] == "nofill"
    assert len(kw.etf_orders(side="sell", kind="market")) == 1


def test_S1_preclose_ignores_proposed(eenv):
    """장전 단계 필요 금액에는 승인된 것만 (승인 대기는 넣지 않음)."""
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    a.set_settings(mode="approve")
    plan_day27_proposed = runner
    runner.days.append("2026-10-26")
    runner.rows["2026-10-26"] = [{"code": "000001", "name": "가", "signal_date": "2026-10-26", "close": 10_000, "value": 1e9}]
    use_index(a, "2026-10-26")
    a.tick(T(26, 20, 0))
    assert a.plans("2026-10-27")[0]["status"] == "proposed"
    a.tick(T(27, 8, 31))
    assert not kw.etf_orders(side="sell")
    a.approve(a.plans("2026-10-27")[0]["id"], True, T(27, 8, 40))
    a.tick(T(27, 8, 50))  # 승인되면 시초가 매도 경로가 처리
    assert len(kw.etf_orders(side="sell", kind="market")) == 1
    del plan_day27_proposed


def test_S2_finish_needs_two_looks(eenv):
    """마감 직후 잔고 반영이 늦은 한 번만으로는 '직접 매도'로 기록하지 않는다."""
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    held = a._etf_hold()["qty"]
    use_index(a, "2026-10-26")
    a.tick(T(27, 15, 10))  # 남는 현금이 적어 안 삼 (또는 삼) — 마감 전 상태
    kw.manual[ETF] = -held  # 마감 직후 잔고에 잠깐 0 으로 보임
    a._etf_odd = 0
    a.tick(T(27, 15, 32))
    assert not a._etf_rows("kind = 'manual'")


def test_emergency_keeps_etf_by_default(eenv):
    a, kw, runner, sent = eenv
    buy_day26(a, kw)
    a.emergency(T(27, 10, 0), sell_all=True)
    assert not kw.etf_orders(side="sell")
    a.emergency(T(27, 10, 1), sell_all=True, sell_etf=True)
    s = kw.etf_orders(side="sell", kind="market")
    assert len(s) == 1 and kw.orders[s[0]]["qty"] == a._etf_hold()["qty"]


# ---------------------------------------------------------------- 규칙 A (100일선 위에서 사고 40일선 아래에서 팜)


def _path(*legs):
    """구간별 직선으로 이은 지수 (영업일)."""
    vals = np.concatenate([np.linspace(a, b, n) for a, b, n in legs])
    return pd.Series(vals, index=pd.bdate_range(end="2026-10-23", periods=len(vals)))


def _sig(a, s):
    a.index_loader = lambda key: s
    a._etf_sig = None
    return a.etf_signal(autotrade.next_trading_day(s.index[-1].date()))


def test_rule_a_hysteresis(eenv):
    a, kw, runner, sent = eenv
    base = [(2000, 2600, 200)]  # 꾸준히 올라 100·40일선 위 → ON
    s1 = _path(*base)
    assert _sig(a, s1)["on"] is True
    # 역배열(40일선 < 100일선)에서 100일선 위로 튀어 ON → 다시 100일선 아래로 빠지면 40일선 위라도 OFF (규칙 A2)
    s2 = _path((2000, 2600, 150), (2600, 2200, 80), (2200, 2550, 8), (2550, 2400, 3))
    g = _sig(a, s2)
    assert g["ma_exit"] < g["close"] < g["ma"] and g["on"] is False
    # 40일선 아래로 → OFF
    s3 = _path(*base, (2600, 2350, 10))
    g = _sig(a, s3)
    assert g["close"] < g["ma_exit"] and g["on"] is False
    # 40일선 위로 돌아왔지만 100일선 아래 → OFF 유지
    s4 = _path(*base, (2600, 2350, 10), (2350, 2200, 60), (2200, 2300, 15))
    g = _sig(a, s4)
    assert g["close"] > g["ma_exit"] and g["close"] < g["ma"] and g["on"] is False and g["kept"]
    # 다시 100일선(과 40일선) 위 → ON
    s5 = _path(*base, (2600, 2350, 10), (2350, 2200, 60), (2200, 2900, 60))
    g = _sig(a, s5)
    assert g["close"] > g["ma"] and g["close"] > g["ma_exit"] and g["on"] is True


def test_rule_a_matches_research32_state(eenv):
    """같은 지수 이력으로 research32._state('ma100_40_hi') (규칙 A2) 와 매일 같은 상태."""
    from sbt import research32
    from sbt.autotrade_etf import hysteresis_state

    rng = np.random.default_rng(7)
    k = pd.Series(2500 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, 900))), index=pd.bdate_range(end="2026-10-23", periods=900))
    ref = research32._state(k, "ma100_40_hi")  # ref[i] = k[i-1] 까지 보고 정한 i 일 상태
    flips = 0
    for i in range(101, len(k)):
        on = hysteresis_state(k.iloc[:i], 100, 40)[0]
        assert on == bool(ref[i]), i
        flips += i > 101 and bool(ref[i]) != bool(ref[i - 1])
    assert flips >= 4  # 실제로 여러 번 바뀌는 이력에서 비교했는지


def test_rule_a_settings_migration(eenv):
    a, kw, runner, sent = eenv
    raw = a.store.get_setting("autotrade", {})
    raw["etf"] = {"enabled": False, "ma": 120}  # 예전 저장값
    a.store.set_setting("autotrade", raw)
    c = a.settings()["etf"]
    assert c["entry_ma"] == 120 and c["exit_ma"] == 40 and "ma" not in c
    with pytest.raises(ValueError):
        a.set_settings(etf={"exit_ma": 150})  # exit_ma > entry_ma
    a.set_settings(etf={"exit_ma": 60})
    assert a.settings()["etf"]["exit_ma"] == 60


def test_emergency_sell_all_sells_app_share_only(eenv):
    """비상 정지 + 전부 팔기: 노는 돈 ETF 도 앱이 산 몫만 시장가 (개인 보유분은 그대로)."""
    a, kw, runner, sent = eenv
    kw.manual = {ETF: 120}
    no = buy_day26(a, kw)
    mine = kw.orders[no]["qty"]
    a.emergency(T(27, 10, 0), sell_all=True, sell_etf=True)
    s = kw.etf_orders(side="sell", kind="market")
    assert len(s) == 1 and kw.orders[s[0]]["qty"] == mine
    assert a.etf_base() == 120


def test_first_day_no_prev_etf_still_guards(eenv):
    """ETF 를 처음 켠 날(전날 etf 칸이 비었고 앱 몫 0주) → 손실 한도는 정상 판정 (v2b 손실을 막음)."""
    a, kw, runner, sent = eenv
    a.set_settings(daily_loss_pct=8.0)
    a._x("INSERT OR REPLACE INTO at_equity (date, assets, pnl, ts, etf) VALUES ('2026-10-26', 50000000, 0, '2026-10-26T15:31', NULL)")
    a.set_settings(etf={"enabled": True})
    assert a._etf_pnl_today(T(27, 10, 0), "mock", "2026-10-27") == 0.0
