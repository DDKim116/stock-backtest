"""키움 분봉(ka10080)을 과거로 얼마나 받을 수 있는지 한 종목으로 확인한다 (읽기 전용 · 주문 없음).

  python -m sbt.minute_probe                 # 삼성전자 5분봉, 모의 키
  python -m sbt.minute_probe 000660 5 real   # 종목 · 분 단위 · 키(mock/real, 조회만 함)

연속조회로 끝(또는 300쪽)까지 넘기며 쪽수 · 줄 수 · 가장 오래된 시각 · 걸린 시간을 보여 준다.
sbt.api.app 을 불러오지 않는다 (자동 매매를 따로 띄우지 않음).
"""
from __future__ import annotations

import sys
import time

from .broker import kiwoom as kw

MAX_PAGES = 300


def main(argv: list[str] | None = None) -> int:
    a = list(argv if argv is not None else sys.argv[1:])
    code = a[0] if len(a) > 0 else "005930"
    scope = a[1] if len(a) > 1 else "5"
    mode = a[2] if len(a) > 2 else "mock"
    body = {"stk_cd": code, "tic_scope": scope, "upd_stkpc_tp": "1"}
    t0 = time.time()
    cont, nxt = "N", ""
    pages = rows = 0
    first = last = None
    days: set[str] = set()
    times: set[str] = set()
    for _ in range(MAX_PAGES):
        try:
            d, h = kw._call(mode, "/api/dostk/chart", "ka10080", body, cont, nxt)
        except Exception as e:  # noqa: BLE001
            print(f"✗ {pages + 1}쪽에서 멈춤: {type(e).__name__}: {str(e)[:120]}")
            break
        part = d.get("stk_min_pole_chart_qry") or []
        pages += 1
        for r in part:
            t = str(r.get("cntr_tm", ""))
            if len(t) < 12:
                continue
            rows += 1
            days.add(t[:8])
            times.add(t[8:12])
            first = t if first is None or t < first else first
            last = t if last is None or t > last else last
        hl = {str(k).lower(): v for k, v in h.items()}
        if pages % 10 == 0:
            print(f"  … {pages}쪽 · {rows:,}줄 · 가장 오래된 {first[:8] if first else '-'}")
        if str(hl.get("cont-yn", "N")).upper() != "Y" or not part:
            print("  (더 이상 다음 쪽 없음)")
            break
        cont, nxt = "Y", str(hl.get("next-key", "") or "")
        if not nxt:
            print("  (다음 쪽 키 없음)")
            break
    else:
        print(f"  ({MAX_PAGES}쪽에서 멈춤 — 더 있을 수 있음)")
    took = time.time() - t0
    f = lambda t: f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}" if t else "-"  # noqa: E731
    print(f"\n{code} · {scope}분봉 · {mode} 키")
    print(f"쪽 {pages} · 줄 {rows:,} · 거래일 {len(days)}일 · {took:.0f}초 (쪽당 {took / max(pages, 1):.2f}초)")
    print(f"가장 오래된 {f(first)} · 가장 최근 {f(last)}")
    if times:
        print(f"하루 중 시각: {min(times)[:2]}:{min(times)[2:]} ~ {max(times)[:2]}:{max(times)[2:]} (NXT 시간 포함 여부 확인용)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
