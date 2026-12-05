"""키움 REST API: 키 보관, 접근토큰, 시세 조회.

- 키는 data/broker.json (권한 600) 에만 저장하고, 화면에는 끝 4자리만 보여 준다.
- 모의투자(mockapi)와 실전(api) 키는 서로 다르다.
- 주문은 모의투자(mock)에서만 된다 (ORDER_MODES). 실전 주문은 일부러 막아 두었다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

import requests
from urllib3.exceptions import ConnectTimeoutError, MaxRetryError

from .. import config

BASES = {"mock": "https://mockapi.kiwoom.com", "real": "https://api.kiwoom.com"}
MODE_LABEL = {"mock": "모의투자", "real": "실전"}
_HEADERS = {"Content-Type": "application/json;charset=UTF-8"}
_lock = threading.Lock()
_tokens: dict[str, tuple[str, float]] = {}  # mode → (token, 만료 시각)


class KiwoomError(Exception):
    pass


class KiwoomUncertain(KiwoomError):
    """주문이 키움에 들어갔는지 알 수 없는 오류 (응답 시간 초과·키움 서버 오류·응답 중 끊김).
    다시 보내면 같은 주문이 두 번 나갈 수 있으니 자동으로 다시 보내지 않는다. 주문(/api/dostk/ordr)에서만 올린다."""


# ---------------------------------------------------------------- 키 보관
def _path():
    return config.DATA_DIR / "broker.json"


def _load() -> dict:
    p = _path()
    return json.loads(p.read_text()) if p.exists() else {}


def _save(d: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f)
    os.chmod(p, 0o600)


def _check_mode(mode: str) -> None:
    if mode not in BASES:
        raise KiwoomError("mode 는 mock(모의투자) 또는 real(실전) 입니다")


def set_keys(mode: str, appkey: str, secretkey: str) -> None:
    _check_mode(mode)
    appkey, secretkey = appkey.strip(), secretkey.strip()
    if len(appkey) < 10 or len(secretkey) < 10 or any(c.isspace() for c in appkey + secretkey):
        raise KiwoomError("App Key·Secret Key 를 다시 확인해 주세요 (공백 없이 전체를 붙여넣기)")
    with _lock:
        d = _load()
        prev = d.setdefault("kiwoom", {}).get(mode) or {}
        meta = {k: prev[k] for k in ("expires", "remind_from") if prev.get(k)}  # 만료일·알림일은 새 날짜를 넣을 때까지 유지
        d["kiwoom"][mode] = {"appkey": appkey, "secretkey": secretkey, "saved_at": time.strftime("%Y-%m-%d %H:%M"), **meta}
        _save(d)
        _tokens.pop(mode, None)


def set_meta(mode: str, expires: str | None, remind_from: str | None) -> None:
    """키 만료일·갱신 알림 시작일(YYYY-MM-DD). 빈 값이면 지운다."""
    import datetime as _dt

    _check_mode(mode)
    vals = {}
    for k, v in (("expires", expires), ("remind_from", remind_from)):
        v = (v or "").strip()
        if v:
            try:
                _dt.date.fromisoformat(v)
            except ValueError:
                raise KiwoomError("날짜는 YYYY-MM-DD 형식으로 넣어 주세요") from None
        vals[k] = v or None
    if vals["expires"] and vals["remind_from"] and vals["remind_from"] > vals["expires"]:
        raise KiwoomError("갱신 알림 시작일은 만료일보다 앞이어야 해요")
    with _lock:
        d = _load()
        k = d.get("kiwoom", {}).get(mode)
        if not k:
            raise KiwoomError(f"{MODE_LABEL[mode]} 키가 저장되어 있지 않습니다")
        for name, v in vals.items():
            if v:
                k[name] = v
            else:
                k.pop(name, None)
        _save(d)


def key_reminders(today) -> list[tuple[str, str]]:
    """갱신 알림을 보낼 키: [(mode, 문구)]. 알림 시작일(없으면 만료 23일 전)부터 매일."""
    import datetime as _dt

    out = []
    for m, k in _load().get("kiwoom", {}).items():
        exp = k.get("expires")
        if m not in BASES or not exp:
            continue
        e = _dt.date.fromisoformat(exp)
        start = _dt.date.fromisoformat(k["remind_from"]) if k.get("remind_from") else e - _dt.timedelta(days=23)
        if today < start:
            continue
        left = (e - today).days
        when = f"{left}일 남음" if left > 0 else ("오늘 만료" if left == 0 else f"{-left}일 전에 만료됨")
        out.append((m, f"키움 {MODE_LABEL[m]} API 키 만료 {exp} ({when}) — 키움 REST API 사이트에서 갱신하고 "
                       "앱 설정 → 키움 증권 연결에서 새 키와 만료일을 저장하세요"))
    return out


def account_test(mode: str) -> dict:
    """계좌 조회 시험 (읽기 전용): 예수금·주문가능·추정자산·보유 종목 수. 계좌번호는 돌려주지 않는다."""
    c = cash(mode)
    b = balance(mode)
    return {"ok": True, "mode": mode, "deposit": c.get("deposit"), "orderable": c.get("orderable"),
            "assets": b.get("assets"), "holdings": len(b.get("holdings") or [])}


def clear_keys(mode: str) -> None:
    _check_mode(mode)
    with _lock:
        d = _load()
        d.get("kiwoom", {}).pop(mode, None)
        _save(d)
        _tokens.pop(mode, None)


def _keys(mode: str) -> dict:
    k = _load().get("kiwoom", {}).get(mode)
    if not k:
        raise KiwoomError(f"{MODE_LABEL[mode]} 키가 저장되어 있지 않습니다")
    return k


def view() -> dict:
    """화면용: 키는 끝 4자리만."""
    d = _load().get("kiwoom", {})
    return {m: ({"saved": True, "key_tail": d[m]["appkey"][-4:], "saved_at": d[m].get("saved_at", ""),
                 "expires": d[m].get("expires"), "remind_from": d[m].get("remind_from")}
                if m in d else {"saved": False}) for m in BASES}


# ---------------------------------------------------------------- 호출
def _post(mode: str, path: str, body: dict, headers: dict | None = None, with_headers: bool = False):
    """키움 POST. with_headers=True 면 (응답, 응답 헤더) — 연속조회(cont-yn·next-key)용."""
    try:
        r = requests.post(BASES[mode] + path, json=body, headers={**_HEADERS, **(headers or {})}, timeout=15)
    except requests.RequestException as e:
        if _not_sent(e):
            raise KiwoomError(f"키움 서버에 연결하지 못했습니다: {e}") from e
        # 응답 시간 초과·응답 중 끊김: 요청은 키움에 닿았을 수 있다
        raise KiwoomUncertain(f"키움 응답을 받지 못했습니다 (결과 모름): {e}") from e
    try:
        data = r.json()
    except ValueError:
        if path == ORDER_PATH:  # 주문인데 데이터가 아닌 응답(점검·프록시 페이지 등) → 들어갔는지 모른다 (다시 보내지 않게)
            raise KiwoomUncertain(f"키움 주문 응답 {r.status_code} (결과 모름): {_html_note(r.text)}")
        if r.status_code >= 500:  # 키움 서버 쪽 일시 오류 (HTML 페이지가 온다) — 요청이 처리됐는지는 모른다
            raise KiwoomUncertain(f"키움 응답 오류 {r.status_code}: 키움 서버 일시 오류 (잠시 뒤 저절로 풀림)")
        raise KiwoomError(f"키움 응답 오류 {r.status_code}: {_html_note(r.text)}")
    if r.status_code >= 500:
        raise KiwoomUncertain(f"키움 응답 오류 {r.status_code}: {_explain(data.get('return_msg') or '키움 서버 일시 오류')}")
    if r.status_code >= 400 or data.get("return_code", 0) not in (0, "0"):
        raise KiwoomError(_explain(data.get("return_msg") or f"HTTP {r.status_code}"))
    if with_headers:
        return data, dict(getattr(r, "headers", None) or {})
    return data


def _html_note(text: str) -> str:
    """키움이 JSON 대신 웹페이지를 줄 때(서버 점검 안내 등) 그 제목만 짧게."""
    import html
    import re

    t = re.search(r"<title[^>]*>(.*?)</title>", text or "", re.I | re.S)
    title = html.unescape(re.sub(r"\s+", " ", t.group(1))).strip() if t else ""
    if "<html" in (text or "").lower():
        return f"키움 서버가 데이터 대신 안내 페이지를 보냄 — 서버 점검 중일 수 있어요 ({title or '제목 없음'})"
    return (text or "")[:200]


def _not_sent(e: requests.RequestException) -> bool:
    """연결을 맺지 못해 요청이 키움에 닿지 않은 게 확실한 오류 (연결 시간 초과·연결 거부·주소 못 찾음)."""
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return True
    if isinstance(e, (requests.exceptions.ProxyError, requests.exceptions.SSLError)):
        return False
    if isinstance(e, requests.exceptions.ConnectionError):
        r = e.args[0] if e.args else None
        # 연결 단계 실패는 MaxRetryError(reason=NewConnectionError·ConnectTimeoutError) 로 온다.
        # 보낸 뒤 끊긴 것은 ProtocolError('Connection aborted.') 라서 여기 해당하지 않는다.
        return isinstance(r, MaxRetryError) and isinstance(r.reason, ConnectTimeoutError)
    return isinstance(e, (requests.exceptions.URLRequired, requests.exceptions.MissingSchema,
                          requests.exceptions.InvalidSchema, requests.exceptions.InvalidURL))


def _explain(msg: str) -> str:
    if "IP" in msg or "ip" in msg:
        return f"{msg}\n→ 키움 사이트의 허용 IP 에 이 서버 주소가 등록되어 있는지 확인하세요."
    if "appkey" in msg.lower() or "secret" in msg.lower() or "8001" in msg or "8002" in msg:
        return f"{msg}\n→ 키가 맞는지, 모의투자 키를 실전 칸에(또는 반대로) 넣지 않았는지 확인하세요."
    return msg


def token(mode: str) -> str:
    _check_mode(mode)
    with _lock:
        cur = _tokens.get(mode)
        if cur and cur[1] > time.time() + 300:
            return cur[0]
    k = _keys(mode)
    data = _post(mode, "/oauth2/token", {"grant_type": "client_credentials",
                                         "appkey": k["appkey"], "secretkey": k["secretkey"]})
    tok = data.get("token")
    if not tok:
        raise KiwoomError(data.get("return_msg") or "토큰을 받지 못했습니다")
    exp = time.time() + 23 * 3600  # 보통 하루. expires_dt 형식이 바뀌어도 넉넉히 다시 받는다
    with _lock:
        _tokens[mode] = (tok, exp)
    return tok


# API 별 최소 호출 간격(초). 키움 유량 제한보다 넉넉하게.
# 계좌 TR(/api/dostk/acnt: 잔고·예수금·체결 등)은 2026-11-12 부터 초당 1회 → 계좌 TR 끼리는 모두 묶어서 1.1초 간격
MIN_GAP = {"kt00018": 0.4}
DEFAULT_GAP = 0.25
ACNT_PATH, ACNT_GAP = "/api/dostk/acnt", 1.1
_rate_lock = threading.Lock()
_last_call: dict[str, float] = {}


def _throttle(api_id: str, path: str = "") -> None:
    key, gap = ("acnt", ACNT_GAP) if path == ACNT_PATH else (api_id, MIN_GAP.get(api_id, DEFAULT_GAP))
    with _rate_lock:
        wait = _last_call.get(key, 0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[key] = time.monotonic()


ORDER_PATH = "/api/dostk/ordr"


def _rate_limited(msg: str) -> bool:
    """요청 개수 제한 거절인지: 오류 코드 1700~1702 나 '요청 개수·호출 횟수' 문구만.
    '매도가능수량을 초과' 같은 확정 거절은 아니다 (다시 보내도 소용없음)."""
    return bool(re.search(r"(?<!\d)170[0-2](?!\d)", msg)) or any(w in msg for w in ("요청 개수", "요청개수", "호출 횟수", "호출횟수"))


def call(mode: str, path: str, api_id: str, body: dict) -> dict:
    """키움 호출 (첫 페이지). 자세한 재시도 규칙은 _call."""
    return _call(mode, path, api_id, body)[0]


MAX_PAGES = 50  # 연속조회 최대 쪽수. 넘으면 일부만 보고 판단하지 않게 오류('모름')로 올린다


def call_rows(mode: str, path: str, api_id: str, body: dict, key: str, required: bool = False,
              max_pages: int | None = None) -> list[dict]:
    """조회 TR 의 목록 칸(key)을 연속조회로 끝 페이지까지 모은다 (응답 헤더 cont-yn='Y' 면 next-key 로 다음 페이지).
    required: 목록 칸이 없으면 오류 ('없음'과 '모름'을 구분해야 할 때). 다음 페이지를 다 못 읽으면 오류 (일부만 보고 판단하지 않게)."""
    if path == ORDER_PATH:
        raise KiwoomError("주문 TR 은 연속조회하지 않습니다")
    max_pages = max_pages or MAX_PAGES
    rows: list[dict] = []
    cont, nxt = "N", ""
    for _ in range(max_pages):
        d, h = _call(mode, path, api_id, body, cont, nxt)
        part = d.get(key)
        if required and not isinstance(part, list):
            raise KiwoomError(f"{api_id} 응답에 목록({key})이 없습니다")
        rows += part or []
        hl = {str(k).lower(): v for k, v in h.items()}
        if str(hl.get("cont-yn", "N")).upper() != "Y":
            return rows
        cont, nxt = "Y", str(hl.get("next-key", "") or "")
        if not nxt:
            raise KiwoomError(f"{api_id} 다음 페이지 키(next-key)가 없습니다")
    raise KiwoomError(f"{api_id} 페이지가 너무 많습니다 ({max_pages}쪽 넘음)")


def _call(mode: str, path: str, api_id: str, body: dict, cont: str = "N", nxt: str = "") -> tuple[dict, dict]:
    """키움 호출. (응답, 응답 헤더). 일시 오류는 잠시 뒤 다시 (최대 3번).

    주문·정정·취소(/api/dostk/ordr)는 요청이 키움에 닿았을 수 있는 오류(응답 시간 초과·5xx·응답 중 끊김)에서
    다시 보내지 않고 KiwoomUncertain 을 올린다 — 다시 보내면 같은 주문이 두 번 나갈 수 있다.
    확실히 안 나간 경우(연결 실패·요청 개수 제한 거절·토큰 만료 거절)만 다시 보낸다. 조회는 전처럼 다시 시도한다.
    """
    order = path == ORDER_PATH
    for attempt in range(3):
        _throttle(api_id, path)
        try:
            auth = f"Bearer {token(mode)}"
        except KiwoomError as e:  # 토큰 받기 단계: 주문은 아직 안 나갔다
            msg = str(e)
            if attempt < 2 and (isinstance(e, KiwoomUncertain) or "연결하지 못했습니다" in msg or _rate_limited(msg)):
                time.sleep(1.0 + attempt)
                continue
            raise KiwoomError(msg) from e
        try:
            return _post(mode, path, body, {"api-id": api_id, "authorization": auth, "cont-yn": cont, "next-key": nxt},
                         with_headers=True)
        except KiwoomUncertain as e:
            if order:
                raise  # 주문은 결과를 모르면 다시 보내지 않는다
            if attempt < 2:
                time.sleep(1.0 + attempt)  # 조회: 키움 서버 일시 오류(502·503·504)·끊김 → 잠시 뒤 다시
                continue
            raise KiwoomError(str(e)) from e  # 조회 오류는 '결과 모름'으로 올리지 않는다
        except KiwoomError as e:
            msg = str(e)
            if attempt < 2 and _rate_limited(msg):
                time.sleep(1.2)  # 요청 개수 제한 → 잠시 뒤 다시
                continue
            if attempt < 2 and "연결하지 못했습니다" in msg:
                time.sleep(1.0 + attempt)  # 연결 자체가 안 됨 → 요청이 안 나갔으니 다시
                continue
            if attempt < 2 and ("8005" in msg or "Token이 유효하지" in msg):
                with _lock:
                    _tokens.pop(mode, None)
                continue
            raise
    raise KiwoomError("키움 요청 재시도 실패")


def num(v) -> float | None:
    """키움 숫자 문자열("+70000", "-1.25") → 숫자. 부호는 등락 방향 표시라 가격에서는 뗀다."""
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def quote(mode: str, code: str) -> dict:
    """종목기본정보요청(ka10001) 으로 현재가."""
    d = call(mode, "/api/dostk/stkinfo", "ka10001", {"stk_cd": code})
    price = num(d.get("cur_prc"))
    return {"code": code, "name": d.get("stk_nm", ""), "price": abs(price) if price is not None else None,
            "change_pct": num(d.get("flu_rt"))}


RISK_WORDS = ("관리종목", "관리", "거래정지", "정지", "정리매매", "투자위험", "투자경고", "환기", "불성실", "단기과열")
ORDER_WARN = {"2": "정리매매", "3": "단기과열", "4": "투자위험", "5": "투자경고"}


def stock_risk(mode: str, code: str) -> str | None:
    """종목정보 조회(ka10100): 관리종목·거래정지·정리매매·투자경고/위험·단기과열·투자주의환기면 그 이유, 아니면 None."""
    d = call(mode, "/api/dostk/stkinfo", "ka10100", {"stk_cd": code})
    warn = str(d.get("orderWarning", "")).strip()
    if warn in ORDER_WARN:
        return ORDER_WARN[warn]
    text = " ".join(str(d.get(k, "")) for k in ("state", "auditInfo"))
    for w in RISK_WORDS:
        if w in text and "증거금" not in w:
            return text.strip()[:40] or w
    return None


def test(mode: str) -> dict:
    q = quote(mode, "005930")
    return {"ok": True, "mode": mode, **q}


def quotes_full(mode: str, codes: list[str]) -> dict[str, dict]:
    """지정종목 정보요청(ka10095): 여러 종목의 오늘 시가·고가·저가·현재가·등락률 (KRX)."""
    out: dict[str, dict] = {}
    for k in range(0, len(codes), 50):
        d = call(mode, "/api/dostk/stkinfo", "ka10095", {"stk_cd": "|".join(codes[k:k + 50])})
        for r in d.get("atn_stk_infr") or []:
            v = num(r.get("cur_prc"))
            if not v:
                continue
            a = lambda key: abs(num(r.get(key)) or 0) or None  # noqa: E731
            out[str(r.get("stk_cd", "")).replace("_AL", "").replace("_NX", "")[-6:]] = {
                "price": abs(v), "open": a("open_pric"), "high": a("high_pric"), "low": a("low_pric"),
                "change_pct": num(r.get("flu_rt")), "volume": a("trde_qty"),
                "value": (a("trde_prica") or 0) * 1e6 or None,  # 백만원 → 원
                "mktcap": (a("mac") or 0) * 1e8 or None,  # 억원 → 원
                "name": r.get("stk_nm", ""), "time": r.get("cntr_tm"), "date": r.get("dt"),
            }
    return out


def quotes(mode: str, codes: list[str]) -> dict[str, float]:
    """여러 종목 현재가만."""
    return {c: q["price"] for c, q in quotes_full(mode, codes).items()}


INDEX_CODES = {"KOSPI": ("0", "001"), "KOSDAQ": ("1", "101")}


def index_quotes(mode: str) -> dict[str, dict]:
    """업종현재가요청(ka20001): 코스피·코스닥 종합지수 현재가."""
    out = {}
    for key, (mk, cd) in INDEX_CODES.items():
        d = call(mode, "/api/dostk/sect", "ka20001", {"mrkt_tp": mk, "inds_cd": cd})
        v = num(d.get("cur_prc"))
        if v:
            a = lambda k: abs(num(d.get(k)) or 0) or None  # noqa: E731 — 시가·고가·저가 (칸이 없으면 None)
            out[key] = {"price": abs(v), "change": num(d.get("pred_pre")), "change_pct": num(d.get("flu_rt")),
                        "time": d.get("inds_cur_prc_tm"), "open": a("open_pric"), "high": a("high_pric"), "low": a("low_pric")}
    return out


def minute_bars(mode: str, code: str, scope: int = 5) -> list[dict]:
    """주식분봉차트조회(ka10080): 가장 최근 거래일의 분봉 (오래된 것부터)."""
    if scope not in (1, 3, 5, 10, 15, 30, 45, 60):
        raise KiwoomError("분봉 단위는 1·3·5·10·15·30·45·60분")
    d = call(mode, "/api/dostk/chart", "ka10080", {"stk_cd": code, "tic_scope": str(scope), "upd_stkpc_tp": "1"})
    rows = []
    for r in d.get("stk_min_pole_chart_qry") or []:
        t = str(r.get("cntr_tm", ""))
        c = num(r.get("cur_prc"))
        if len(t) < 12 or not c:
            continue
        rows.append({"t": f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}", "c": abs(c),
                     "o": abs(num(r.get("open_pric")) or c), "h": abs(num(r.get("high_pric")) or c),
                     "l": abs(num(r.get("low_pric")) or c), "v": abs(num(r.get("trde_qty")) or 0)})
    if not rows:
        return []
    rows.sort(key=lambda x: x["t"])
    last_day = rows[-1]["t"][:10]
    return [x for x in rows if x["t"].startswith(last_day)]


# ---------------------------------------------------------------- 계좌
def cash(mode: str) -> dict:
    """예수금상세현황(kt00001): 주문가능금액 등."""
    d = call(mode, "/api/dostk/acnt", "kt00001", {"qry_tp": "3"})
    return {"deposit": num(d.get("entr")), "orderable": num(d.get("ord_alow_amt")),
            "d2": num(d.get("d2_entra"))}


def balance(mode: str) -> dict:
    """계좌평가잔고내역(kt00018): 보유 종목."""
    d = call(mode, "/api/dostk/acnt", "kt00018", {"qry_tp": "1", "dmst_stex_tp": "KRX"})
    rows = []
    for r in d.get("acnt_evlt_remn_indv_tot") or []:
        qty = num(r.get("rmnd_qty")) or 0
        if qty <= 0:
            continue
        rows.append({"code": str(r.get("stk_cd", ""))[-6:], "name": r.get("stk_nm", ""), "qty": int(qty),
                     "avg_price": abs(num(r.get("pur_pric")) or 0), "price": abs(num(r.get("cur_prc")) or 0),
                     "pnl": num(r.get("evltv_prft")), "ret": num(r.get("prft_rt"))})
    return {"total_buy": num(d.get("tot_pur_amt")), "total_eval": num(d.get("tot_evlt_amt")),
            "pnl": num(d.get("tot_evlt_pl")), "ret": num(d.get("tot_prft_rt")),
            "assets": num(d.get("prsm_dpst_aset_amt")), "holdings": rows}


def _kind(io_tp_nm) -> str:
    """주문 구분: 원주문(order) · 취소 주문(cancel) · 정정 주문(modify). 취소·정정 줄을 원주문으로 오인하지 않게."""
    t = str(io_tp_nm or "")
    return "cancel" if "취소" in t else "modify" if "정정" in t else "order"


def executions(mode: str) -> dict[str, dict]:
    """체결요청(ka10076) 오늘 체결을 주문번호별로 모은다: {ord_no: {qty, price, left, ordered, code, side, kind}}."""
    # 체결마다 한 줄이면 첫 페이지만 읽을 때 뒤 체결이 빠진다 → 끝 페이지까지
    return _parse_exec(call_rows(mode, ACNT_PATH, "ka10076", EXEC_BODY, "cntr"))


EXEC_BODY = {"qry_tp": "0", "sell_tp": "0", "stex_tp": "0"}
OPEN_BODY = {"all_stk_tp": "0", "trde_tp": "0", "stk_cd": "", "stex_tp": "0"}


def _parse_exec(rows: list) -> dict[str, dict]:
    """ka10076 줄들 → 주문번호별 {qty, price, left, ordered, code, side, kind}."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(str(r.get("ord_no", "")).lstrip("0") or "0", []).append(r)
    out = {}
    for no, rs in by.items():
        ordered = max(abs(num(r.get("ord_qty")) or 0) for r in rs)
        left = min(abs(num(r.get("oso_qty")) or 0) for r in rs)
        q = [abs(num(r.get("cntr_qty")) or 0) for r in rs]
        p = [abs(num(r.get("cntr_pric")) or 0) for r in rs]
        # 체결 수량은 실제 체결(cntr_qty)로 센다. '주문 - 미체결'은 취소된 주문이면 미체결이 0 이 돼서
        # 취소한 수량까지 체결로 잘못 센다 (10/29 에이디테크놀로지: 목표가 주문 취소 → '목표 매도 체결'로 오인).
        sq = sum(q)
        real = sq if sq <= ordered + 0.5 else max(q)  # 체결마다 한 줄이면 합, 누적 줄이 여러 개면 가장 큰 값
        filled = min(ordered - left, real)
        if sq and abs(sq - real) < 0.5:  # 체결마다 한 줄 (또는 누적 한 줄)
            price = sum(a * b for a, b in zip(q, p)) / sq
        else:
            price = p[q.index(max(q))] if q else 0
        out[no] = {"qty": int(filled), "price": price, "left": int(left), "ordered": int(ordered),
                   "code": str(rs[0].get("stk_cd", ""))[-6:],
                   "side": "sell" if "매도" in str(rs[0].get("io_tp_nm", "")) else "buy", "kind": _kind(rs[0].get("io_tp_nm"))}
    return out


