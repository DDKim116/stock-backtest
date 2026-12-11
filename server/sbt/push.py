"""휴대폰 웹 푸시 (Web Push: RFC 8291 암호화 + RFC 8292 VAPID).

외부 푸시 라이브러리 없이 cryptography 만으로 보낸다. 서버 키(VAPID)는 data/push_vapid.pem 에 처음 한 번 만든다.
구독(기기)과 설정은 Store 의 settings 에 저장한다 (혼자 쓰는 앱이라 기기 몇 대뿐).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import struct
import time
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

SUBJECT = "mailto:sbt@stock-backtest.invalid"  # 푸시 서비스가 문제 있을 때 연락할 곳 (형식만 맞으면 됨)


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _raw_pub(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ---------------------------------------------------------------- 서버 키 (VAPID)
def _key_path():
    return config.DATA_DIR / "push_vapid.pem"


def vapid_key() -> ec.EllipticCurvePrivateKey:
    p = _key_path()
    if p.exists():
        return serialization.load_pem_private_key(p.read_bytes(), password=None)
    key = ec.generate_private_key(ec.SECP256R1())
    p.parent.mkdir(parents=True, exist_ok=True)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)
    return key


def public_key() -> str:
    """브라우저 구독에 쓰는 서버 공개키 (applicationServerKey)."""
    return b64u(_raw_pub(vapid_key().public_key()))


def _vapid_header(endpoint: str, key: ec.EllipticCurvePrivateKey) -> str:
    u = urlsplit(endpoint)
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    claims = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                              "sub": SUBJECT}).encode())
    signing = f"{head}.{claims}".encode()
    r, s = decode_dss_signature(key.sign(signing, ec.ECDSA(hashes.SHA256())))
    jwt = f"{head}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={jwt}, k={b64u(_raw_pub(key.public_key()))}"


# ---------------------------------------------------------------- 암호화 (aes128gcm)
def _hkdf(salt: bytes, ikm: bytes, info: bytes, n: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:n]


def encrypt(payload: bytes, p256dh: str, auth: str) -> bytes:
    ua_pub = unb64u(p256dh)
    secret = unb64u(auth)
    as_key = ec.generate_private_key(ec.SECP256R1())
    as_pub = _raw_pub(as_key.public_key())
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hkdf(secret, shared, b"WebPush: info\x00" + ua_pub + as_pub, 32)
    salt = os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack(">I", 4096) + bytes([len(as_pub)]) + as_pub + body


# ---------------------------------------------------------------- 보내기
class Gone(Exception):
    """구독이 끝남 (앱 삭제·알림 끔 등). 목록에서 지운다."""


def send_one(sub: dict, payload: dict, ttl: int = 12 * 3600) -> None:
    data = encrypt(json.dumps(payload, ensure_ascii=False).encode(), sub["keys"]["p256dh"], sub["keys"]["auth"])
    r = requests.post(sub["endpoint"], data=data, timeout=15, headers={
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": "normal",
        "Authorization": _vapid_header(sub["endpoint"], vapid_key()),
    })
    if r.status_code in (404, 410):
        raise Gone()
    if r.status_code >= 400:
        raise RuntimeError(f"푸시 서비스 오류 {r.status_code}: {r.text[:200]}")


def send(store, title: str, body: str, tab: str = "", tag: str = "", kind: str = "", link: str = "",
         color: str = "") -> dict:
    """알림함에 남기고, 등록된 모든 기기로 보낸다. 끝난 구독은 지운다.
    kind: signal · watch · auto_mock · auto_real · warn · info (비우면 제목으로 정함)
    link: 앱 안 이동 대상 ('#auto/plans' 처럼, 비우면 tag·tab 으로 정함) · color: 종류 색 이름(lime·lav…) 또는 전략 #RRGGBB"""
    title = fmt_title(title)
    kind = kind or classify(title, tab)
    color = kind_color(kind, color)
    link = link or LINK_BY_TAG.get(tag.split("-")[0] if tag else "", "") or (f"#{tab}" if tab else "")
    errors: list[str] = []
    try:  # 알림함 저장이 실패해도 기기로는 보낸다
        nid = record(store, title, body, kind, color, link, tag)
    except Exception as e:  # noqa: BLE001
        nid = None
        errors.append(f"알림함 저장 실패: {e}")
    try:
        subs = store.get_setting("push_subs", [])
    except Exception as e:  # noqa: BLE001
        return {"sent": 0, "errors": errors + [f"구독 목록을 못 읽음: {e}"], "id": nid}
    ok, keep = 0, []
    # tag: 같은 알림의 갱신만 같은 tag (서로 다른 알림이 덮어쓰지 않게, 비었으면 알림마다 다른 값)
    payload = {"title": title, "body": body, "tab": tab, "tag": tag or (f"n{nid}" if nid else f"t{time.time_ns()}"),
               "link": link, "id": nid, "kind": kind, "icon": icon_path(color)}
    for s in subs:
        try:
            send_one(s, payload)
            ok += 1
            keep.append(s)
        except Gone:
            continue
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
            keep.append(s)
    if len(keep) != len(subs):
        try:
            store.set_setting("push_subs", keep)
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
    return {"sent": ok, "errors": errors, "id": nid}


