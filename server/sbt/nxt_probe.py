"""키움 '모의투자'가 넥스트레이드(NXT) 주문을 받는지 한 번 시험한다 (모의 계좌에서만).

체결될 수 없는 낮은 가격(현재가 −25%)으로 1주 NXT 지정가 매수를 내고, 접수되면 미체결에서 보이는지 본 뒤 바로 취소한다.
실전(real)은 ORDER_MODES 로 막혀 있어 여기서도 쓰지 않는다.

  python -m sbt.nxt_probe            # 삼성전자(005930)로 시험
  python -m sbt.nxt_probe 000660     # 다른 종목 (NXT 거래 종목이어야 함)
"""

from __future__ import annotations

import sys
import time

from .broker import kiwoom as kw


def main(argv: list[str] | None = None) -> int:
    code = (argv or sys.argv[1:] or ["005930"])[0]
    mode = "mock"
    q = kw.quotes_full(mode, [code]).get(code)
    if not q:
        print(f"✗ {code} 시세를 못 받았습니다")
        return 1
    price = kw.round_tick(q["price"] * 0.75, up=True)
    print(f"{q.get('name', code)} 현재가 {q['price']:,.0f} → 시험 주문가 {price:,} (1주 · 체결 안 되는 가격)")
    body = {"stk_cd": code, "ord_qty": "1", "ord_uv": str(price), "trde_tp": "0", "dmst_stex_tp": "NXT"}
    try:
        no = kw._ord(mode, "kt10000", body)
    except kw.KiwoomUncertain as e:
        print(f"? 결과 모름: {e} — 영웅문(모의) 미체결에서 확인하고 있으면 직접 취소해 주세요")
        return 2
    except kw.KiwoomError as e:
        print(f"✗ NXT 주문 거절: {e}")
        print("→ 모의투자는 NXT 주문을 받지 않는 것으로 보여요 (또는 지금 NXT 장 시간이 아님)")
        return 0
    print(f"✓ NXT 주문 접수 · 주문번호 {no}")
    time.sleep(2)
    try:
        oo = kw.open_orders(mode)
        print("미체결 목록에 보임" if no in oo else "미체결 목록(기본 조회)에는 안 보임 — NXT 주문 조회는 따로 설정이 필요할 수 있음")
    except kw.KiwoomError as e:
        print(f"미체결 조회 실패: {e}")
    for stex in ("NXT", "KRX"):
        try:
            c = kw._ord(mode, "kt10003", {"orig_ord_no": no.zfill(7), "stk_cd": code, "cncl_qty": "0", "dmst_stex_tp": stex})
            print(f"✓ 취소 접수 ({stex}) · 취소번호 {c}")
            return 0
        except kw.KiwoomError as e:
            print(f"취소 실패 ({stex}): {e}")
    print("⚠ 취소를 못 했어요. 영웅문(모의)에서 이 주문을 직접 취소해 주세요 (체결될 수 없는 가격이라 급하지는 않아요)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
