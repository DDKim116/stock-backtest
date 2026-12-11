import datetime as dt
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    os.environ["SBT_DATA_DIR"] = str(d)
    import importlib

    from sbt import config
    importlib.reload(config)
    from sbt.data import build, synthetic
    synthetic.write(d / "demo", n_codes=40, start="2018-01-01", end="2020-12-31")
    build.build(d / "demo", log=lambda *a: None)
    from sbt.api import app as app_mod
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


TEXT = """[신호]
거래량 >= 거래량(1) * 5 AND 등락률 >= 10
[매수]
지정가 = (시가 + 종가) / 2
유효기간 = 5
[청산]
목표 = 3
보유기간 = 10
[대상]
시장 = 코스피, 코스닥
기간 = 2018-01-01 ~ 오늘
"""


def test_run_and_chart(client):
    r = client.post("/api/run", json={"dataset": "demo", "text": TEXT})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kind"] == "single" and j["summary"]["n_signals"] > 0
    assert any("가상" in c["text"] for c in j["checks"])
    code = j["trades"][0]["code"]
    c = client.get("/api/chart", params={"dataset": "demo", "code": code})
    assert c.status_code == 200 and len(c.json()["bars"]) > 100
    assert "index_name" in c.json() and "x" in c.json()["bars"][0]


def test_sweep(client):
    r = client.post("/api/run", json={"dataset": "demo", "text": TEXT.replace("목표 = 3", "목표 = [3, 5]")})
    assert r.status_code == 200 and len(r.json()["variants"]) == 2


def test_errors(client):
    r = client.post("/api/run", json={"dataset": "demo", "text": "[신호]\n등락률 >= 12%"})
    assert r.status_code == 422 and "%" in r.json()["detail"]
    r = client.post("/api/check-expr", json={"expr": "종가 > 이평(종가)"})
    assert r.json()["ok"] is False
    r = client.post("/api/run", json={"dataset": "kr", "text": TEXT})
    assert r.status_code == 409


def test_strategies(client):
    r = client.post("/api/strategies", json={"name": "급등 눌림", "text": TEXT})
    sid = r.json()["id"]
    assert any(s["id"] == sid for s in client.get("/api/strategies").json())
    client.delete(f"/api/strategies/{sid}")
    assert not any(s["id"] == sid for s in client.get("/api/strategies").json())