def call(fn, title: str, body: str, **meta) -> None:
    """notify 함수 부르기: 종류·이동 대상(meta)을 받을 수 있는 함수면 같이 넘기고, (제목, 본문)만 받는 함수(시험 등)면 그 둘만."""
    import inspect

    try:
        ps = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        ps = {}
    if any(p.kind == p.VAR_KEYWORD for p in ps.values()):
        fn(title, body, **meta)
    else:
        fn(title, body, **{k: v for k, v in meta.items() if k in ps})


# ---------------------------------------------------------------- 종류 · 색 · 아이콘
# 색 이름 → 웹 globals.css 토큰 (lime = --mid · lav = --on-lav · honey = --accent-fill · red = --critical · gray = --faint)
NAMED = ("lime", "lav", "honey", "red", "gray")
KIND_COLOR = {"auto_mock": "lav", "auto_real": "honey", "warn": "red", "info": "gray"}
# 알림 아이콘을 따로 만든 전략 색 (autotrade.COLORS) — 그 밖의 색은 회색 아이콘
ICON_HEX = ("A99CF5", "B5E655", "3CC4B4", "F08A5D", "7EC8F2", "E3B341", "FF7AB8")
WARN_WORDS = ("확인 필요", "손절선 아래", "불일치", "손실 한도", "비상 정지", "멈춰", "멈춤", "막힘", "실패")
LINK_BY_TAG = {"server": "#more/server", "macro": "#market", "test": "#more/push", "key": "#more/keys",
               "expiry": "#more/keys"}


def is_warn(title: str) -> bool:
    t = title.strip().lstrip("[").strip()
    return t.startswith("⚠") or any(w in title for w in WARN_WORDS)


def classify(title: str, tab: str = "") -> str:
    if is_warn(title):
        return "warn"
    return {"run": "signal"}.get(tab, "info")


def kind_color(kind: str, color: str = "") -> str:
    if kind in KIND_COLOR:
        return KIND_COLOR[kind]
    return color if (color in NAMED or (color.startswith("#") and len(color) == 7)) else "gray"


def icon_path(color: str) -> str:
    """휴대폰 알림 아이콘 (web/public/notif/*.png, scripts/make_notif_icons.py 로 만든다)."""
    if color in NAMED:
        return f"/notif/{color}.png"
    h = color.lstrip("#").upper()
    if h == "B5E655":
        return "/notif/lime.png"
    return f"/notif/{h}.png" if h in ICON_HEX else "/notif/gray.png"


def fmt_title(title: str) -> str:
    """제목 형식 맞추기: '[ 짧은 분류 ]'. 앞의 ⚠·🔑 표시는 뗀다 (경고는 색으로 구분)."""
    t = title.strip()
    if t.startswith("["):
        return t
    for p in ("⚠", "🔑", "⏰"):
        t = t.removeprefix(p).strip()
    return f"[ {t} ]"


MID_RE = re.compile(r"\(?(시가\+종가|종가\+시가)\)?/2")


def is_midpoint(spec) -> bool:
    try:
        e = spec.entry
        return e.type == "limit" and bool(MID_RE.fullmatch((e.price or "").replace(" ", "")))
    except AttributeError:
        return False


def strategy_color(store, sid: int | None = None, name: str = "", spec=None) -> str:
    """전략 색: 중간값 = 라임 · v2b = 보라 · 그 밖은 자동 매매에 정해 둔 그 전략 색 · 없으면 회색."""
    if (spec is not None and is_midpoint(spec)) or "중간값" in name:
        return "lime"
    if "v2b" in name.lower():
        return "lav"
    for x in (store.get_setting("autotrade", {}) or {}).get("strategies") or []:
        if sid is not None and x.get("id") == sid and x.get("color"):
            return str(x["color"])
    return "gray"


def short_name(name: str, spec=None) -> str:
    """알림 제목용 짧은 전략 이름: v2b · 중간값 · 그 밖은 앞 12자."""
    if "v2b" in name.lower():
        return "v2b"
    if (spec is not None and is_midpoint(spec)) or "중간값" in name:
        return "중간값"
    return name[:12]


# ---------------------------------------------------------------- 알림함 (서버에 남김, 기기 구독이 없어도)
KEEP_N, KEEP_DAYS = 300, 60


def _now() -> dt.datetime:
    from zoneinfo import ZoneInfo

    return dt.datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)


def _table(store) -> None:
    """알림함 표 (없으면 만든다 · IF NOT EXISTS 라 매번 불러도 가볍다)."""
    from .api.store import _lock

    with _lock:
        store.db.execute("""CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL, color TEXT NOT NULL,
            title TEXT NOT NULL, body TEXT NOT NULL, link TEXT NOT NULL DEFAULT '', tag TEXT NOT NULL DEFAULT '',
            read INTEGER NOT NULL DEFAULT 0)""")
        store.db.commit()


