"""앱 화면이 부르는 API 응답 시간 재기 (읽기 전용 · 서버 안에서 127.0.0.1 로).

  python -m sbt.perf_check

※ sbt.api.app 을 불러오지 않는다 (불러오면 자동매매 루프가 하나 더 뜰 수 있음). 토큰만 같은 방식으로 만든다.
   비밀번호·토큰은 출력하지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time

import requests

from . import config

BASE = "http://127.0.0.1:8000"
PATHS = [
    ("홈·매매", "/api/auto"), ("홈", "/api/auto/daily"), ("홈", "/api/auto/account"), ("홈", "/api/live/index"),
    ("홈", "/api/live/global"), ("홈", "/api/real/account"), ("홈", "/api/pulse"), ("홈", "/api/watch"),
    ("모든 탭", "/api/krx-status"), ("모든 탭", "/api/expiry"), ("시장", "/api/indices?group=kr"),
    ("시장", "/api/indices/bars?key=KOSPI"), ("차트", "/api/chart?code=069500"), ("차트", "/api/chart?code=005930"),
]


def _token() -> str:
    if not config.APP_PASSWORD:
        return ""
    exp = str(int(time.time()) + 600)
    key = hashlib.sha256(("sbt:" + config.APP_PASSWORD).encode()).digest()
    sig = hmac.new(key, exp.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{exp}.{sig}".encode()).decode()


def main() -> None:
    h = {"authorization": f"Bearer {_token()}"} if config.APP_PASSWORD else {}
    s = requests.Session()
    s.trust_env = False  # 프록시 쓰지 않음 (127.0.0.1)
    print(f"{'화면':<6} {'주소':<34} {'1번째':>8} {'2번째':>8}  크기")
    slow = []
    for where, path in PATHS:
        ts, size, code = [], 0, 0
        for _ in range(2):
            t0 = time.perf_counter()
            try:
                r = s.get(BASE + path, headers=h, timeout=30)
                code, size = r.status_code, len(r.content)
            except requests.RequestException as e:
                code, size = 0, 0
                print(f"{where:<6} {path:<34} 실패: {type(e).__name__}")
                break
            ts.append((time.perf_counter() - t0) * 1000)
        if ts:
            mark = "" if code == 200 else f"  (응답 {code})"
            print(f"{where:<6} {path:<34} {ts[0]:>6.0f}ms {ts[-1]:>6.0f}ms  {size / 1024:>6.0f}KB{mark}")
            if ts[0] > 1000:
                slow.append(path)
    print("\n1초 넘게 걸린 것: " + (", ".join(slow) if slow else "없음"))


if __name__ == "__main__":
    main()