def open_orders(mode: str) -> dict[str, dict]:
    """미체결요청(ka10075): 아직 체결이 안 끝난 주문 {ord_no: {qty, price, left, ordered, code, side}} (executions 와 같은 모양).
    체결요청(ka10076)에는 체결이 하나도 없는 주문이 안 보일 수 있어, 결과 모르는 주문을 찾을 때만 같이 본다.
    ※ 응답 칸 이름(oso·ord_no·ord_qty·oso_qty·cntr_qty)은 실제 응답으로 한 번 확인 필요.
    목록 칸(oso)이 없거나, 줄이 있는데 하나도 해석 못 하거나, 다음 페이지를 다 못 읽으면 오류로 올린다
    (조용히 빈 결과를 주면 '주문 없음 = 취소 확인됨'으로 오인할 수 있다)."""
    rows = call_rows(mode, ACNT_PATH, "ka10075", OPEN_BODY, "oso", required=True)
    out = _parse_open(rows)
    if rows and not out:
        raise KiwoomError("미체결 조회 응답을 해석하지 못했습니다 (칸 이름이 다름)")
    return out


def _parse_open(rows: list) -> dict[str, dict]:
    """ka10075 줄들 → 주문번호별 {qty, price, left, ordered, code, side, kind}. 해석 못 한 줄은 건너뛴다."""
    out = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        no = str(r.get("ord_no", "")).lstrip("0")
        ordered = abs(num(r.get("ord_qty")) or 0)
        if not no or not ordered:
            continue
        out[no] = {"qty": int(abs(num(r.get("cntr_qty")) or 0)), "price": abs(num(r.get("cntr_pric")) or 0),
                   "left": int(abs(num(r.get("oso_qty")) or 0)), "ordered": int(ordered),
                   "code": str(r.get("stk_cd", ""))[-6:],
                   "side": "sell" if "매도" in str(r.get("io_tp_nm", "")) else "buy", "kind": _kind(r.get("io_tp_nm"))}
    return out