def test_scan(client):
    r = client.post("/api/scan", json={"dataset": "demo", "text": "[신호]\n등락률 >= 5\n"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["days"] == 5  # 지정가 기본 유효기간만큼
    assert j["since"] <= j["as_of"]
    for x in j["rows"]:
        assert j["since"] <= x["signal_date"] <= j["as_of"]
        assert x["change"] is None or x["change"] >= 5 - 1e-6
        assert x["kind"] in ("pending", "holding", "closed", "expired")
        if x["kind"] == "pending":
            assert x["limit"] is not None and x["fill_date"] is None
    r = client.post("/api/scan", json={"dataset": "demo", "text": "[신호]\n등락률 >= 5\n[매수]\n다음날시가\n"})
    assert r.json()["days"] == 1
    r = client.post("/api/scan", json={"dataset": "demo", "text": "[신호]\n등락률 >= [5, 6]\n"})
    assert r.status_code == 422


def test_explore(client):
    import time as _t
    text = "[신호]\n등락률 >= [5, 8]\n[청산]\n목표 = [3, 5]\n"
    r = client.post("/api/explore/plan", json={"dataset": "demo", "text": text})
    assert r.status_code == 200, r.text
    assert r.json()["n_combos"] == 4 and r.json()["user_defined"]
    r = client.post("/api/explore", json={"dataset": "demo", "text": text, "split": "2020-01-01"})
    assert r.status_code == 200, r.text
    jid = r.json()["id"]
    for _ in range(120):
        j = client.get(f"/api/explore/{jid}").json()
        if j["status"] != "running":
            break
        _t.sleep(0.5)
    assert j["status"] == "done", j
    res = j["result"]
    assert res["n_total"] == 4 and res["split"] == "2020-01-01"
    for row in res["passed"] + res["near_miss"]:
        assert row["is"]["n_complete"] + row["oos"]["n_complete"] == row["all"]["n_complete"]
    # 자동 범위: 신호 기준값 ±30%, 청산 후보
    r = client.post("/api/explore/plan", json={"dataset": "demo", "text": "[신호]\n등락률 >= 10\n"})
    axes = r.json()["axes"]
    assert axes[0]["values"] == [7.0, 10.0, 13.0]
    assert r.json()["n_combos"] == 3 * 27


def test_journal(client):
    from sbt import journal as J
    costs = {"buy_fee_pct": 0.0, "sell_fee_pct": 0.0, "sell_tax_pct": 0.0}
    # 분할 매수 2번(100@10, 100@12) → 평균 11, 분할 매도 50@15, 150@9
    fills = [{"side": "buy", "date": "2020-01-02", "price": 10, "qty": 100},
             {"side": "buy", "date": "2020-01-03", "price": 12, "qty": 100},
             {"side": "sell", "date": "2020-01-06", "price": 15, "qty": 50},
             {"side": "sell", "date": "2020-01-08", "price": 9, "qty": 150}]
    p = J.position(fills, costs, None)
    assert p["avg_buy"] == 11 and p["closed"]
    assert p["realized"] == (15 - 11) * 50 + (9 - 11) * 150  # 200 - 300 = -100
    assert p["ret"] == round(-100 / 2200 * 100, 2)
    p2 = J.position(fills[:3], costs, 13.0)  # 150주 보유 중, 현재가 13
    assert p2["status"] == "open" and p2["unrealized"] == (13 - 11) * 150 and p2["realized"] == 200
    import pytest as _pt
    with _pt.raises(J.JournalError):
        J.position(fills[:1] + [{"side": "sell", "date": "2020-01-03", "price": 11, "qty": 101}], costs, None)

    # API: 신호 종목 하나로 기록 → 전략 비교까지
    scan = client.post("/api/scan", json={"dataset": "demo", "text": "[신호]\n등락률 >= 3\n", "days": 20}).json()
    row = next(r for r in scan["rows"] if r["fill_date"])
    body = {"dataset": "demo", "code": row["code"], "signal_date": row["signal_date"],
            "strategy_name": "테스트", "strategy_text": "[신호]\n등락률 >= 3\n",
            "fills": [{"side": "buy", "date": row["fill_date"], "price": row["fill_price"], "qty": 10}]}
    r = client.post("/api/journal", json=body)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["name"] == row["name"] and t["pos"]["status"] == "open"
    assert t["compare"]["strategy"]["fill_date"] == row["fill_date"]
    r = client.post(f"/api/journal/{t['id']}/fills", json={"side": "sell", "date": row["fill_date"], "price": 1, "qty": 11})
    assert r.status_code == 422  # 보유 수량보다 많이
    r = client.post(f"/api/journal/{t['id']}/fills", json={"side": "sell", "date": t["last_date"], "price": t["last_close"], "qty": 10})
    assert r.status_code == 200 and r.json()["pos"]["closed"]
    st = client.get("/api/journal/stats", params={"dataset": "demo"}).json()
    assert st["closed"]["n"] == 1 and st["by_strategy"][0]["name"] == "테스트"
    assert client.get("/api/stocks", params={"dataset": "demo", "q": row["code"][:4]}).json()
    x = client.get("/api/journal/export", params={"dataset": "demo"})
    assert x.status_code == 200 and x.content[:2] == b"PK" and "attachment" in x.headers["content-disposition"]
    import io as _io
    import openpyxl as _ox
    wb = _ox.load_workbook(_io.BytesIO(x.content))
    assert wb.sheetnames == ["거래", "체결", "월별", "전략별"] and wb["체결"].max_row == 3
    assert client.delete(f"/api/journal/{t['id']}").json()["ok"]
    assert client.get("/api/journal", params={"dataset": "demo"}).json() == []


def test_notes(client):
    r = client.get("/api/notes")
    assert r.status_code == 200 and "제작 노트" in r.json()["html"]


def test_push_flow(client, monkeypatch):
    from sbt import push
    from sbt.api import app as app_mod

    sent = []
    monkeypatch.setattr(push, "send_one", lambda sub, payload, ttl=0: sent.append(payload))
    key = client.get("/api/push").json()["key"]
    assert len(push.unb64u(key)) == 65
    assert client.post("/api/push/test").status_code == 409  # 기기 없음
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}}
    r = client.post("/api/push/subscribe", json={"subscription": sub, "device": "Android"})
    assert len(r.json()["devices"]) == 1
    assert client.post("/api/push/test").json()["sent"] == 1
    sid = client.post("/api/strategies", json={"name": "알림 시험", "text": TEXT}).json()["id"]
    client.put("/api/push/prefs", json={"paper": True, "signals": [sid], "signals_empty": True})

    # 모투: 최근 신호 하나를 담아 둔다
    sc = client.post("/api/scan", json={"dataset": "demo", "text": TEXT, "days": 20}).json()
    spec = sc["spec"]
    b = client.post("/api/paper/books", json={"name": "알림", "dataset": "demo", "spec": spec,
                                              "capital": 10_000_000, "per_trade": 1_000_000, "auto": False}).json()
    row = sc["rows"][-1]
    client.post(f"/api/paper/books/{b['book']['id']}/trades", json={"code": row["code"], "signal_date": row["signal_date"]})

    evening = dt.datetime(2026, 10, 16, 20, 15)
    sent.clear()
    assert app_mod._push_tick(evening) == []  # 처음에는 지금까지의 것을 보낸 것으로만 친다
    st = app_mod.store.get_setting("push_state")
    as_of = st["asof"]["demo"]
    st["asof"]["demo"] = "2020-11-01"  # 새 거래일 데이터가 들어온 것처럼
    st["sent"] = []
    app_mod.store.set_setting("push_state", st)
    assert app_mod._push_tick(dt.datetime(2026, 10, 17, 2, 0)) == []  # 새벽에는 기다린다
    titles = app_mod._push_tick(evening)
    # 전략마다 따로 · 중간값 지정가 전략이라 제목에 '중간값', 라임 아이콘, 누르면 그 전략의 오늘 신호
    assert titles[0] == "[ 오늘 신호 - 중간값 ]" and sent[0]["link"] == f"#run/scan/{sid}"
    assert sent[0]["icon"] == "/notif/lime.png" and sent[0]["kind"] == "signal" and sent[0]["tag"].startswith(f"signal-{sid}-")
    assert any("모투 소식" in t for t in titles) and sent[-1]["tab"] == "paper" and sent[-1]["link"] == "#paper"
    # 알림함에도 남는다 (보낸 것 모두)
    inbox = client.get("/api/notifications").json()
    assert inbox["unread"] >= 3 and inbox["items"][0]["title"].startswith("[ 모투 소식")
    assert client.post("/api/notifications/read", json={"all": True}).json()["unread"] == 0
    assert app_mod._push_tick(evening) == []  # 같은 날 데이터는 한 번만

    client.post("/api/push/unsubscribe", json={"endpoint": sub["endpoint"]})
    assert client.get("/api/push").json()["devices"] == []


