"""키·기간 만료 알림 한곳 모음.

- 앱이 이미 아는 날짜: 키움 모의·실전 API 키 만료일(설정 → 키움 연결), KRX OpenAPI 이용 기간(알림 시작일 + 14일).
- 사용자가 넣는 날짜: 키움 모의투자 기간, 그 밖에 아무거나(도메인·카드 등). 키 값은 받지 않는다 — 이름과 날짜만.
- 알림: 만료 30·7·1일 전과 당일, 지난 뒤에는 7일 동안 매일 (평일 지킴이가 도는 08~15시에 하루 한 번).
  키움 키는 kiwoom.key_reminders 가 따로 매일 알리므로 여기서는 화면 목록에만 넣는다.
"""
from __future__ import annotations

import datetime as dt
import re
import uuid

KEY = "expiry_items"
DEFAULT_DAYS = (30, 7, 1, 0)
SEED = [{"id": "kiwoom-mock-account", "name": "키움 모의투자 기간", "date": None,
         "note": "키움 홈페이지 → 모의투자 → 상시 모의투자 신청 기간(보통 3개월) · 끝나기 전에 연장"}]


def _items(store) -> list[dict]:
    v = store.get_setting(KEY, None)
    if v is None:
        v = [dict(x) for x in SEED]
        store.set_setting(KEY, v)
    return v


def _derived(today: dt.date) -> list[dict]:
    out = []
    try:
        from .broker import kiwoom
        for mode, k in (kiwoom._load().get("kiwoom") or {}).items():
            if k.get("expires"):
                out.append({"id": f"kiwoom-key-{mode}", "name": f"키움 {kiwoom.MODE_LABEL.get(mode, mode)} API 키",
                            "date": k["expires"], "note": "설정 → 키움 증권 연결에서 새 키와 만료일 저장", "auto": True,
                            "pushed_elsewhere": True})
    except Exception:  # noqa: BLE001 — 키움 설정을 못 읽어도 나머지는 보여 준다
        pass
    try:
        from . import krx_status
        rf = dt.date.fromisoformat(krx_status.load().get("remind_from", krx_status.DEFAULT_REMIND))
        out.append({"id": "krx-openapi", "name": "KRX OpenAPI 이용 기간(12개월)", "date": (rf + dt.timedelta(days=14)).isoformat(),
                    "note": "openapi.krx.co.kr → 마이페이지 → API 이용현황에서 연장 · 연장하면 시장 탭 띠의 '연장 완료'",
                    "auto": True, "approx": True})
    except Exception:  # noqa: BLE001
        pass
    return out


def view(store, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    rows = []
    for x in _derived(today) + [dict(i) for i in _items(store)]:
        left = (dt.date.fromisoformat(x["date"]) - today).days if x.get("date") else None
        x["left"] = left
        x["level"] = ("none" if left is None else "past" if left < 0 else "soon" if left <= 7 else "near" if left <= 30 else "ok")
        rows.append(x)
    rows.sort(key=lambda r: (r["left"] is None, r["left"] if r["left"] is not None else 0))
    return {"items": rows, "alert": [r for r in rows if r["level"] in ("past", "soon", "near")]}


def upsert(store, item: dict) -> dict:
    name = str(item.get("name") or "").strip()[:40]
    if not name:
        raise ValueError("이름을 넣어 주세요")
    date = item.get("date") or None
    if date is not None:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
            raise ValueError("날짜는 YYYY-MM-DD")
        dt.date.fromisoformat(date)
    note = str(item.get("note") or "").strip()[:120]
    items = _items(store)
    iid = item.get("id")
    if iid and str(iid).startswith(("kiwoom-key-", "krx-openapi")):
        raise ValueError("이 항목은 해당 설정 화면에서 바꿔요")
    for x in items:
        if x["id"] == iid:
            x.update(name=name, date=date, note=note)
            store.set_setting(KEY, items)
            return x
    x = {"id": uuid.uuid4().hex[:10], "name": name, "date": date, "note": note}
    items.append(x)
    store.set_setting(KEY, items)
    return x


def remove(store, iid: str) -> None:
    store.set_setting(KEY, [x for x in _items(store) if x["id"] != iid])


def reminders(store, today: dt.date, sent: dict | None = None) -> list[tuple[str, str, str, dict]]:
    """오늘 보낼 알림 [(id, 제목, 내용, 기록)]. 30·7·1일 전·당일 단계마다 한 번 — 그날 지킴이가 안 돌면(주말) 다음 실행 때.
    지난 뒤에는 7일 동안 하루 한 번."""
    sent = sent or {}
    out = []
    for r in view(store, today)["items"]:
        left = r["left"]
        if left is None or r.get("pushed_elsewhere") or left > DEFAULT_DAYS[0]:
            continue
        prev = sent.get(r["id"]) or {}
        if prev.get("date") != r["date"]:
            prev = {}  # 날짜를 바꾸면(연장) 처음부터
        if left >= 0:
            stage = min(t for t in DEFAULT_DAYS if left <= t)
            if prev.get("stage") is not None and prev["stage"] <= stage:
                continue
            rec = {"date": r["date"], "stage": stage, "day": today.isoformat()}
        else:
            if left < -7 or prev.get("day") == today.isoformat():
                continue
            rec = {"date": r["date"], "stage": -1, "day": today.isoformat()}
        when = f"{left}일 남음" if left > 0 else ("오늘 만료" if left == 0 else f"{-left}일 전에 만료됨")
        approx = " (대략)" if r.get("approx") else ""
        out.append((r["id"], f"⏰ {r['name']} {when}", f"만료 {r['date']}{approx} · {r.get('note') or ''}".strip(" ·"), rec))
    return out


def remind(store, now: dt.datetime, send) -> int:
    sent = store.get_setting("expiry_sent", {})
    n = 0
    for iid, title, body, rec in reminders(store, now.date(), sent):
        send(title, body)
        sent[iid] = rec
        n += 1
    if n:
        store.set_setting("expiry_sent", sent)
    return n