def probe(mode: str) -> dict:
    """실전 전 확인용 (읽기 전용): 미체결(ka10075)·체결(ka10076) 첫 쪽 응답의 '모양'만 돌려준다.
    칸 이름·줄 수·첫 줄의 칸 이름·연속조회 헤더(cont-yn 값, next-key 있는지)·우리 파서가 해석한 줄 수.
    값(계좌번호·종목·가격·메시지)과 토큰은 넣지 않는다. 주문 TR 은 부르지 않는다."""
    out = {}
    for api_id, body, key, parse in (("ka10075", OPEN_BODY, "oso", _parse_open), ("ka10076", EXEC_BODY, "cntr", _parse_exec)):
        try:
            d, h = _call(mode, ACNT_PATH, api_id, body)
            hl = {str(k).lower(): v for k, v in h.items()}
            rows = d.get(key) if isinstance(d.get(key), list) else []
            first = rows[0] if rows and isinstance(rows[0], dict) else {}
            cy = str(hl.get("cont-yn", "")).upper()
            out[api_id] = {
                "list_key": key, "has_list": isinstance(d.get(key), list),
                "top_keys": sorted(str(k) for k in d.keys()),
                "lists": {str(k): len(v) for k, v in d.items() if isinstance(v, list)},
                "rows": len(rows), "first_row_keys": sorted(str(k) for k in first.keys()),
                "return_code": str(d.get("return_code", ""))[:6],
                "cont_yn": cy if cy in ("Y", "N") else ("?" if cy else ""), "has_next_key": bool(hl.get("next-key")),
                "parsed": len(parse(rows)),
            }
        except Exception as e:  # noqa: BLE001
            out[api_id] = {"error": str(e)[:200]}
    return out


