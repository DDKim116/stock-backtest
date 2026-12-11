"""알림 개편: 알림함 저장·읽음·보존 한도 · 신호 문구 · 종류·색·아이콘 결정."""
import datetime as dt
from types import SimpleNamespace

from sbt import push
from sbt.api.store import Store
from sbt.engine.spec import parse_text

MID = """[신호]
등락률 >= 10
[매수]
지정가 = (시가 + 종가) / 2
유효기간 = 5
[청산]
목표 = 5
보유기간 = 10
[대상]
시장 = 코스피, 코스닥
"""
OPEN = """[신호]
수익률(5) <= -15
[매수]
다음날시가
[청산]
목표 = 10
손절 = 7
보유기간 = 5
[대상]
시장 = 코스피, 코스닥
"""


def _store(tmp_path):
    return Store(tmp_path / "app.sqlite3")


def test_inbox_saved_without_devices_and_read(tmp_path, monkeypatch):
    s = _store(tmp_path)
    sent = []
    monkeypatch.setattr(push, "send_one", lambda sub, payload, ttl=0: sent.append(payload))
    r = push.send(s, "⚠ 확인 필요 · 가나전자", "키움 앱에서 확인하기", tab="auto")
    assert r["sent"] == 0 and not sent  # 기기가 없어도
    box = push.inbox(s)
    assert box["unread"] == 1
    it = box["items"][0]
    assert it["title"] == "[ 확인 필요 · 가나전자 ]" and it["kind"] == "warn" and it["color"] == "red"
    assert it["link"] == "#auto" and it["read"] is False and it["ts"]
    # 기기가 있으면 같은 내용 + 아이콘·이동 대상·알림마다 다른 tag
    s.set_setting("push_subs", [{"endpoint": "https://p/x", "keys": {"p256dh": "a", "auth": "b"}}])
    push.send(s, "매수 체결 · 가", "1주", tab="auto", kind="auto_mock", link="#auto")
    push.send(s, "매수 체결 · 나", "1주", tab="auto", kind="auto_mock", link="#auto")
    assert [p["icon"] for p in sent] == ["/notif/lav.png"] * 2
    assert sent[0]["tag"] != sent[1]["tag"] and sent[0]["id"] != sent[1]["id"]
    assert push.unread(s) == 3
    assert push.mark_read(s, [sent[0]["id"]]) == 1 and push.unread(s) == 2
    assert push.mark_read(s, all_=True) == 2 and push.unread(s) == 0


def test_inbox_retention(tmp_path, monkeypatch):
    s = _store(tmp_path)
    monkeypatch.setattr(push, "KEEP_N", 5)
    now = dt.datetime(2026, 12, 10, 9, 0)
    push.record(s, "아주 옛날", "", "info", "gray", now=now - dt.timedelta(days=62))
    push.record(s, "어제", "", "info", "gray", now=now - dt.timedelta(days=1))
    assert [x["title"] for x in push.inbox(s)["items"]] == ["어제"]  # 60일 지난 것은 지운다
    for k in range(8):
        push.record(s, f"#{k}", "", "info", "gray", now=now)
    items = push.inbox(s)["items"]
    assert len(items) == 5 and items[0]["title"] == "#7" and items[-1]["title"] == "#3"  # 최근 5건만


def test_signal_body():
    mid, op = parse_text(MID), parse_text(OPEN)
    rows = [{"name": "에코프로", "limit": 61_200}, {"name": "한화오션", "limit": 88_500}]
    assert push.signal_body(rows, mid) == "에코프로 · 매수 61,200 · 매도 64,260\n한화오션 · 매수 88,500 · 매도 92,925"
    assert push.signal_body([{"name": "가"}], op) == "가 · 매수 시가 · 매도 +10%"
    no_tgt = SimpleNamespace(entry=SimpleNamespace(type="next_open"), exit=SimpleNamespace(target_pct=None))
    assert push.signal_body([{"name": "가"}], no_tgt) == "가 · 매수 시가"
    many = [{"name": n, "limit": 1000} for n in "가나다라마바"]
    body = push.signal_body(many, mid).split("\n")
    assert len(body) == 5 and body[-1] == "외 2"
    assert push.signal_body([], mid) == "신호 없음"
    assert push.signal_body([{"name": "AAPL", "limit": 12.5}], mid) == "AAPL · 매수 12.50 · 매도 13.12"


def test_kind_color_icon(tmp_path):
    s = _store(tmp_path)
    mid, op = parse_text(MID), parse_text(OPEN)
    assert push.strategy_color(s, 1, "아무 이름", mid) == "lime"
    assert push.strategy_color(s, 2, "급락 반등 v2b", op) == "lav"
    assert push.strategy_color(s, 3, "거래량 폭발", op) == "gray"
    s.set_setting("autotrade", {"strategies": [{"id": 3, "color": "#3CC4B4"}]})
    assert push.strategy_color(s, 3, "거래량 폭발", op) == "#3CC4B4"
    assert push.short_name("급락 반등 v2b · 시험", op) == "v2b" and push.short_name("내 전략", mid) == "중간값"
    assert push.classify("⚠ 하루 손실 한도 도달", "auto") == "warn"
    assert push.classify("[ 손절선 아래 · 확인 필요 가 ]", "auto") == "warn"
    assert push.classify("자동 매매가 멈춰 있어요") == "warn"
    assert push.classify("[ 모투 소식 2건 ]", "paper") == "info"
    assert push.kind_color("auto_mock") == "lav" and push.kind_color("auto_real") == "honey"
    assert push.kind_color("signal", "lime") == "lime" and push.kind_color("signal", "") == "gray"
    assert push.kind_color("watch", "#3CC4B4") == "#3CC4B4" and push.kind_color("info") == "gray"
    assert push.icon_path("#3cc4b4") == "/notif/3CC4B4.png" and push.icon_path("#123456") == "/notif/gray.png"
    assert push.icon_path("#B5E655") == "/notif/lime.png" and push.icon_path("red") == "/notif/red.png"
    assert push.fmt_title("🔑 키움 API 키 갱신하세요") == "[ 키움 API 키 갱신하세요 ]"
    assert push.fmt_title("[ 오늘 신호 - v2b ]") == "[ 오늘 신호 - v2b ]"