def test_macro_alert(client, monkeypatch):
    import pandas as pd

    from sbt import config, push
    from sbt.api import app as app_mod

    sent = []
    monkeypatch.setattr(push, "send", lambda store, title, body, tab="", tag="": sent.append((title, tab)))
    d = config.DATA_DIR / "fred"
    d.mkdir(exist_ok=True)
    m = pd.date_range("2024-01-01", periods=18, freq="MS")

    def write(vals):
        pd.DataFrame({"date": m.strftime("%Y-%m-%d"), "value": vals}).to_csv(d / "UNRATE.csv", index=False)

    write([4.0] * 18)
    day = dt.datetime(2026, 11, 2, 9, 0)
    assert app_mod._macro_tick(day) is None  # 처음엔 상태만 기억
    assert app_mod._macro_tick(day) is None  # 그대로면 조용
    write([4.0] * 15 + [4.6, 4.8, 5.0])
    assert app_mod._macro_tick(dt.datetime(2026, 11, 2, 2, 0)) is None  # 새벽엔 기다림
    assert "켜짐" in app_mod._macro_tick(day) and sent[-1][1] == "market"
    assert app_mod._macro_tick(day) is None  # 한 번만
    write([4.0] * 18)
    assert "꺼짐" in app_mod._macro_tick(day)


def test_warm_once_never_raises(client):
    from sbt.api import app as app_mod

    app_mod._warm_once()  # 데이터가 없거나 일부가 실패해도 조용히 넘어가야 한다


