"""노는 돈 → 코스피200 ETF (자동 매매 보조, 모의투자만). 규칙은 research32.v2b_etf 와 같다.

- 신호: 어제 코스피 종가 > 어제까지 N일(기본 100) 평균이면 '켜짐', 아니면 '꺼짐'.
  지수 데이터가 어제 것까지 없으면(늦음·없음) '모름' → 새로 사지 않고 들고 있는 것은 그대로 (기록만).
- 08:30~08:40 장전 시간외 종가(전날 종가로 체결)로 v2b 매수에 모자란 만큼(+2%) 판다. 신호가 꺼진 날은 전부.
  거절되거나 덜 팔리면 08:50 에 나머지를 시장가(장 시작 동시호가 → 시초가)로 판다.
  ETF 매도가 끝나기 전에는 돈이 모자란 v2b 매수를 '기다림'으로 두고, 체결이 확인되면 그때 주문한다 (09:25 까지).
- 켜진 날 15:10~15:19: 주문가능금액 − 남길 현금 − 오늘 v2b 미체결 주문 금액 만큼 ETF 를 산다 (정수 주).
- ETF 는 at_positions 가 아니라 at_etf(주문·체결 기록) + 상태(etf_hold: 수량·평균가)로 따로 둔다. 목표·손절·기간 규칙 없음.
- 원칙은 자동 매매와 같다: 결과 모르는 주문은 절대 다시 내지 않는다 (체결 내역·잔고로 확인, 그동안 ETF 주문은 더 내지 않음).
  영웅문에서 직접 사고판 것은 (ETF 주문이 걸려 있지 않을 때) 키움 잔고 수량에 맞춘다.
"""
from __future__ import annotations

import datetime as dt
import math
import time

from .broker.kiwoom import KiwoomUncertain

# 규칙 A (research32 idle-exit, _state "ma100_40"): 어제 종가가 entry_ma 일선과 exit_ma 일선 둘 다 위면 사고(ON),
# exit_ma 일선 아래로 내려오면 판다(OFF). 그 사이는 이전 상태 유지 — 이전 상태는 지수 이력 전체를 굴려 매번 다시 계산한다.
ETF_DEFAULTS = {"enabled": False, "code": "069500", "name": "KODEX 200", "entry_ma": 100, "exit_ma": 40, "keep_cash_pct": 1.0,
                "min_order": 500_000,  # 남는 현금 매수가 이보다 작으면 그날은 건너뜀 (자잘한 매일 매매 막기)
                "sell_mode": "pre_close"}  # pre_close: 장전 시간외 종가 먼저 · open_then_buy: 시초가 매도 뒤 v2b 매수
PRE_FROM, PRE_UNTIL, PRE_END = dt.time(8, 30, 30), dt.time(8, 39, 30), dt.time(8, 40, 30)  # 장전 시간외 종가 08:30~08:40
WAIT_UNTIL = dt.time(9, 25)  # 돈이 모자란 v2b 매수가 ETF 매도 체결을 기다리는 마지막 시각
BUY_FROM, BUY_UNTIL = dt.time(15, 10), dt.time(15, 19)  # 켜진 날 남는 현금으로 사는 때 (기간만료·마감 동시호가와 안 겹치게)
SELL_MARGIN = 1.02  # 모자란 돈보다 2% 더 판다 (시초가가 전날 종가보다 낮을 수 있어서)
LIMIT_UP = 1.005  # 매수 지정가 = 현재가 +0.5% (바로 체결되는 지정가, 남는 현금 계산이 확실하게)
ETF_FEE = 0.00015  # 실제 계좌 수수료 (ETF 는 거래세 없음)
PENDING = ("sending", "sent", "unknown")
SIG_TTL = 60  # 초: 신호 계산을 다시 하는 간격


def etf_norm(stored: dict | None) -> dict:
    """저장된 ETF 설정 + 기본값. 예전 'ma' 는 entry_ma 로 옮긴다."""
    d = dict(stored or {})
    if "ma" in d:
        d.setdefault("entry_ma", d["ma"])
        d.pop("ma")
    return {**ETF_DEFAULTS, **{k: v for k, v in d.items() if k in ETF_DEFAULTS}}


def hysteresis_state(s, entry_ma: int, exit_ma: int) -> tuple[bool, float, float, float]:
    """지수 종가 이력(마지막 = 어제) → (오늘 ETF 상태, 어제 종가, entry_ma 평균, exit_ma 평균).
    research32._state(rule="ma100_40_hi") 와 같은 방식으로 처음부터 끝까지 굴린다 — 저장한 상태에 기대지 않아 재시작·끊김에 안전."""
    import numpy as np

    kv = s.to_numpy(dtype=float)
    m_in = s.rolling(entry_ma).mean().to_numpy()
    m_out = s.rolling(exit_ma).mean().to_numpy()
    w = False
    for j in range(len(kv)):
        if np.isnan(m_in[j]):
            continue
        c = kv[j]
        if not w and c > m_in[j] and c > m_out[j]:
            w = True
        elif w and c < max(m_in[j], m_out[j]):  # 두 선 중 높은 쪽 아래면 판다 (정배열 = 40일선, 역배열 = 100일선)
            w = False
    return w, float(kv[-1]), float(m_in[-1]), float(m_out[-1])