def record(store, title: str, body: str, kind: str, color: str, link: str = "", tag: str = "",
           now: dt.datetime | None = None) -> int:
    """알림함에 하나 남기고, 최근 300건 · 60일만 둔다."""
    from .api.store import _lock

    _table(store)
    now = now or _now()
    with _lock:
        cur = store.db.execute("INSERT INTO notifications (ts, kind, color, title, body, link, tag) VALUES (?,?,?,?,?,?,?)",
                               (now.isoformat(timespec="seconds"), kind, color, title, body, link, tag))
        nid = cur.lastrowid
        store.db.execute("DELETE FROM notifications WHERE ts < ?",
                         ((now - dt.timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds"),))
        store.db.execute("DELETE FROM notifications WHERE id <= (SELECT id FROM notifications ORDER BY id DESC LIMIT 1 OFFSET ?)",
                         (KEEP_N,))
        store.db.commit()
    return int(nid)


def inbox(store, limit: int = 100) -> dict:
    from .api.store import _lock

    _table(store)
    with _lock:
        rows = [dict(r) for r in store.db.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?",
                                                  (max(1, min(int(limit), KEEP_N)),)).fetchall()]
    for r in rows:
        r["read"] = bool(r["read"])
    return {"items": rows, "unread": unread(store)}


def unread(store) -> int:
    from .api.store import _lock

    _table(store)
    with _lock:
        return int(store.db.execute("SELECT COUNT(*) FROM notifications WHERE read = 0").fetchone()[0])


def mark_read(store, ids: list[int] | None = None, all_: bool = False) -> int:
    from .api.store import _lock

    _table(store)
    with _lock:
        if all_:
            cur = store.db.execute("UPDATE notifications SET read = 1 WHERE read = 0")
        else:
            ids = [int(i) for i in ids or []][:500]
            if not ids:
                return 0
            cur = store.db.execute(f"UPDATE notifications SET read = 1 WHERE read = 0 AND id IN ({','.join('?' * len(ids))})",
                                   ids)
        store.db.commit()
        return cur.rowcount


def add_sub(store, sub: dict, device: str = "") -> None:
    if not sub.get("endpoint", "").startswith("https://") or not sub.get("keys", {}).get("p256dh"):
        raise ValueError("알림 구독 정보가 올바르지 않습니다")
    subs = [s for s in store.get_setting("push_subs", []) if s["endpoint"] != sub["endpoint"]]
    subs.append({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]},
                 "device": device[:80], "created": time.strftime("%Y-%m-%d %H:%M")})
    store.set_setting("push_subs", subs)


def remove_sub(store, endpoint: str) -> None:
    store.set_setting("push_subs", [s for s in store.get_setting("push_subs", []) if s["endpoint"] != endpoint])


DEFAULT_PREFS = {"paper": True, "signals": [], "signals_empty": False}


def prefs(store) -> dict:
    return {**DEFAULT_PREFS, **store.get_setting("push_prefs", {})}


# ---------------------------------------------------------------- 알림 문구
def signal_text(results: list[tuple[str, list[dict]]], empty: bool) -> str | None:
    """[(전략 이름, 그날 신호 행)] → 알림 본문. 신호가 하나도 없고 empty=False 면 None."""
    lines = []
    for name, rows in results:
        if not rows and not empty:
            continue
        if not rows:
            lines.append(f"{name}: 신호 없음")
            continue
        names = ", ".join(r["name"] for r in rows[:3])
        more = f" 외 {len(rows) - 3}" if len(rows) > 3 else ""
        lines.append(f"{name}: {len(rows)}개 · {names}{more}")
    return "\n".join(lines) if lines else None


def _px(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}"


def signal_body(rows: list[dict], spec) -> str:
    """한 전략의 그날 신호 → 한 줄에 한 종목 '종목명 · 매수 61,200 · 매도 64,300' (최대 4줄, 넘으면 '외 N').
    지정가 전략: 매수 = 지정가, 매도 = 지정가 × (1 + 목표%) · 시가 매수: '매수 시가 · 매도 +목표%' · 목표 없으면 매도 생략."""
    if not rows:
        return "신호 없음"
    tgt = getattr(getattr(spec, "exit", None), "target_pct", None)
    limit_kind = getattr(getattr(spec, "entry", None), "type", "") == "limit"
    lines = []
    for r in rows[:4]:
        if limit_kind and r.get("limit"):
            buy = float(r["limit"])
            s = f"{r['name']} · 매수 {_px(buy)}"
            if tgt is not None:
                s += f" · 매도 {_px(buy * (1 + tgt / 100))}"
        else:
            s = f"{r['name']} · 매수 시가"
            if tgt is not None:
                s += f" · 매도 +{tgt:g}%"
        lines.append(s)
    if len(rows) > 4:
        lines.append(f"외 {len(rows) - 4}")
    return "\n".join(lines)


def news_key(it: dict) -> str:
    return f"{it['book_id']}:{it['trade_id']}:{it['kind']}:{it['date']}"


def news_text(items: list[dict]) -> str:
    lines = [f"{it['name']} · {it['text']}" + (f" ({it['book']})" if it.get("book") else "") for it in items[:6]]
    if len(items) > 6:
        lines.append(f"외 {len(items) - 6}건")
    return "\n".join(lines)
