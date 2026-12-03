"""키움 '모의투자'가 장전 시간외 종가 주문(08:30~08:40, 전일 종가)을 받는지 한 번 시험한다 (모의 계좌에서만).

1주 장전 시간외 종가 주문을 내고, 접수되면 미체결·체결에서 보이는지 본 뒤 (안 팔렸으면) 바로 취소한다.
- 기본: 1주 '매수' (KODEX 200 1주 ≈ 수만 원 · 바로 체결되면 1주가 생김 → 노는 돈 ETF 기능이 켜져 있으면 ETF 로 맞춰 기록됨)
- sell: ETF 를 들고 있을 때 1주 '매도'로 시험 (자동 매매가 쓰는 쪽)
실전(real)은 ORDER_MODES 로 막혀 있어 여기서도 쓰지 않는다. 08:30~08:40 에 돌려야 의미가 있다.

  python -m sbt.preclose_probe              # 069500 1주 매수로 시험
  python -m sbt.preclose_probe sell         # 069500 1주 매도로 시험
  python -m sbt.preclose_probe buy 102110   # 다른 종목
"""

from __future__ import annotations

import datetime as dt
import sys
import time

from .broker import kiwoom as kw


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    side = args.pop(0) if args and args[0] in ("buy", "sell") else "buy"
    code = args[0] if args else "069500"
    mode = "mock"
    now = dt.datetime.now().time()
    if not dt.time(8, 30) <= now < dt.time(8, 40):
        print(f"⚠ 지금 {now:%H:%M} — 장전 시간외 종가는 08:30~08:40 에만 받습니다 (지금은 거절되는 게 정상일 수 있음)")
    api = "kt10000" if side == "buy" else "kt10001"
    body = {"stk_cd": code, "ord_qty": "1", "ord_uv": "", "trde_tp": kw.PRE_CLOSE_TP}
    print(f"{code} 1주 장전 시간외 종가 {'매수' if side == 'buy' else '매도'} 시험 (trde_tp={kw.PRE_CLOSE_TP})")
    try:
        no = kw._ord(mode, api, body)
    except kw.KiwoomUncertain as e:
        print(f"? 결과 모름: {e} — 영웅문(모의) 미체결·체결에서 확인해 주세요")
        return 2
    except kw.KiwoomError as e:
        print(f"✗ 거절: {e}")
        print("→ 모의투자가 장전 시간외 종가를 안 받거나(또는 시간 밖·코드 다름). 자동 매매는 08:50 시초가 매도로 바꿔서 합니다.")
        print("  설정에서 아침 매도 방식을 '시초가 매도 뒤 매수'로 바꿔 두면 매일 거절 기록이 안 남습니다.")
        return 0
    print(f"✓ 접수 · 주문번호 {no}")
    time.sleep(2)
    filled = 0
    try:
        e = kw.executions(mode).get(no)
        filled = int(e["qty"]) if e else 0
        print(f"체결: {filled}주" + (f" @ {e['price']:,.0f}" if e and filled else ""))
    except kw.KiwoomError as e:
        print(f"체결 조회 실패: {e}")
    try:
        cash = kw.cash(mode)
        print(f"주문가능금액 {cash.get('orderable') or 0:,.0f}원 (매도로 시험했다면 판 돈이 바로 잡히는지 여기서 확인)")
    except kw.KiwoomError as e:
        print(f"주문가능금액 조회 실패: {e}")
    if filled:
        print("→ 바로 체결됐어요 (장전 시간외 종가가 모의에서 됨). 취소할 것 없음.")
        return 0
    try:
        oo = kw.open_orders(mode)
        print("미체결 목록에 보임" if no in oo else "미체결 목록에는 안 보임")
    except kw.KiwoomError as e:
        print(f"미체결 조회 실패: {e}")
    try:
        c = kw.cancel(mode, code, no)
        print(f"✓ 취소 접수 · 취소번호 {c} (접수는 됐지만 상대 주문이 없어 안 팔림 → 자동 매매는 08:50 시초가로 나머지를 팝니다)")
        return 0
    except kw.KiwoomError as e:
        print(f"취소 실패: {e}")
    print("⚠ 취소를 못 했어요. 영웅문(모의)에서 이 주문을 직접 확인·취소해 주세요 (08:40 이 지나면 저절로 사라짐)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