# ---------------------------------------------------------------- 주문 (모의투자만)
ORDER_MODES = {"mock"}


def _ord(mode: str, api_id: str, body: dict) -> str:
    if mode not in ORDER_MODES:
        raise KiwoomError("실전 주문은 아직 막혀 있습니다 (모의투자에서 충분히 시험한 뒤 열 예정)")
    d = call(mode, ORDER_PATH, api_id, {"dmst_stex_tp": "KRX", **body})
    no = str(d.get("ord_no", "")).lstrip("0")
    if not no:  # 정상 응답인데 주문번호가 없다 → 들어갔는지 모른다
        raise KiwoomUncertain(f"주문번호를 받지 못했습니다 (결과 모름): {d.get('return_msg') or ''}".strip())
    return no


def buy_limit(mode: str, code: str, qty: int, price: int) -> str:
    return _ord(mode, "kt10000", {"stk_cd": code, "ord_qty": str(qty), "ord_uv": str(price), "trde_tp": "0"})


def sell_limit(mode: str, code: str, qty: int, price: int) -> str:
    return _ord(mode, "kt10001", {"stk_cd": code, "ord_qty": str(qty), "ord_uv": str(price), "trde_tp": "0"})


def sell_market(mode: str, code: str, qty: int) -> str:
    return _ord(mode, "kt10001", {"stk_cd": code, "ord_qty": str(qty), "ord_uv": "", "trde_tp": "3"})