def test_server_alert(client, monkeypatch):
    from sbt import pulse, push
    from sbt.api import app as app_mod

    sent = []
    monkeypatch.setattr(push, "send", lambda store, title, body, tab="", tag="": sent.append(title))
    monkeypatch.setattr(pulse, "server_updates", lambda: {"updates": 20, "security": 3, "reboot": True})
    assert app_mod._server_tick(dt.datetime(2026, 11, 2, 10, 30)) is None  # 월요일엔 안 보냄
    t = app_mod._server_tick(dt.datetime(2026, 11, 7, 10, 30))  # 토요일 오전
    assert t and "20개" in t and "재시작" in t
    assert app_mod._server_tick(dt.datetime(2026, 11, 7, 11, 0)) is None  # 그 주엔 한 번만
    monkeypatch.setattr(pulse, "server_updates", lambda: {"updates": 2, "security": 0, "reboot": False})
    assert app_mod._server_tick(dt.datetime(2026, 11, 14, 10, 30)) is None  # 몇 개뿐이면 조용


def test_kiwoom_probe_endpoint(client, monkeypatch):
    """[4차-6] 읽기 전용 키움 응답 점검 API (가짜 키움 응답)."""
    from sbt.broker import kiwoom

    def fake(mode, path, api_id, body, cont="N", nxt=""):
        assert path == "/api/dostk/acnt"
        key = "oso" if api_id == "ka10075" else "cntr"
        return {"return_code": 0, key: []}, {}

    monkeypatch.setattr(kiwoom, "_call", fake)
    r = client.get("/api/auto/kiwoom-probe")
    assert r.status_code == 200, r.text
    p = r.json()["probe"]
    assert p["ka10075"]["rows"] == 0 and p["ka10076"]["has_list"] and p["ka10076"]["parsed"] == 0


def test_real_account_read_only_cached(client, monkeypatch):
    """홈 실전 카드: 읽기 전용 · 키/계좌번호 없음 · 3분 캐시 · 키 없으면 saved=False · 실패도 캐시."""
    from sbt.api import app as app_mod
    from sbt.broker import kiwoom

    app_mod._live_cache.pop("real-acct", None)
    monkeypatch.setattr(kiwoom, "view", lambda: {"mock": {"saved": True}, "real": {"saved": False}})
    assert client.get("/api/real/account").json() == {"saved": False}

    calls = []
    monkeypatch.setattr(kiwoom, "view", lambda: {"mock": {"saved": True}, "real": {"saved": True, "key_tail": "abcd"}})
    monkeypatch.setattr(kiwoom, "cash", lambda mode: calls.append(("cash", mode)) or {"deposit": 0, "orderable": 0, "acct_no": "1234-5678"})
    monkeypatch.setattr(kiwoom, "balance", lambda mode: calls.append(("bal", mode)) or {
        "assets": 0, "total_eval": 0, "pnl": 0, "ret": 0, "holdings": [], "acct_no": "1234-5678"})
    monkeypatch.setattr(kiwoom, "place_order", lambda *a, **k: pytest.fail("주문을 부르면 안 됨"), raising=False)
    r = client.get("/api/real/account").json()
    assert r["saved"] and r["cash"] == {"deposit": 0, "orderable": 0} and r["balance"]["assets"] == 0
    assert "1234" not in str(r) and "abcd" not in str(r)  # 계좌번호·키 끝자리 안 나감
    assert client.get("/api/real/account").json() == r  # 두 번째는 캐시
    assert calls == [("cash", "real"), ("bal", "real")]

    app_mod._live_cache.pop("real-acct", None)

    def boom(mode):
        calls.append(("boom", mode))
        raise kiwoom.KiwoomError("실전 조회 실패")

    monkeypatch.setattr(kiwoom, "cash", boom)
    e1 = client.get("/api/real/account").json()
    e2 = client.get("/api/real/account").json()
    assert e1 == e2 == {"saved": True, "error": "실전 조회 실패"} and calls.count(("boom", "real")) == 1
    assert kiwoom.ORDER_MODES == {"mock"}  # 실전 주문은 계속 막힘
    app_mod._live_cache.pop("real-acct", None)


