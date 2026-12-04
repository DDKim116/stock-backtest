"""홈 시장 카드 뒷면: 미국 지수 · 환율 현재가 (읽기 전용).

- 소스: 야후 파이낸스 차트 API (서버에서 호출). 키움 REST 에는 해외지수·환율 시세 TR 을 쓰지 않는다.
- 야후 시세는 실시간이 아닐 수 있다 (지수는 거래소 사정에 따라 지연, 환율은 야후가 모은 시장 시세이며 은행 고시환율이 아님).
  그래서 값마다 소스가 준 시각(at)을 같이 돌려주고, 화면은 그 시각을 그대로 보여 준다.
- 실패한 종목은 마지막으로 받은 값을 stale=True 로 돌려준다.
"""
from __future__ import annotations

import datetime as dt
import threading
from concurrent.futures import ThreadPoolExecutor, wait

import requests

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
# key: (야후 기호, 이름, 곱할 값) — 엔은 100엔당
SYMBOLS: dict[str, tuple[str, str, float]] = {
    "SP500": ("^GSPC", "S&P 500", 1.0),
    "NASDAQ": ("^IXIC", "나스닥", 1.0),
    "DOW": ("^DJI", "다우", 1.0),
    "USDKRW": ("KRW=X", "달러", 1.0),
    "JPYKRW": ("JPYKRW=X", "엔 (100엔)", 100.0),
    "EURKRW": ("EURKRW=X", "유로", 1.0),
}
KST = dt.timezone(dt.timedelta(hours=9))
PER_TIMEOUT = 6  # 초: 종목 하나
DEADLINE = 10  # 초: 전체 상한 — 넘으면 받은 것만 쓰고 나머지는 마지막 값(stale)
_last: dict[str, dict] = {}
_lock = threading.Lock()


def _one(sess: requests.Session, sym: str, mult: float) -> dict:
    r = sess.get(CHART.format(sym=sym), params={"range": "1d", "interval": "5m"}, timeout=PER_TIMEOUT,
                 headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    meta = res["meta"]
    price = float(meta["regularMarketPrice"]) * mult
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    prev = float(prev) * mult if prev else None
    t = meta.get("regularMarketTime")
    at = dt.datetime.fromtimestamp(int(t), KST).isoformat(timespec="minutes") if t else None
    # 그날 시가·고가·저가 (5분봉에서) · 거래소 기준 날짜 — 시장 탭 지수 차트의 '오늘 봉'
    o = h = lo = None
    try:
        qd = (res.get("indicators") or {}).get("quote", [{}])[0]
        opens = [x for x in qd.get("open") or [] if x is not None]
        highs = [x for x in qd.get("high") or [] if x is not None]
        lows = [x for x in qd.get("low") or [] if x is not None]
        o = opens[0] * mult if opens else None
        h = max(highs) * mult if highs else None
        lo = min(lows) * mult if lows else None
    except (TypeError, ValueError, IndexError, KeyError):
        pass
    h = max(x for x in (h, meta.get("regularMarketDayHigh") and meta["regularMarketDayHigh"] * mult, price) if x)
    lo = min(x for x in (lo, meta.get("regularMarketDayLow") and meta["regularMarketDayLow"] * mult, price) if x)
    off = meta.get("gmtoffset")
    day = dt.datetime.fromtimestamp(int(t) + int(off), dt.timezone.utc).date().isoformat() if t and off is not None else None
    rd = lambda x: round(x, 2) if x else None  # noqa: E731
    return {"price": round(price, 2), "prev": round(prev, 2) if prev else None,
            "change_pct": round((price / prev - 1) * 100, 2) if prev else None, "at": at,
            "open": rd(o), "high": rd(h), "low": rd(lo), "day": day}


def fetch(sess: requests.Session | None = None) -> dict:
    """{key: {name, price, prev, change_pct, at, stale}} + source. 종목은 나란히 받고 전체 10초를 넘기지 않는다."""
    sess = sess or requests.Session()
    out: dict[str, dict] = {}
    pool = ThreadPoolExecutor(max_workers=len(SYMBOLS))
    futs = {key: pool.submit(_one, sess, sym, mult) for key, (sym, name, mult) in SYMBOLS.items()}
    wait(list(futs.values()), timeout=DEADLINE)
    pool.shutdown(wait=False, cancel_futures=True)  # 늦은 것은 기다리지 않는다
    for key, (sym, name, mult) in SYMBOLS.items():
        f = futs[key]
        try:
            if not f.done():
                raise TimeoutError
            v = {"name": name, **f.result(), "stale": False}
            with _lock:
                _last[key] = v
        except Exception:  # noqa: BLE001 — 한 종목이 실패·지연돼도 나머지는 보여 준다
            with _lock:
                v = {**_last[key], "stale": True} if key in _last else {"name": name, "price": None, "stale": True}
        out[key] = v
    return {"items": out, "source": "야후 파이낸스 (지연될 수 있음 · 시각은 소스 기준)"}
