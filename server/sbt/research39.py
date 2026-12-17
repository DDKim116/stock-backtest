"""개장 후 30분 규칙 검증 (키움 5분봉 · 최근 약 1년).

  python -m sbt.data.cli open30-fetch [--top 300] [--force]   # 분봉 받기 (종목당 ~30초, 이어 받기 됨)
  python -m sbt.data.cli open30-test                          # 분석

그림의 주장: 개장 후 30분(09:00~09:30)의 모양으로 그날 이후를 짐작할 수 있다.
  ① 변동 없음 → 그날 움직임 없음
  ② 올랐다가 시가 아래로 → 사지 않음        ③ 올랐다가 내려도 시가 위 → 오를 가능성 높음
  ④ 내렸다가 시가 위로 → 오를 가능성 높음    ⑤ 내렸다가 시가 못 넘음 → 사지 않음
검증: 09:30 가격(09:25 봉 종가)에 산 것으로 보고 → 그날 종가(15:30 까지) · 다음 거래일 종가 · 3거래일 뒤 종가 수익률.
      같은 날 모든 종목 평균과 비교(초과 수익)해서 시장 전체 오르내림은 뺀다.
모양 정하기 (시가 = 09:00 봉 시가, 30분 고가/저가/09:30 가격):
  ① 30분 고가−저가 < 시가의 1%
  올랐다가 = 시가 +1% 를 −1% 보다 먼저 찍음  /  내렸다가 = 시가 −1% 를 먼저 찍음
  ② 올랐다가 + 09:30 < 시가   ③ 올랐다가 + 30분 저가 ≥ 시가 −0.2%(사실상 안 깸)
  ④ 내렸다가 + 09:30 > 시가   ⑤ 내렸다가 + 09:30 이 저가보다 0.5% 넘게 반등 + 09:30 < 시가
  그 밖 = 기타
분봉은 키움이 약 1년만 준다. 대상은 최근 1년 거래대금 상위 종목(우선주·스팩 제외).
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import config

KST = ZoneInfo("Asia/Seoul")
COST = 0.0023  # 왕복 (매수 0.015% + 매도 0.015% + 세금 0.2%)
FLAT, MOVE, BOUNCE, HOLD = 0.01, 0.01, 0.005, 0.002


def _dir() -> Path:
    return config.DATA_DIR / "minute5"


# ------------------------------------------------------------------ 받기
def universe(top: int) -> list[tuple[str, str]]:
    from .data.panel import Panel

    p = Panel.load(config.dataset_dir("kr") / "prices.parquet")
    last = p.dates.max()
    m = (p.dates >= last - np.timedelta64(365, "D")) & ~p.is_preferred & ~p.is_spac
    df = pd.DataFrame({"code": p.codes[m].astype(str), "name": p.names[m].astype(str), "v": p.cols["value"][m]})
    g = df.groupby("code").agg(name=("name", "last"), v=("v", "mean"), n=("v", "size"))
    g = g[g["n"] >= 120].sort_values("v", ascending=False).head(top)
    return list(zip(g.index, g["name"]))


def fetch_one(code: str, mode: str = "mock") -> pd.DataFrame:
    from .broker import kiwoom as kw

    body = {"stk_cd": code, "tic_scope": "5", "upd_stkpc_tp": "1"}
    cont, nxt, out = "N", "", []
    for _ in range(60):
        d, h = kw._call(mode, "/api/dostk/chart", "ka10080", body, cont, nxt)
        part = d.get("stk_min_pole_chart_qry") or []
        for r in part:
            t = str(r.get("cntr_tm", ""))
            c = kw.num(r.get("cur_prc"))
            if len(t) < 12 or not c:
                continue
            out.append((t[:8], t[8:12], abs(kw.num(r.get("open_pric")) or c), abs(kw.num(r.get("high_pric")) or c),
                        abs(kw.num(r.get("low_pric")) or c), abs(c), abs(kw.num(r.get("trde_qty")) or 0)))
        hl = {str(k).lower(): v for k, v in h.items()}
        if str(hl.get("cont-yn", "N")).upper() != "Y" or not part:
            break
        cont, nxt = "Y", str(hl.get("next-key", "") or "")
        if not nxt:
            break
    df = pd.DataFrame(out, columns=["d", "t", "o", "h", "l", "c", "v"]).drop_duplicates(["d", "t"])
    return df.sort_values(["d", "t"]).reset_index(drop=True)


def _busy(now: dt.datetime) -> bool:
    return now.weekday() < 5 and dt.time(7, 30) <= now.time() <= dt.time(20, 10)


def _log(*a) -> None:
    print(*a, flush=True)  # nohup 으로 파일에 쓸 때도 바로바로 보이게


def fetch(top: int = 300, force: bool = False, log=_log) -> None:
    now = dt.datetime.now(KST)
    busy = _busy(now)
    if busy and not force:
        raise SystemExit("평일 07:30~20:10 에는 자동 매매가 키움을 쓰니 받지 않아요. 저녁 8시 넘어 또는 일요일에 돌려 주세요 "
                         "(꼭 지금 해야 하면 --force).")
    if now.weekday() == 5:
        log("※ 토요일엔 키움 점검으로 응답이 HTML 로 올 수 있어요. 멈추면 일요일에 다시 돌리면 이어서 받아요.")
    out = _dir()
    out.mkdir(parents=True, exist_ok=True)
    codes = universe(top)
    log(f"대상 {len(codes)}종목 · 이미 받은 건 건너뜀 · 종목당 약 30초")
    t0 = time.time()
    fails = 0
    for i, (code, name) in enumerate(codes, 1):
        if not force and _busy(dt.datetime.now(KST)):
            log(f"  {i - 1}/{len(codes)} 에서 멈춤 — 평일 07:30 이 돼서 자동 매매에 키움을 양보해요. 저녁 8시 넘어 다시 돌리면 이어서 받아요")
            return
        f = out / f"{code}.csv"
        if f.exists() and time.time() - f.stat().st_mtime < 3 * 86400:
            continue
        try:
            df = fetch_one(code)
        except Exception as e:  # noqa: BLE001
            fails += 1
            log(f"  ✗ {code} {name}: {type(e).__name__} {str(e)[:80]}")
            if fails >= 5:
                raise SystemExit("연속 실패가 많아 멈춤 — 나중에 다시 돌리면 이어서 받아요") from e
            time.sleep(10)
            continue
        fails = 0
        if len(df):
            df.to_csv(f, index=False)
        el = time.time() - t0
        log(f"  {i}/{len(codes)} {code} {name} · {len(df):,}줄 · {el / 60:.0f}분 지남")
    log(f"끝 · {(time.time() - t0) / 60:.0f}분 · 저장 {out}")


# ------------------------------------------------------------------ 분석
def classify(o: float, bars: pd.DataFrame) -> str:
    """bars = 09:00~09:25 의 5분봉 6개 (시각 순)."""
    hi, lo, p = bars["h"].max(), bars["l"].min(), bars["c"].iloc[-1]
    if (hi - lo) / o < FLAT:
        return "① 변동 없음"
    up_hit = np.flatnonzero(bars["h"].to_numpy() >= o * (1 + MOVE))
    dn_hit = np.flatnonzero(bars["l"].to_numpy() <= o * (1 - MOVE))
    if len(up_hit) and (not len(dn_hit) or up_hit[0] < dn_hit[0]):  # +1% 를 먼저 찍음 → '올랐다가'
        if p < o:
            return "② 올랐다가 시가 깸"
        if lo >= o * (1 - HOLD):
            return "③ 올랐다가 시가 지킴"
    elif len(dn_hit):  # −1% 를 먼저 찍음 → '내렸다가'
        if p > o:
            return "④ 내렸다가 시가 넘음"
        if p < o and p > lo * (1 + BOUNCE):
            return "⑤ 내렸다가 시가 못 넘음"
    return "기타"


ORDER = ["① 변동 없음", "② 올랐다가 시가 깸", "③ 올랐다가 시가 지킴", "④ 내렸다가 시가 넘음", "⑤ 내렸다가 시가 못 넘음", "기타"]


def days_table(df: pd.DataFrame) -> pd.DataFrame:
    """한 종목 분봉 → 거래일마다 (모양, 09:30 가격, 시가, 종가, 그날 고가·저가 변동폭)."""
    df = df[(df["t"] >= "0900") & (df["t"] <= "1530")]
    rows = []
    for d, g in df.groupby("d", sort=True):
        g = g.sort_values("t")
        first = g[g["t"] < "0930"]
        if len(first) < 5 or first["t"].iloc[0] != "0900":
            continue
        o = float(first["o"].iloc[0])
        p = float(first["c"].iloc[-1])
        if o <= 0 or p <= 0:
            continue
        rest = g[g["t"] >= "0930"]
        rng = (rest["h"].max() - rest["l"].min()) / p if len(rest) else np.nan
        rows.append((d, classify(o, first), p, float(g["c"].iloc[-1]), rng))
    return pd.DataFrame(rows, columns=["d", "pat", "p930", "close", "rng"])


def analyze(log=_log) -> Path:
    files = sorted(_dir().glob("*.csv"))
    if not files:
        raise SystemExit("분봉이 없어요. 먼저 open30-fetch 를 돌려 주세요.")
    log(f"{len(files)}종목 분석…")
    parts = []
    for f in files:
        df = pd.read_csv(f, dtype={"d": str, "t": str})
        t = days_table(df)
        if len(t) < 30:
            continue
        t = t.sort_values("d").reset_index(drop=True)
        t["code"] = f.stem
        t["r0"] = t["close"] / t["p930"] - 1 - COST
        t["r1"] = t["close"].shift(-1) / t["p930"] - 1 - COST
        t["r3"] = t["close"].shift(-3) / t["p930"] - 1 - COST
        parts.append(t)
    a = pd.concat(parts, ignore_index=True)
    for k in ("r0", "r1", "r3"):
        a[k + "x"] = a[k] - a.groupby("d")[k].transform("mean")  # 같은 날 모든 종목 평균 대비
    a["rngx"] = a["rng"] - a.groupby("d")["rng"].transform("mean")
    days = a["d"].nunique()
    L = [f"개장 후 30분 규칙 · {dt.date.today()} · 키움 5분봉 · {len(parts)}종목 · {days}거래일 "
         f"({a['d'].min()}~{a['d'].max()}) · {len(a):,} 종목-날",
         "09:30 가격에 산 것으로 보고 · 비용 0.23% 차감 · 초과 = 같은 날 모든 종목 평균 대비", "",
         f"  {'모양':<20} {'비율':>5} {'그날 종가':>9} {'초과':>7} {'오른 비율':>8} {'다음날':>8} {'초과':>7} "
         f"{'3일 뒤':>8} {'초과':>7} {'09:30 뒤 변동폭':>13}"]
    for pat in ORDER:
        x = a[a["pat"] == pat]
        if not len(x):
            continue
        L.append(f"  {pat:<20} {len(x) / len(a) * 100:>4.0f}% {x['r0'].mean() * 100:>+8.2f}% {x['r0x'].mean() * 100:>+6.2f}% "
                 f"{(x['r0'] > 0).mean() * 100:>7.0f}% {x['r1'].mean() * 100:>+7.2f}% {x['r1x'].mean() * 100:>+6.2f}% "
                 f"{x['r3'].mean() * 100:>+7.2f}% {x['r3x'].mean() * 100:>+6.2f}% "
                 f"{x['rng'].mean() * 100:>7.1f}% ({x['rngx'].mean() * 100:+.1f})")
    L.append(f"  {'전체':<20} {100:>4.0f}% {a['r0'].mean() * 100:>+8.2f}% {'':>7} {(a['r0'] > 0).mean() * 100:>7.0f}% "
             f"{a['r1'].mean() * 100:>+7.2f}% {'':>7} {a['r3'].mean() * 100:>+7.2f}% {'':>7} {a['rng'].mean() * 100:>7.1f}%")
    # 절반씩: 앞 6개월 / 뒤 6개월 (한쪽에서만 맞는지)
    mid = sorted(a["d"].unique())[days // 2]
    L += ["", "앞 절반 / 뒤 절반 (그날 종가 기준 초과 수익) — 두 구간 모두 같은 방향이어야 믿을 만함"]
    for pat in ORDER:
        x = a[a["pat"] == pat]
        if not len(x):
            continue
        h1, h2 = x[x["d"] < mid], x[x["d"] >= mid]
        L.append(f"  {pat:<20} {h1['r0x'].mean() * 100:>+6.2f}% ({len(h1):,}) · {h2['r0x'].mean() * 100:>+6.2f}% ({len(h2):,})")
    L += ["", "읽는 법",
          "  그날 종가 = 09:30 가격에 사서 그날 종가(15:30)에 판 수익 · 오른 비율 = 비용 빼고 본전 넘은 비율",
          "  09:30 뒤 변동폭 = 09:30~15:30 고가−저가 ÷ 09:30 가격 (괄호는 같은 날 평균 대비) → ① 이 '움직임 없음'이면 작아야 함",
          "  그림이 맞다면: ③④ 초과 +, ②⑤ 초과 − 이고, 그 차이가 비용(0.23%)보다 커야 실제로 쓸 만함",
          "  주의: 최근 약 1년(키움이 주는 만큼)뿐이고, 대상이 거래대금 상위 종목이라 결과가 이 기간·종목에 묶일 수 있음"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"open30-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
