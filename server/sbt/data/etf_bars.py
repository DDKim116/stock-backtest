"""종목 데이터(KRX 주식)에 없는 국내 ETF(예: KODEX 200 069500)의 일봉을 야후에서 받아 캐시한다 (차트 화면용).

- 캐시: data/etf/{code}.csv · 6시간 지나면 다시 받는다 · 실패하면 옛 캐시를 그대로 쓴다.
- 오늘 봉(장중)은 화면이 키움 현재가로 따로 붙인다.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import pandas as pd

from .. import config

TTL = 6 * 3600
_lock = threading.Lock()
_failed: dict[str, float] = {}  # 받기 실패한 코드 → 시각 (10분 동안 다시 받지 않음)
FAIL_TTL = 600


def _path(code: str) -> Path:
    return config.DATA_DIR / "etf" / f"{code}.csv"


def _download(code: str) -> pd.DataFrame | None:
    import yfinance as yf

    df = yf.download(f"{code}.KS", start="2015-01-01", auto_adjust=False, progress=False, threads=False, timeout=15)
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    out = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    out = out[(out[["Open", "High", "Low", "Close"]] > 0).all(axis=1)]
    return pd.DataFrame({"date": out.index.strftime("%Y-%m-%d"), "open": out["Open"].round(2).values,
                         "high": out["High"].round(2).values, "low": out["Low"].round(2).values,
                         "close": out["Close"].round(2).values, "volume": out["Volume"].values})


def bars(code: str) -> list[dict]:
    """[{t,o,h,l,c,v}] — 받지 못하면 빈 목록."""
    if not re.fullmatch(r"\d{6}", code):
        return []
    p = _path(code)
    with _lock:
        fresh = p.exists() and time.time() - p.stat().st_mtime < TTL
        if not fresh and time.time() - _failed.get(code, 0) > FAIL_TTL:
            _failed.pop(code, None)
            try:
                df = _download(code)
                if df is not None and len(df) and (not p.exists() or len(df) >= sum(1 for _ in p.open()) * 0.9 - 1):
                    p.parent.mkdir(parents=True, exist_ok=True)
                    df.to_csv(p, index=False)
                if df is None or not len(df):
                    _failed[code] = time.time()
            except Exception:  # noqa: BLE001 — 야후가 안 되면 옛 캐시 (10분 동안은 다시 묻지 않음)
                _failed[code] = time.time()
        if not p.exists():
            return []
        df = pd.read_csv(p)
    return [{"t": r.date, "o": float(r.open), "h": float(r.high), "l": float(r.low), "c": float(r.close),
             "v": float(r.volume), "a": None, "m": None, "x": None} for r in df.itertuples()]