# 장전 시간외 종가(08:30~08:40, 전일 종가로 체결) 주문의 trde_tp.
# ⚠ 확인 필요: 키움 REST kt10001 문서의 trde_tp 표에서 '61 = 장시작전시간외'로 알고 있으나 실제 응답으로 확인 안 됨
#   (81 = 장마감후시간외, 62 = 시간외단일가). 모의투자가 받는지도 모름 → `python -m sbt.preclose_probe` 로 08:30~08:40 에 시험.
PRE_CLOSE_TP = "61"


def sell_preclose(mode: str, code: str, qty: int) -> str:
    """장전 시간외 종가 매도 (가격 없이, 전일 종가로). 거절되면 KiwoomError — 자동 매매는 시초가 매도로 바꾼다."""
    return _ord(mode, "kt10001", {"stk_cd": code, "ord_qty": str(qty), "ord_uv": "", "trde_tp": PRE_CLOSE_TP})


def cancel(mode: str, code: str, ord_no: str) -> str:
    return _ord(mode, "kt10003", {"orig_ord_no": ord_no.zfill(7), "stk_cd": code, "cncl_qty": "0"})


def tick(price: float) -> int:
    """KRX 호가 단위 (2023년 개편 기준, 코스피·코스닥 공통)."""
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if price < lim:
            return t
    return 1000


def round_tick(price: float, up: bool) -> int:
    import math

    t = tick(price)
    return int((math.ceil if up else math.floor)(price / t) * t)


# ---------------------------------------------------------------- 이 서버의 바깥 주소 (허용 IP 등록용)
_ip: tuple[str, float] | None = None


def server_ip() -> str | None:
    global _ip
    if _ip and _ip[1] > time.time():
        return _ip[0]
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            ip = requests.get(url, timeout=5).text.strip()
            if ip and len(ip) <= 45:
                _ip = (ip, time.time() + 3600)
                return ip
        except requests.RequestException:
            continue
    return None