def test_live_global_parses_and_falls_back(client, monkeypatch):
    """미국 지수·환율: 야후 차트 응답 해석 · 엔은 100엔당 · 실패하면 마지막 값(stale) · 90초 캐시. 네트워크는 막는다."""
    from sbt import live_global as lg
    from sbt.api import app as app_mod

    class Resp:
        def __init__(self, sym):
            self.sym = sym

        def raise_for_status(self):
            if self.sym in fail:
                raise RuntimeError("down")

        def json(self):
            px = {"^GSPC": 6000.0, "^IXIC": 20000.0, "^DJI": 45000.0, "KRW=X": 1400.0, "JPYKRW=X": 9.3, "EURKRW=X": 1500.0}[self.sym]
            return {"chart": {"result": [{"meta": {"regularMarketPrice": px, "chartPreviousClose": px / 1.01, "regularMarketTime": 1767225600}}]}}

    class Sess:
        def get(self, url, **kw):
            calls.append(url)
            return Resp(url.rsplit("/", 1)[1])

    calls, fail = [], set()
    monkeypatch.setattr(lg.requests, "Session", Sess)
    lg._last.clear()
    app_mod._live_cache.pop("global", None)
    r = client.get("/api/live/global").json()
    it = r["items"]
    assert it["SP500"]["price"] == 6000.0 and it["SP500"]["change_pct"] == 1.0 and not it["SP500"]["stale"]
    assert it["JPYKRW"]["price"] == 930.0 and it["USDKRW"]["name"] == "달러" and it["SP500"]["at"].startswith("2026-01-01T09:00")
    assert "야후" in r["source"] and len(calls) == 6
    assert client.get("/api/live/global").json() == r and len(calls) == 6  # 캐시
    # 실패: 마지막 값을 stale 로
    app_mod._live_cache.pop("global", None)
    fail.update({"^GSPC"})
    r2 = client.get("/api/live/global").json()["items"]
    assert r2["SP500"]["stale"] and r2["SP500"]["price"] == 6000.0 and not r2["NASDAQ"]["stale"]
    lg._last.clear()
    app_mod._live_cache.pop("global", None)


def test_live_global_concurrent_slow_is_coalesced(client, monkeypatch):
    """느린 야후 + 동시 요청 3개: 실제 호출은 6번(한 번에 6종목) 이하, 전체 시간 상한, 늦은 종목은 stale."""
    import threading
    import time as _t

    from sbt import live_global as lg
    from sbt.api import app as app_mod

    calls = []

    class Resp:
        def __init__(self, sym):
            self.sym = sym

        def raise_for_status(self):
            pass

        def json(self):
            return {"chart": {"result": [{"meta": {"regularMarketPrice": 100.0, "chartPreviousClose": 99.0, "regularMarketTime": 1767225600}}]}}

    class Sess:
        def get(self, url, **kw):
            calls.append(url)
            _t.sleep(3.0 if url.endswith("^DJI") else 0.3)  # 다우만 아주 느림
            return Resp(url.rsplit("/", 1)[1])

    monkeypatch.setattr(lg.requests, "Session", Sess)
    monkeypatch.setattr(lg, "DEADLINE", 1.0)
    lg._last.clear()
    app_mod._live_cache.pop("global", None)
    res, t0 = [], _t.time()
    th = [threading.Thread(target=lambda: res.append(client.get("/api/live/global").json())) for _ in range(3)]
    for x in th:
        x.start()
    for x in th:
        x.join()
    took = _t.time() - t0
    assert len(calls) <= 6 and took < 2.5, (len(calls), took)
    assert len(res) == 3 and all(r == res[0] for r in res)
    it = res[0]["items"]
    assert it["DOW"]["stale"] and it["DOW"]["price"] is None and not it["SP500"]["stale"]
    lg._last.clear()
    app_mod._live_cache.pop("global", None)


def test_live_global_day_bar_fields():
    from sbt import live_global as lg

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"chart": {"result": [{"meta": {"regularMarketPrice": 6010.0, "chartPreviousClose": 6000.0,
                                                    "regularMarketTime": 1764795600, "gmtoffset": -18000,
                                                    "regularMarketDayHigh": 6030.0, "regularMarketDayLow": 5990.0},
                                           "indicators": {"quote": [{"open": [None, 6002.0, 6005.0], "high": [6020.0, None, 6025.0],
                                                                     "low": [5995.0, 5992.0, None]}]}}]}}

    class S:
        def get(self, *a, **k):
            return R()

    v = lg._one(S(), "^GSPC", 1.0)
    assert v["open"] == 6002.0 and v["high"] == 6030.0 and v["low"] == 5990.0
    assert v["day"] == "2025-12-03"  # 1764795600 = 2025-12-03 21:00 UTC → 뉴욕 16:00