class EtfMixin:
    """Auto 에 섞어 쓴다 (self._q · self._x · self._state · self.kw · self.log ... 를 같이 쓴다)."""

    index_loader = None  # 시험용: key → pd.Series (없으면 sbt.data.indices.load)

    def _etf_init(self) -> None:
        self._x("""CREATE TABLE IF NOT EXISTS at_etf (
            id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, code TEXT NOT NULL,
            side TEXT NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL,
            qty INTEGER NOT NULL, filled INTEGER NOT NULL DEFAULT 0, amount REAL NOT NULL DEFAULT 0,
            limit_price REAL, pnl REAL, cost_basis REAL, order_no TEXT, status TEXT NOT NULL,
            base_qty INTEGER, cash_before REAL, msg TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
        have = {r["name"] for r in self._q("PRAGMA table_info(at_equity)")}
        if "etf" not in have:  # 장 마감 ETF 평가액 (하루 손실 한도에서 ETF 손익을 뺄 때 기준)
            self._x("ALTER TABLE at_equity ADD COLUMN etf REAL")
        self._etf_sig: tuple | None = None
        self._etf_odd = 0

    # ------------------------------------------------------------ 설정 · 상태
    def etf_conf(self, s: dict | None = None) -> dict:
        s = s if s is not None else self.settings()
        return etf_norm(s.get("etf"))

    @staticmethod
    def etf_check(conf: dict) -> dict:
        conf = dict(conf)
        if conf.get("ma") is not None:  # 예전 이름 (저장된 설정에는 없음 → 들어왔다면 지금 보낸 값)
            conf["entry_ma"] = conf.pop("ma")
        c = {**ETF_DEFAULTS, **{k: v for k, v in conf.items() if k in ETF_DEFAULTS and v is not None}}
        c["enabled"] = bool(c["enabled"])
        c["code"] = str(c["code"]).strip()
        if not (len(c["code"]) == 6 and c["code"].isalnum()):
            raise ValueError("ETF 종목코드는 6자리")
        c["entry_ma"], c["exit_ma"] = int(c["entry_ma"]), int(c["exit_ma"])
        if not 20 <= c["entry_ma"] <= 250:
            raise ValueError("사는 이동평균은 20~250일")
        if not 5 <= c["exit_ma"] <= c["entry_ma"]:
            raise ValueError("파는 이동평균은 5일 이상, 사는 이동평균 이하")
        c["keep_cash_pct"] = float(c["keep_cash_pct"])
        if not 0 <= c["keep_cash_pct"] <= 10:
            raise ValueError("남길 현금은 계좌의 0~10%")
        c["min_order"] = float(c["min_order"])
        if not 0 <= c["min_order"] <= 100_000_000:
            raise ValueError("ETF 최소 주문 금액은 0~1억 원")
        if c["sell_mode"] not in ("pre_close", "open_then_buy"):
            raise ValueError("아침 매도 방식은 pre_close 또는 open_then_buy")
        c["name"] = str(c.get("name") or c["code"])[:30]
        return c

    def _etf_hold(self) -> dict:
        h = self._state().get("etf_hold") or {}
        return {"qty": int(h.get("qty") or 0), "avg": float(h.get("avg") or 0), "code": h.get("code")}

    def _etf_set_hold(self, qty: int, avg: float, code: str) -> None:
        self._set_state(etf_hold={"qty": max(0, int(qty)), "avg": round(float(avg), 4) if qty > 0 else 0.0, "code": code})

    # 기준값(etf_base): ETF 를 켤 때(또는 기록이 없을 때) 이미 키움에 있던 그 종목 수량 = 개인 보유분.
    # 앱 몫 = 앱이 산 수량(etf_hold) 이고, 팔 때는 늘 min(앱 몫, 잔고 − 기준값) 을 넘지 않는다. 개인 보유분은 팔지도 가져오지도 않는다.
    def _etf_base_rec(self) -> dict | None:
        return self._state().get("etf_base")

    def etf_base(self, conf: dict | None = None) -> int | None:
        conf = conf or self.etf_conf()
        b = self._etf_base_rec()
        return int(b.get("qty") or 0) if b and b.get("code") == conf["code"] else None

    def _etf_set_base(self, now: dt.datetime, qty: int, code: str) -> None:
        self._set_state(etf_base={"qty": max(0, int(qty)), "code": code, "at": now.isoformat(timespec="seconds")})

    def _etf_ensure_base(self, now: dt.datetime, mode: str, conf: dict) -> int | None:
        """기준값이 없으면 지금 잔고로 적는다 (앱 몫은 빼고). 잔고를 못 읽으면 None (그동안 ETF 주문은 내지 않는다)."""
        b = self.etf_base(conf)
        if b is not None:
            return b
        bal = self._etf_bal(now, mode, conf)[0]
        if bal is None:
            return None
        base = max(0, bal - self._etf_hold()["qty"])
        self._etf_set_base(now, base, conf["code"])
        if base:
            self.log(now, f"ETF 기준값: 원래 들고 있던 {conf['name']} {base}주는 개인 보유로 보고 건드리지 않습니다 (앱이 산 것만 사고팜)")
        return base

    def etf_reset_base(self, now: dt.datetime) -> None:
        """ETF 를 켤 때: 앱 몫이 없고 걸린 주문도 없으면 기준값을 다시 적는다 (지금 잔고 = 개인 보유분)."""
        if self._etf_hold()["qty"] > 0 or self._etf_pending():
            return
        self._set_state(etf_base=None)
        try:
            self._etf_ensure_base(now, self.settings()["account"], self.etf_conf())
        except Exception:  # noqa: BLE001 — 못 읽으면 다음 확인 때 적는다
            pass

    def _etf_mine(self, now: dt.datetime, mode: str, conf: dict) -> int | None:
        """지금 팔아도 되는 앱 몫: min(앱이 산 수량, 잔고 − 기준값). 판단 못 하면 None."""
        base = self._etf_ensure_base(now, mode, conf)
        bal = self._etf_bal(now, mode, conf)[0]
        if base is None or bal is None:
            return None
        return max(0, min(self._etf_hold()["qty"], bal - base))

    def _etf_rows(self, where: str = "1", args=()) -> list[dict]:
        return self._q(f"SELECT * FROM at_etf WHERE {where} ORDER BY id", args)

    def _etf_pending(self) -> list[dict]:
        return self._etf_rows("status IN ('sending', 'sent', 'unknown')")

    def _etf_relevant(self, conf: dict) -> bool:
        """ETF 를 챙겨야 하는지 (켜져 있거나, 들고 있거나, 주문이 걸려 있음) — 꺼져 있어도 들고 있으면 기록은 맞춘다."""
        return bool(conf["enabled"] or self._etf_hold()["qty"] > 0 or self._etf_pending())

    # ------------------------------------------------------------ 신호
    def etf_signal(self, today: dt.date, conf: dict | None = None) -> dict:
        """오늘 쓸 신호: 어제(직전 거래일) 코스피 종가 vs 어제까지 N일 평균. on=None 이면 모름(데이터 늦음·없음)."""
        conf = conf or self.etf_conf()
        ma, xma = int(conf["entry_ma"]), int(conf["exit_ma"])
        key = (today, ma, xma)
        if self._etf_sig and self._etf_sig[0] == key and time.monotonic() - self._etf_sig[1] < SIG_TTL:
            return self._etf_sig[2]
        from .autotrade import is_trading_day

        prev = today - dt.timedelta(days=1)
        while not is_trading_day(prev):
            prev -= dt.timedelta(days=1)
        out = {"on": None, "basis": prev.isoformat(), "ma_days": ma, "exit_days": xma}
        try:
            if self.index_loader is not None:
                s = self.index_loader("KOSPI")
            else:
                from .data import indices

                s = indices.load("KOSPI")
        except Exception as e:  # noqa: BLE001
            s, out["why"] = None, f"코스피 지수를 못 읽음: {e}"[:120]
        if s is not None and len(s):
            import pandas as pd

            s = s[s.index <= pd.Timestamp(prev)]
            last = s.index[-1].date() if len(s) else None
            out["last"] = last.isoformat() if last else None
            if last is None or last < prev:
                out["why"] = (f"코스피 지수 데이터가 늦음 (마지막 {last.month}/{last.day}, 필요 {prev.month}/{prev.day})"
                              if last else "코스피 지수 데이터가 없음")
            elif len(s) < ma:
                out["why"] = f"코스피 지수 데이터가 {ma}일보다 짧음"
            else:
                on, close, avg, xavg = hysteresis_state(s, ma, xma)
                out.update(on=on, close=round(close, 2), ma=round(avg, 2), gap=round((close / avg - 1) * 100, 2),
                           ma_exit=round(xavg, 2), gap_exit=round((close / xavg - 1) * 100, 2),
                           # 지금 상태가 '두 선 사이라서 이전 상태를 유지'한 것인지 (화면 설명용)
                           kept=bool(not on and min(avg, xavg) <= close <= max(avg, xavg)))  # 한 선 위·높은 선 아래라 쉬는 중 (규칙 A2)
        elif "why" not in out:
            out["why"] = "코스피 지수 데이터가 없음"
        self._etf_sig = (key, time.monotonic(), out)
        return out

    # ------------------------------------------------------------ 잔고 · 가격
    def _etf_bal(self, now: dt.datetime, mode: str, conf: dict) -> tuple[int | None, float | None, float | None]:
        """(키움 잔고의 ETF 수량 − 같은 종목 v2b 몫, 현재가, 평균가). 못 읽으면 (None, None, None)."""
        try:
            h = self._held(now, mode).get(conf["code"]) or {}
        except Exception as e:  # noqa: BLE001
            if self._once(now, f"etfbal:{str(e)[:40]}"):
                self.log(now, f"⚠ ETF 잔고 확인 실패: {e}")
            return None, None, None
        mine = sum(max(0, p["qty"] - p["sold_qty"]) for p in self.positions("active") if p["code"] == conf["code"])
        return max(0, int(h.get("qty") or 0) - mine), (float(h["price"]) if h.get("price") else None), \
            (float(h["avg_price"]) if h.get("avg_price") else None)

    def _etf_price(self, now: dt.datetime, mode: str, conf: dict) -> float | None:
        try:
            v = self.kw.quotes(mode, [conf["code"]]).get(conf["code"])
        except Exception:  # noqa: BLE001
            v = None
        if not v:
            v = self._etf_bal(now, mode, conf)[1]
        return float(v) if v else None

    # ------------------------------------------------------------ 주문
    def _etf_order(self, now: dt.datetime, mode: str, conf: dict, side: str, qty: int, kind: str, reason: str,
                   price: int | None = None, cash_before: float | None = None) -> tuple[str, str]:
        """ETF 주문 하나. 보내기 전에 'sending'으로 적어 둔다 (보내는 중에 멈춰도 다시 내지 않음).
        반환 (상태, 오류 문구): sent · unknown(결과 모름 — 다시 내지 않음) · failed(거절)."""
        code = conf["code"]
        base = self._qty(now, mode, code, fresh=True)
        ts = self._ts(now)
        rid = self._x("""INSERT INTO at_etf (date, code, side, kind, reason, qty, limit_price, status, base_qty, cash_before,
                         created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (now.date().isoformat(), code, side, kind, reason, int(qty), price, "sending", base, cash_before, ts, ts))
        label = {"pre_close": "장전 시간외 종가", "market": "시장가", "limit": f"지정가 {price:,}" if price else "지정가"}[kind]
        what = f"ETF {'매수' if side == 'buy' else '매도'} {conf['name']} {qty}주 ({label} · {reason})"
        try:
            if kind == "pre_close":
                no = self._send(now, self.kw.sell_preclose, mode, code, qty)
            elif kind == "market":
                no = self._send(now, self.kw.sell_market, mode, code, qty)
            else:
                no = self._send(now, self.kw.buy_limit, mode, code, qty, price)
        except KiwoomUncertain as e:
            self._upd("at_etf", rid, now, status="unknown", msg=f"주문 결과 모름: {e}"[:200])
            self.log(now, f"⚠ {what} 결과 모름: {e} — 다시 내지 않고 체결 내역·잔고로 확인합니다 (그동안 ETF 주문은 더 내지 않음)")
            self.notify("⚠ ETF 주문 결과 확인 중", f"{what}\n키움 응답이 없어 다시 내지 않고 체결 내역으로 확인합니다")
            return "unknown", str(e)
        except Exception as e:  # noqa: BLE001
            self._upd("at_etf", rid, now, status="failed", msg=str(e)[:200])
            self.log(now, f"{what} 실패: {e}")
            return "failed", str(e)
        self._upd("at_etf", rid, now, status="sent", order_no=no)
        self.log(now, f"{what} · 주문번호 {no}")
        return "sent", ""

    def _etf_apply(self, now: dt.datetime, r: dict, d: int, amount: float) -> None:
        """체결 d주(금액 amount)를 보유 기록에 반영. 매도는 평균가 기준 손익(수수료 전)을 그 주문에 더한다."""
        h = self._etf_hold()
        if d <= 0:
            return
        if r["side"] == "buy":
            q = h["qty"] + d
            self._etf_set_hold(q, (h["qty"] * h["avg"] + amount) / q, r["code"])
            self._upd("at_etf", r["id"], now, filled=r["filled"] + d, amount=r["amount"] + amount)
        else:
            avg = h["avg"] or (amount / d)
            self._etf_set_hold(h["qty"] - d, avg, r["code"])
            self._upd("at_etf", r["id"], now, filled=r["filled"] + d, amount=r["amount"] + amount,
                      pnl=(r["pnl"] or 0) + amount - d * avg, cost_basis=(r["cost_basis"] or 0) + d * avg)

    def _etf_sync(self, now: dt.datetime, mode: str, ex: dict | None = None, decisive: bool = False) -> None:
        """걸린 ETF 주문의 체결 반영. 끝난 주문은 done/nofill. decisive(마감 뒤)면 체결 내역에 없는 것은 잔고 기준값으로 판정."""
        rows = self._etf_pending()
        if not rows:
            return
        today = now.date().isoformat()
        if ex is not None:
            exr, ex_ok = ex, True
        else:
            try:  # 체결 내역을 '정상으로 읽었는지'가 판정에 필요하다 (못 읽음 ≠ 체결 없음)
                exr, ex_ok = self.kw.executions(mode), True
                self._exc = (now, mode, exr)
            except Exception:  # noqa: BLE001
                exr, ex_ok = {}, False
        known = self._known_orders(today) | {r["order_no"] for r in self._etf_rows("order_no IS NOT NULL")}
        seen = None
        for r in rows:
            if r["status"] in ("unknown", "sending") and r["date"] == today and ex_ok:
                if seen is None:
                    seen = self._seen(mode, exr, now)
                no = self._match(seen, r["code"], r["side"], r["qty"], known)
                if no:
                    known.add(no)
                    self._upd("at_etf", r["id"], now, status="sent", order_no=no, msg="체결 내역에서 주문 확인")
                    self.log(now, f"ETF 주문 확인 · 주문번호 {no} (결과 모르던 주문)")
                    r = self._etf_rows("id = ?", (r["id"],))[0]
            e = self._ex_for(exr, r["order_no"], r["code"], r["side"]) if r["order_no"] and ex_ok else None
            if e and int(e["qty"]) > r["filled"]:
                total = int(e["qty"]) * float(e["price"])
                self._etf_apply(now, r, int(e["qty"]) - r["filled"], total - r["amount"])
                r = self._etf_rows("id = ?", (r["id"],))[0]
            closed = r["date"] < today or decisive  # 장이 끝남 → 남은 주문은 모두 사라졌다
            pre_over = r["kind"] == "pre_close" and now.time() >= PRE_END
            if e and e["left"] == 0 and r["filled"] > 0:
                self._etf_done(now, r)
            elif (closed or pre_over) and r["status"] == "sent" and ex_ok:
                self._etf_done(now, r)  # 장(또는 장전 시간외)이 끝났고 체결 내역에 이만큼 → 나머지는 사라짐
            elif closed:
                self._etf_by_balance(now, mode, r)
            elif pre_over and r["status"] in ("unknown", "sending"):
                # 장전 시간외의 결과 모르는 주문: 체결 내역을 정상으로 읽었고 미체결 조회에도 없을 때만 잔고로 판정한다.
                # 아니면 '확인 필요'로 두고 그날 ETF 주문은 더 내지 않는다 (마감 뒤 잔고로 다시 판정)
                live = self._live_orders(mode, now) if ex_ok else None
                if ex_ok and live is not None:
                    self._etf_by_balance(now, mode, r)
                elif self._warn(now, f"etfcheck:{r['id']}"):
                    self.log(now, f"⚠ 확인 필요 · 장전 시간외 ETF 매도(#{r['id']}) 결과를 확인하지 못했습니다 "
                                  "(체결·미체결 조회가 안 됨) — 오늘은 ETF 를 더 팔지 않고, v2b 는 현금이 되는 만큼만 삽니다")
                    self.notify("⚠ 확인 필요 · ETF 장전 매도", "결과를 확인하지 못해 오늘은 ETF 를 더 팔지 않습니다. 키움 앱에서 체결 여부를 확인하세요")

    def _etf_done(self, now: dt.datetime, r: dict) -> None:
        st = "done" if r["filled"] > 0 else "nofill"
        self._upd("at_etf", r["id"], now, status=st)
        side = "매수" if r["side"] == "buy" else "매도"
        if r["filled"]:
            px = r["amount"] / r["filled"]
            pnl = f" · 손익 {r['pnl']:+,.0f}원" if r["side"] == "sell" and r["pnl"] is not None else ""
            self.log(now, f"ETF {side} 체결 {r['filled']}/{r['qty']}주 · 평균 {px:,.0f}원{pnl}")
        else:
            self.log(now, f"ETF {side} 주문 미체결 ({r['qty']}주, {r['kind']})")

    def _etf_by_balance(self, now: dt.datetime, mode: str, r: dict) -> None:
        """체결 내역으로 판정 못 한 끝난 주문: 주문 전 잔고(기준값)와 지금 잔고 차이로 판정. 판단 못 하면 그대로 둔다 (다시 내지 않음)."""
        held = self._qty(now, mode, r["code"])
        if held is None or r["base_qty"] is None:
            if self._warn(now, f"etfcheck:{r['id']}"):
                self.log(now, f"⚠ 확인 필요 · ETF 주문(#{r['id']}) 결과를 판단하지 못했습니다 — 키움 앱에서 확인하세요 (ETF 주문은 더 내지 않음)")
                self.notify("⚠ 확인 필요 · ETF 주문", "결과를 판단하지 못했습니다. 키움 앱에서 체결 여부를 확인하세요")
            return
        moved = (int(r["base_qty"]) - held) if r["side"] == "sell" else (held - int(r["base_qty"]))
        d = max(0, min(int(r["qty"]), moved) - r["filled"])
        if d:
            price = self._etf_price(now, mode, {"code": r["code"]}) or (r["limit_price"] or 0)
            self._etf_apply(now, r, d, d * price)
            r = self._etf_rows("id = ?", (r["id"],))[0]
            self._upd("at_etf", r["id"], now, msg=f"체결 내역 없이 잔고로 확인 ({price:,.0f}원 추정)")
            self.log(now, f"ETF 주문(#{r['id']}) 체결 내역엔 없지만 잔고가 {d}주 움직여 그만큼 반영 ({price:,.0f}원 추정)")
        self._etf_done(now, self._etf_rows("id = ?", (r["id"],))[0])

    # ------------------------------------------------------------ 잔고 맞추기 (영웅문에서 직접 사고판 것)
    def _etf_reconcile(self, now: dt.datetime, mode: str, force: bool = False) -> None:
        """키움 잔고 = 기준값(개인 보유) + 앱 몫 이어야 한다. 다르면 (두 번 연속 보일 때, force 면 바로)
        · 늘었음: 영웅문에서 직접 산 것 → 알리기만 하고 개인 보유(기준값)에 더한다 (앱 몫으로 가져오지 않음)
        · 줄었음: 영웅문에서 직접 판 것 → 앱 몫부터 줄인다 (보수적: 앱이 나중에 개인 보유분까지 팔 일이 없게), 남으면 기준값에서."""
        conf = self.etf_conf()
        if not self._etf_relevant(conf) or self._etf_pending():
            self._etf_odd = 0
            return
        h = self._etf_hold()
        base = self._etf_ensure_base(now, mode, conf)
        bal, price, _ = self._etf_bal(now, mode, conf)
        if bal is None or base is None or bal == base + h["qty"]:
            self._etf_odd = 0
            return
        self._etf_odd += 1
        if self._etf_odd < 2 and not force:
            return  # 잔고 반영이 늦을 수 있어 두 번 연속 보일 때만
        self._etf_odd = 0
        diff, ts, today = bal - base - h["qty"], self._ts(now), now.date().isoformat()
        if diff > 0:
            self._etf_set_base(now, base + diff, conf["code"])
            self.log(now, f"⚠ {conf['name']} 키움 잔고가 {diff}주 늘었습니다 (영웅문에서 직접 산 것으로 봄) — 개인 보유로 보고 "
                          f"건드리지 않습니다 (개인 {base + diff}주 · 앱 {h['qty']}주)")
            if self._warn(now, "etf_extra"):
                self.notify(f"⚠ {conf['name']} 직접 매수로 보임", f"{diff}주는 개인 보유로 보고 자동 매매가 팔지 않습니다")
            return
        n = -diff
        app = min(n, h["qty"])
        rest = n - app
        if app:
            ex = self._ex_cached(now, mode)
            known = self._known_orders(today) | {r["order_no"] for r in self._etf_rows("order_no IS NOT NULL")}
            sells = [e for no, e in ex.items() if no not in known and e.get("code") == conf["code"]
                     and e.get("side") == "sell" and e.get("kind") == "order" and e.get("qty")]
            px = (sum(e["qty"] * e["price"] for e in sells) / sum(e["qty"] for e in sells)) if sells else (price or self._etf_price(now, mode, conf) or h["avg"])
            cb = app * h["avg"]
            self._x("""INSERT INTO at_etf (date, code, side, kind, reason, qty, filled, amount, pnl, cost_basis, status, msg,
                       created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (today, conf["code"], "sell", "manual", "키움에서 직접", app, app, app * px, app * px - cb, cb, "done",
                     "" if sells else "가격은 현재가로 추정", ts, ts))
            self._etf_set_hold(h["qty"] - app, h["avg"], conf["code"])
        if rest:
            self._etf_set_base(now, base - rest, conf["code"])
        self.log(now, f"ETF 수량을 키움 잔고에 맞춤: 키움 {bal}주 · 영웅문에서 직접 {n}주 판 것으로 봄 → 앱 몫 {h['qty']}→{h['qty'] - app}주"
                      + (f" · 개인 보유 {base}→{base - rest}주" if rest else "") + " (경고 아님)")

    # ------------------------------------------------------------ 아침: v2b 매수 자금
    def _buy_plans(self, today: str, with_proposed: bool = False) -> list[dict]:
        """오늘 주문할 v2b 후보 (켜진 전략, 전략 순서·후보 순서). with_proposed: 아직 승인 대기인 것도 (08:30 자금 계산용)."""
        ss = self.settings()["strategies"]
        order = {x["id"]: k for k, x in enumerate(ss)}
        on = {x["id"] for x in ss if x.get("enabled", True)}
        plans = self.live_plans(today)
        if with_proposed:
            plans += [p for p in self.plans(today) if p["status"] == "proposed"]
        plans = [p for p in plans if (p["strategy_id"] or next(iter(order), None)) in on or not order]
        plans.sort(key=lambda p: (order.get(p["strategy_id"], 0), p["trade_date"], p["rank"]))
        return plans

    def _v2b_need(self, today: str, with_proposed: bool = False) -> float:
        s = self.settings()
        if not s["enabled"] or (self._state().get("halted") or "9999") <= today:
            return 0.0
        cap = float(s.get("order_cap") or 0)
        need = 0.0
        for p in self._buy_plans(today, with_proposed):
            x = p["qty"] * p["limit_price"] * 1.001
            if not (cap and x > cap * 1.06):
                need += x
        return need

    def _etf_morning(self, now: dt.datetime, mode: str, stage: str) -> bool:
        """stage 'pre'(08:30 장전 시간외 종가) · 'buy'(08:50 시초가). 반환: v2b 매수가 ETF 매도 체결을 기다려야 하는지."""
        conf = self.etf_conf()
        if not conf["enabled"]:
            return False
        today = now.date().isoformat()
        self._etf_sync(now, mode)
        pend = self._etf_pending()
        if pend:  # 결과 모르는(또는 아직 걸린) ETF 주문이 있으면 새로 내지 않는다
            if stage != "buy":
                return False
            # 끝난 장전 시간외의 결과 모르는 주문은 판 돈이 들어올 근거가 없다 → 기다리지 않고 v2b 는 현금 되는 만큼만
            live = [r for r in pend if r["side"] == "sell" and r["date"] == today
                    and not (r["kind"] == "pre_close" and r["status"] in ("unknown", "sending") and now.time() >= PRE_END)]
            return bool(live)
        bal, price, _ = self._etf_bal(now, mode, conf)
        if bal is None:
            return False
        self._etf_reconcile(now, mode, force=True)  # 밤사이 영웅문에서 직접 사고판 것
        qty = self._etf_mine(now, mode, conf) or 0  # 앱이 산 몫만 (원래 들고 있던 개인 보유분은 팔지 않음)
        if qty <= 0:
            return False
        sig = self.etf_signal(now.date(), conf)
        cash = None
        if sig["on"] is False:
            n, reason = qty, f"신호 꺼짐 (코스피 {conf['exit_ma']}일선 아래)"
        else:
            need = self._v2b_need(today)  # 승인된 것만 (08:45 까지 더 승인되면 08:50 시초가 매도가 처리)
            if need <= 0:
                return False
            cash = float(self.kw.cash(mode).get("orderable") or 0)
            short = need - cash
            if short <= 0:
                return False
            sold = [r for r in self._etf_rows("date = ? AND side = 'sell' AND status = 'done' AND kind != 'manual'", (today,))]
            if sold and stage == "buy":
                got = sum(r["amount"] for r in sold)
                before = min(r["cash_before"] for r in sold if r["cash_before"] is not None) if any(
                    r["cash_before"] is not None for r in sold) else None
                if before is not None and cash < before + got * 0.5:
                    # ⚠ 키움 모의 확인 필요: 판 돈이 주문가능금액에 바로 안 잡히면 더 팔아도 소용없다 → 더 팔지 않고 되는 만큼만 산다
                    self.log(now, f"⚠ ETF 판 돈({got / 1e4:,.0f}만)이 아직 주문가능금액에 안 잡힘 "
                                  f"(판 뒤 {cash / 1e4:,.0f}만) — 더 팔지 않고 되는 만큼만 v2b 를 삽니다")
                    return False
            px = price or self._etf_price(now, mode, conf)
            if not px:
                self.log(now, "⚠ ETF 가격을 몰라 v2b 자금용 매도를 못 했습니다")
                return False
            # v2b 가 먼저: 모자란 돈이 작아도(최소 주문 금액 미만이어도) 필요한 만큼은 판다 · 1주 단위 올림
            n = min(qty, max(1, math.ceil(short * SELL_MARGIN / px)))
            reason = f"v2b 매수 자금 {short / 1e4:,.0f}만 부족"
        kind = "pre_close" if stage == "pre" else "market"
        st, err = self._etf_order(now, mode, conf, "sell", n, kind, reason, cash_before=cash)
        if stage == "pre" and st == "failed":
            self.log(now, f"장전 시간외 종가 매도가 안 됨 ({err[:80]}) → 08:50 시초가 매도로 바꿉니다")
            self._set_state(etf_fallback=today)
        return st in ("sent", "unknown")

    def _etf_wait_done(self, now: dt.datetime) -> bool:
        """오늘 ETF 매도가 다 끝났는지 (체결 확인 · 미체결 · 실패) — v2b 매수를 이어서 내도 되는지."""
        today = now.date().isoformat()
        return not any(r["side"] == "sell" and r["date"] == today for r in self._etf_pending())

    # ------------------------------------------------------------ 장중: 꺼진 날 남은 것 팔기
    def _etf_off_sell(self, now: dt.datetime, mode: str) -> None:
        conf = self.etf_conf()
        if not conf["enabled"] or self._etf_pending():
            return
        today = now.date().isoformat()
        if len(self._etf_rows("date = ? AND side = 'sell' AND status = 'failed'", (today,))) >= 3:
            return  # 계속 거절되면 그만 (기록 보고 직접)
        if self.etf_signal(now.date(), conf)["on"] is not False:
            return
        qty = self._etf_mine(now, mode, conf) or 0
        if qty > 0 and self._once(now, "etf_off", 60):
            self._etf_order(now, mode, conf, "sell", qty, "market", f"신호 꺼짐 (코스피 {conf['exit_ma']}일선 아래) · 남은 수량")

    def _etf_emergency_sell(self, now: dt.datetime, mode: str) -> None:
        """비상 정지(sell_etf): 앱 몫 ETF 시장가 매도. 걸린·결과 모르는 ETF 주문이 있으면 내지 않는다."""
        conf = self.etf_conf()
        if self._etf_pending():
            self.log(now, "비상 정지: 걸린(또는 결과 모르는) ETF 주문이 있어 ETF 는 팔지 않았습니다")
            return
        qty = self._etf_mine(now, mode, conf) or 0
        if qty > 0:
            self._etf_order(now, mode, conf, "sell", qty, "market", "비상 정지")

    # ------------------------------------------------------------ 오후: 남는 현금으로 사기
    def _v2b_committed(self, now: dt.datetime, mode: str) -> float:
        """오늘 아직 체결 안 된 v2b 매수 주문에 묶일 돈 (지정가 기준, 넉넉히)."""
        ex = self._ex_cached(now, mode)
        tot = 0.0
        for p in self._q("SELECT * FROM at_plans WHERE status IN ('ordered', 'partial', 'unknown', 'approved')"):
            if p["status"] == "approved" and p["trade_date"] > now.date().isoformat():
                continue
            e = self._ex_for(ex, p["order_no"], p["code"], "buy") if p["order_no"] else None
            left = int(e["left"]) if e else int(p["qty"])
            tot += left * p["limit_price"] * 1.001
        return tot

    def _etf_afternoon(self, now: dt.datetime, mode: str) -> None:
        s, conf = self.settings(), self.etf_conf()
        if not conf["enabled"] or not s["enabled"]:
            return
        self._etf_sync(now, mode)
        if self._etf_pending():
            self.log(now, "ETF 주문 결과를 확인하는 중이라 오늘은 ETF 를 더 사지 않습니다")
            return
        sig = self.etf_signal(now.date(), conf)
        if sig["on"] is not None and self._etf_ensure_base(now, mode, conf) is None:
            raise RuntimeError("ETF 기준값(원래 들고 있던 수량)을 못 적음 · 잔고를 못 읽어 잠시 뒤 다시")
        if sig["on"] is None:
            self.log(now, f"⚠ {sig.get('why') or '신호 모름'} → ETF 를 새로 사지 않습니다 (들고 있는 것은 그대로)")
            return
        if not sig["on"]:
            return
        cash = float(self.kw.cash(mode).get("orderable") or 0)
        assets = self._balance(now, mode).get("assets")
        keep = float(assets or cash) * float(conf["keep_cash_pct"]) / 100
        committed = self._v2b_committed(now, mode)
        budget = cash - keep - committed
        price = self._etf_price(now, mode, conf)
        if not price:
            raise RuntimeError("ETF 현재가를 못 읽음 · 잠시 뒤 다시")
        limit = self.kw.round_tick(price * LIMIT_UP, up=True)
        qty = int(max(0.0, budget) // (limit * (1 + ETF_FEE)))
        if qty >= 1 and qty * limit < float(conf["min_order"]):
            self.log(now, f"ETF 남는 현금 매수 건너뜀: {qty}주 · {qty * limit / 1e4:,.0f}만 < 최소 주문 {float(conf['min_order']) / 1e4:,.0f}만")
            return
        if qty < 1:
            self.log(now, f"ETF 살 남는 현금 없음 (주문가능 {cash / 1e4:,.0f}만 − 남길 {keep / 1e4:,.0f}만 − v2b 주문 {committed / 1e4:,.0f}만)")
            return
        self._etf_order(now, mode, conf, "buy", qty, "limit",
                        f"신호 켜짐 · 남는 현금 {budget / 1e4:,.0f}만", price=limit, cash_before=cash)

    def _etf_finish(self, now: dt.datetime, mode: str) -> None:
        """마감 뒤: 마지막 체결 반영(체결 내역에 없으면 잔고 기준값으로) → 잔고 수량에 맞춤."""
        if not self._etf_relevant(self.etf_conf()):
            return
        try:
            ex = self.kw.executions(mode)
        except Exception:  # noqa: BLE001
            ex = None
        if self._etf_pending():
            self._etf_sync(now, mode, ex=ex if ex is not None else {}, decisive=True)
        # 마감 직후는 잔고 반영이 늦을 수 있다 → 두 번 연속 보일 때만 맞춘다 (force 아님)
        self._etf_reconcile(now, mode)

    # ------------------------------------------------------------ 하루 손실 한도용
    def _etf_value(self, now: dt.datetime, mode: str, fallback: bool = False) -> float | None:
        """앱 몫 ETF 평가액. fallback: 현재가를 못 읽으면 마지막 가격 → 평균가 (마감 기록용). 그래도 없으면 None."""
        conf = self.etf_conf()
        mine = self._etf_mine(now, mode, conf)
        if mine is None:
            return None
        price = None
        if mine:
            price = self._etf_bal(now, mode, conf)[1] or self._etf_price(now, mode, conf)
            if price:
                self._set_state(etf_px=float(price))  # 화면용 마지막 가격 (서버를 다시 켜도 평가액을 보여 줌)
            elif fallback:
                price = float(self._state().get("etf_px") or 0) or self._etf_hold()["avg"] or None
            if not price:
                return None
        return float(mine * (price or 0))

    def _etf_pnl_today(self, now: dt.datetime, mode: str, today: str) -> float | None:
        """오늘 ETF 평가 손익 = 지금 평가액 − 전날 마감 평가액 − (오늘 산 금액 − 판 금액, 영웅문 직접 매도 포함).
        ETF 와 상관없는 날은 0. 판단할 수 없으면(전날 평가액이 비었거나 지금 평가액을 모름) None → 손실 한도는 '기록만'."""
        if not self._etf_relevant(self.etf_conf()) and not self._etf_rows("date = ?", (today,)):
            return 0.0
        prev = self._q("SELECT etf FROM at_equity WHERE date < ? ORDER BY date DESC LIMIT 1", (today,))
        if prev and prev[0]["etf"] is None:
            # 전날 기록이 비었어도, 오늘 아침 앱 몫이 0주였으면(기능을 켠 첫날 등) 전날 평가액은 0 → 정상 판정
            rows = self._etf_rows("date = ?", (today,))
            start_qty = self._etf_hold()["qty"] - sum(r["filled"] for r in rows if r["side"] == "buy") \
                + sum(r["filled"] for r in rows if r["side"] == "sell")
            if start_qty > 0:
                return None
            prev = []
        base = float(prev[0]["etf"]) if prev else 0.0
        val = self._etf_value(now, mode)
        if val is None:
            return None
        flow = sum((r["amount"] if r["side"] == "buy" else -r["amount"]) for r in self._etf_rows("date = ?", (today,)))
        return val - base - flow

    # ------------------------------------------------------------ 화면
    def etf_view(self, today: str) -> dict:
        conf = self.etf_conf()
        h = self._etf_hold()
        price = None
        ok = self._bal_ok
        if ok:
            hh = next((x for x in ok[2].get("holdings") or [] if x.get("code") == conf["code"]), None)
            price = float(hh["price"]) if hh and hh.get("price") else None
        price = price or (float(self._state().get("etf_px") or 0) or None)
        try:
            sig = self.etf_signal(dt.date.fromisoformat(today), conf)
        except Exception as e:  # noqa: BLE001
            sig = {"on": None, "why": str(e)[:120]}
        sells = self._etf_rows("side = 'sell' AND filled > 0")
        fee = sum(r["amount"] * ETF_FEE + (r["cost_basis"] or 0) * ETF_FEE for r in sells)
        return {
            "conf": conf, "signal": sig,
            "hold": {"qty": h["qty"], "avg": h["avg"], "price": price,
                     "value": round(h["qty"] * price) if price else None,
                     "ret": round((price / h["avg"] - 1) * 100, 2) if price and h["avg"] else None},
            "today": self._etf_rows("date = ?", (today,)),
            "recent": list(reversed(self._etf_rows("1")[-20:])),
            "realized": round(sum(r["pnl"] or 0 for r in sells) - fee),
            "pending": len(self._etf_pending()),
            "base": self.etf_base(conf),  # 원래 들고 있던 개인 보유분 (건드리지 않음)
        }

    def etf_days(self) -> list[dict]:
        """매매 달력·손익 그래프용: 날마다 ETF 실현 손익 (평균가 기준, 실제 계좌 수수료를 뺀 값 · ETF 는 거래세 없음)."""
        days: dict[str, dict] = {}
        for r in self._etf_rows("side = 'sell' AND filled > 0"):
            cb = float(r["cost_basis"] or 0)
            net = float(r["pnl"] or 0) - r["amount"] * ETF_FEE - cb * ETF_FEE
            d = days.setdefault(r["date"], {"date": r["date"], "pnl": 0.0, "items": []})
            d["pnl"] += net
            d["items"].append({"id": r["id"], "qty": r["filled"], "amount": round(r["amount"]), "pnl": round(net),
                               "ret": round(net / cb * 100, 2) if cb else None, "reason": r["reason"]})
        for d in days.values():
            d["pnl"] = round(d["pnl"])
        return sorted(days.values(), key=lambda x: x["date"])
