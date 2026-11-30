"""자동매매 청산 기록 정정 (손으로 판 수량·가격을 기록에 맞춘다).

앱이 체결을 잘못 알았거나(예: 취소된 목표가 주문을 체결로 셈) 영웅문에서 직접 판 몫이 있을 때,
판 몫들(수량@가격[:날짜])을 주면 그 포지션의 판 수량·금액·평균 매도가·수익률·청산일을 다시 적는다.
기본은 미리보기만 한다. --apply 를 붙여야 고치고, 고치기 전에 DB 를 data/backup/ 에 복사해 둔다.

  python -m sbt.fix_exit --find 에이디
  python -m sbt.fix_exit --id 12 --fill 50@19735:2026-10-30 --fill 236@15890:2026-11-30 --reason 직접
  python -m sbt.fix_exit --id 12 --fill ... --apply
"""

from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sqlite3
from pathlib import Path

from . import config


def parse_fill(s: str, default_date: str | None) -> tuple[int, float, str | None]:
    """'50@19735' 또는 '50@19735:2026-10-30' → (수량, 가격, 날짜)."""
    head, _, day = s.partition(":")
    q, _, p = head.partition("@")
    qty, price = int(q.replace(",", "")), float(p.replace(",", ""))
    if qty <= 0 or price <= 0:
        raise ValueError(f"수량·가격은 0보다 커야 합니다: {s}")
    if day:
        dt.date.fromisoformat(day)
    return qty, price, day or default_date


def plan(pos: dict, fills: list[tuple[int, float, str | None]], reason: str | None) -> dict:
    sold_qty = sum(q for q, _, _ in fills)
    if sold_qty != int(pos["qty"]):
        raise ValueError(f"판 수량 합 {sold_qty}주가 포지션 수량 {pos['qty']}주와 다릅니다")
    days = [d for _, _, d in fills if d]
    if not days:
        raise ValueError("청산일을 알 수 없습니다: --fill 수량@가격:YYYY-MM-DD 로 날짜를 적어 주세요")
    amount = sum(q * p for q, p, _ in fills)
    price = amount / sold_qty
    return {"status": "closed", "sold_qty": sold_qty, "sold_amount": amount, "exit_price": price,
            "ret": (amount / (float(pos["entry_price"]) * sold_qty) - 1) * 100,
            "exit_date": max(days), "exit_reason": reason or pos.get("exit_reason") or "직접"}


SHOW = ("id", "code", "name", "qty", "entry_date", "entry_price", "status", "sold_qty", "sold_amount",
        "exit_date", "exit_price", "ret", "exit_reason")


def show(r: dict) -> str:
    return " · ".join(f"{k}={r.get(k)}" for k in SHOW if k in r)


def main(argv: list[str] | None = None, db_path: Path | None = None) -> int:
    ap = argparse.ArgumentParser(description="자동매매 청산 기록 정정 (기본은 미리보기)")
    ap.add_argument("--find", help="종목 이름 일부로 포지션 찾기")
    ap.add_argument("--id", type=int, help="고칠 포지션 id")
    ap.add_argument("--fill", action="append", default=[], help="판 몫 수량@가격[:YYYY-MM-DD] (여러 번)")
    ap.add_argument("--reason", help="청산 사유 (예: 직접 · 목표). 없으면 원래 사유")
    ap.add_argument("--apply", action="store_true", help="실제로 고친다 (먼저 DB 백업)")
    a = ap.parse_args(argv)
    path = db_path or (config.DATA_DIR / "app.sqlite3")
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        if a.find:
            rows = db.execute("SELECT * FROM at_positions WHERE name LIKE ? ORDER BY id", (f"%{a.find}%",)).fetchall()
            for r in rows:
                print(show(dict(r)))
            if not rows:
                print("찾은 포지션 없음")
            return 0
        if a.id is None or not a.fill:
            ap.error("--id 와 --fill 이 필요합니다 (또는 --find)")
        row = db.execute("SELECT * FROM at_positions WHERE id = ?", (a.id,)).fetchone()
        if not row:
            print(f"id {a.id} 포지션이 없습니다")
            return 1
        pos = dict(row)
        try:
            new = plan(pos, [parse_fill(f, None) for f in a.fill], a.reason)
        except ValueError as e:
            print(f"✗ {e}")
            return 1
        print("지금:", show(pos))
        print("바꿀:", show({**pos, **new}))
        if not a.apply:
            print("미리보기만 했어요. 맞으면 같은 명령 끝에 --apply 를 붙이세요.")
            return 0
        bak = path.parent / "backup" / f"app.sqlite3.{dt.datetime.now():%Y%m%d-%H%M%S}.before-fix"
        bak.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(bak) as out:
            db.backup(out)
        now = dt.datetime.now().isoformat(timespec="seconds")
        sets = ", ".join(f"{k} = ?" for k in new)
        db.execute(f"UPDATE at_positions SET {sets}, updated_at = ? WHERE id = ?", (*new.values(), now, a.id))
        db.execute("INSERT INTO at_log (ts, text) VALUES (?, ?)",
                   (now, f"기록 정정 {pos['name']} id={a.id}: " + ", ".join(a.fill) + f" → 평균 {new['exit_price']:,.0f}원 · {new['ret']:+.2f}%"))
        db.commit()
        print(f"✓ 고쳤어요. 백업: {bak}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