def test_tag_and_link_defaults(tmp_path, monkeypatch):
    s = _store(tmp_path)
    s.set_setting("push_subs", [{"endpoint": "https://p/x", "keys": {"p256dh": "a", "auth": "b"}}])
    sent = []
    monkeypatch.setattr(push, "send_one", lambda sub, payload, ttl=0: sent.append(payload))
    push.send(s, "서버 점검 · 재시작 필요", "sudo reboot", tab="more", tag="server-update")
    push.send(s, "미국 실업률 경고 켜짐", "…", tab="market", tag="macro-unemp")
    push.send(s, "시험 알림", "…", tab="more", tag="test")
    assert [p["link"] for p in sent] == ["#more/server", "#market", "#more/push"]
    assert [p["tag"] for p in sent] == ["server-update", "macro-unemp", "test"]  # 같은 알림의 갱신만 같은 tag


def test_call_passes_meta_only_when_accepted():
    got = []
    push.call(lambda t, b: got.append((t, b)), "제목", "본문", kind="warn", link="#auto")
    push.call(lambda t, b, **kw: got.append((t, b, kw)), "제목", "본문", kind="warn", link="#auto")
    push.call(lambda t, b, link="": got.append((t, b, link)), "제목", "본문", kind="warn", link="#x")
    assert got == [("제목", "본문"), ("제목", "본문", {"kind": "warn", "link": "#auto"}), ("제목", "본문", "#x")]


def test_autotrade_notify_kind(tmp_path):
    from sbt import autotrade
    from sbt.broker import kiwoom

    s = _store(tmp_path)
    got = []
    kw = SimpleNamespace(round_tick=kiwoom.round_tick, view=lambda: {"mock": {"saved": True}})
    a = autotrade.Auto(s, kw, lambda ds: None, lambda t, b, **m: got.append((t, b, m)), parse_text)
    a.notify("매수 체결 · 가", "1주")
    a.notify("⚠ 확인 필요 · 가", "키움 앱에서 확인하기")
    a.notify("승인 대기 1종목", "08:45", link="#auto/plans")
    assert got[0] == ("[ 매수 체결 · 가 ]", "1주", {"kind": "auto_mock", "link": "#auto"})
    assert got[1][0] == "[ 확인 필요 · 가 ]" and got[1][2]["kind"] == "warn"
    assert got[2][2] == {"kind": "auto_mock", "link": "#auto/plans"}
    raw = s.get_setting("autotrade", {})
    s.set_setting("autotrade", {**raw, "account": "real"})
    a.notify("매수 체결 · 나", "1주")
    assert got[-1][2]["kind"] == "auto_real"  # 실투 계좌는 꿀색


def test_record_failure_does_not_block_push(tmp_path, monkeypatch):
    s = _store(tmp_path)
    s.set_setting("push_subs", [{"endpoint": "https://p/x", "keys": {"p256dh": "a", "auth": "b"}}])
    sent = []
    monkeypatch.setattr(push, "send_one", lambda sub, payload, ttl=0: sent.append(payload))

    def boom(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(push, "record", boom)
    r = push.send(s, "매수 체결 · 가", "1주", tab="auto", kind="auto_mock")
    assert r["sent"] == 1 and len(sent) == 1 and sent[0]["id"] is None and sent[0]["tag"]
    assert any("알림함 저장 실패" in e for e in r["errors"])
    # 반대로 기기 전송이 실패해도 알림함에는 남는다
    monkeypatch.undo()
    monkeypatch.setattr(push, "send_one", lambda sub, payload, ttl=0: (_ for _ in ()).throw(RuntimeError("푸시 서비스 오류")))
    r = push.send(s, "매수 체결 · 나", "1주", tab="auto", kind="auto_mock")
    assert r["sent"] == 0 and r["errors"] and push.inbox(s)["items"][0]["title"] == "[ 매수 체결 · 나 ]"


def test_notify_failure_keeps_trading(tmp_path):
    """알림이 예외를 던져도 (알림함 저장 오류 등) 그 틱의 매수 주문은 그대로 나간다."""
    from sbt import autotrade
    from test_autotrade import TEXT as V2B, FakeKw, FakeRunner, T

    s = _store(tmp_path)
    sid = s.save("급락 반등 v2b · 시험", V2B)["id"]
    kw, runner, logs = FakeKw(), FakeRunner(), []

    def broken(title, body, **meta):
        raise RuntimeError("database is locked")

    a = autotrade.Auto(s, kw, lambda ds: runner, broken, parse_text, log_print=logs.append)
    a.set_settings(enabled=True, strategy_id=sid, mode="auto")
    runner.rows["2026-10-23"] = [{"code": "000009", "name": "마", "signal_date": "2026-10-23", "close": 10_000, "value": 1e9}]
    a.tick(T(23, 20, 15))  # 후보 알림이 실패해도 후보는 만들어진다
    assert a.plans("2026-10-26")[0]["status"] == "approved"
    a.tick(T(26, 8, 50))  # 매수 주문 알림이 실패해도 주문은 나가고 기록된다
    assert kw.find(side="buy", code="000009") and a.plans("2026-10-26")[0]["status"] == "ordered"
    assert any("알림 실패" in x for x in logs)
