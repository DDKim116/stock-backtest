import datetime as dt

import pytest

from sbt import config, expiry, watchdog
from sbt.api.store import Store
from sbt.broker import kiwoom


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return Store(tmp_path / "app.sqlite3")


def test_seed_and_derived(store):
    kiwoom.set_keys("real", "A" * 20, "B" * 20)
    kiwoom.set_meta("real", "2027-10-24", "2027-10-01")
    v = expiry.view(store, dt.date(2026, 12, 4))
    ids = {r["id"] for r in v["items"]}
    assert {"kiwoom-mock-account", "kiwoom-key-real", "krx-openapi"} <= ids
    assert all("appkey" not in r and "secret" not in str(r).lower() for r in v["items"])
    mock = next(r for r in v["items"] if r["id"] == "kiwoom-mock-account")
    assert mock["date"] is None and mock["level"] == "none"


def test_upsert_validate_remove(store):
    with pytest.raises(ValueError):
        expiry.upsert(store, {"name": "", "date": "2027-01-01"})
    with pytest.raises(ValueError):
        expiry.upsert(store, {"name": "x", "date": "2027/01/01"})
    with pytest.raises(ValueError):
        expiry.upsert(store, {"id": "krx-openapi", "name": "x", "date": "2027-01-01"})
    expiry.upsert(store, {"id": "kiwoom-mock-account", "name": "키움 모의투자 기간", "date": "2027-01-10"})
    x = expiry.upsert(store, {"name": "도메인", "date": "2027-03-01", "note": "가비아"})
    v = expiry.view(store, dt.date(2027, 1, 5))
    m = next(r for r in v["items"] if r["id"] == "kiwoom-mock-account")
    assert m["left"] == 5 and m["level"] == "soon" and m in v["alert"]
    expiry.remove(store, x["id"])
    assert x["id"] not in {r["id"] for r in expiry.view(store)["items"]}


def test_push_schedule_once_a_day(store):
    expiry.upsert(store, {"id": "kiwoom-mock-account", "name": "키움 모의투자 기간", "date": "2027-01-11"})
    sent = []
    send = lambda t, b: sent.append((t, b))  # noqa: E731
    days = {}
    d = dt.date(2026, 12, 1)
    while d <= dt.date(2027, 1, 25):
        if d.weekday() < 5:
            before = len(sent)
            for hh in (8, 9, 15):  # 하루 여러 번 돌아도 한 번만
                watchdog.check(store, dt.datetime(d.year, d.month, d.day, hh, 0), send)
            if len(sent) > before:
                days[d.isoformat()] = [t for t, _ in sent[before:]]
        d += dt.timedelta(days=1)
    mock = {k: v for k, v in days.items() if any("모의투자 기간" in t for t in v)}
    # 30일 전(12/12 토) → 다음 평일 12/14 · 7일 전 1/4 · 1일 전(1/10 일)은 당일 1/11 과 겹쳐 당일 하나만 · 지난 뒤 7일 동안 매일
    assert "2026-12-14" in mock and "2026-12-15" not in mock
    assert {"2027-01-04", "2027-01-11"} <= set(mock)
    assert "2027-01-05" not in mock and "2027-01-08" not in mock
    after = [k for k in mock if k > "2027-01-11"]
    assert after == ["2027-01-12", "2027-01-13", "2027-01-14", "2027-01-15", "2027-01-18"]
    assert all(sum("모의투자 기간" in t for t in v) == 1 for v in mock.values())
    # 날짜를 연장하면 알림 단계가 처음부터
    expiry.upsert(store, {"id": "kiwoom-mock-account", "name": "키움 모의투자 기간", "date": "2027-02-01"})
    sent.clear()
    watchdog.check(store, dt.datetime(2027, 1, 26, 9, 0), send)
    assert any("모의투자 기간" in t and "6일 남음" in t for t, _ in sent)
