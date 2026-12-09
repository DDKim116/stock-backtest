"""라오어 무한매수법 · VR(밸류 리밸런싱) 백테스트 (근사).

  python -m sbt.data.cli laoer-test

데이터: 야후 일봉(수정주가). TQQQ · SOXL (원래 대상) + KODEX 레버리지(122630) · KODEX 200(069500).
규칙은 알려진 내용을 단순화한 근사다. 원문과 세부가 다를 수 있다.

무한매수 V1: 원금 40분할. 매일 1회분 — 절반은 평단 LOC(종가 ≤ 평단이면 종가 체결), 절반은 평단 +10% LOC(거의 늘 체결).
            첫날은 1회분을 종가에. 평단 +10% 지정가 전량 매도(고가가 닿으면). 40회 다 쓰면 목표까지 보유.
무한매수 V2(별지점 근사): T = 쓴 회차. 별% = 목표 − T × (목표/20). 별지점 = 평단 × (1 + 별%).
            T<20: 절반 평단 LOC + 절반 별지점 LOC. T≥20: 전부 별지점 LOC.
            매도: 1/4 별지점 LOC(종가 ≥ 별지점) · 3/4 목표 지정가. 다 쓰면(T≥39) 1/4 종가 손절(쿼터 손절).
VR(거치식 근사): 시작 주식 50 · 현금(Pool) 50. 10거래일마다 V = V + Pool/G + (평가 − V)/(2√G), G=10.
            평가가 0.85V 아래면 0.85V 까지 Pool로 매수(한 주기 Pool 의 75% 까지) · 1.15V 위면 1.15V 까지 매도.
사이클이 끝나면 그때 계좌 전부로 다음 사이클. 놀고 있는 현금 이자 · 세금 · 환율 제외. 비용 한쪽 0.05%(미국) / 0.015%(국내).
"""
from __future__ import annotations

import datetime as dt
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

SYMS = [("TQQQ", "TQQQ", 10.0, 0.0005), ("SOXL", "SOXL", 12.0, 0.0005),
        ("KODEX 레버리지", "122630.KS", 10.0, 0.00015), ("KODEX 200", "069500.KS", 10.0, 0.00015)]


def load(sym: str) -> pd.DataFrame:
    import yfinance as yf

    cache = config.DATA_DIR / "research" / "yf" / f"{sym}.csv"
    if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
        return pd.read_csv(cache, index_col=0, parse_dates=True)
    df = yf.download(sym, start="2010-01-01", auto_adjust=True, progress=False, threads=False, timeout=30)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[["Open", "High", "Low", "Close"]].dropna()
    df = df[(df > 0).all(axis=1)]
    if len(df):
        cache.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(cache)
    return df


def infinite(df: pd.DataFrame, target: float, fee: float, v2: bool) -> tuple[pd.Series, dict]:
    h, c = df["High"].to_numpy(), df["Close"].to_numpy()
    cash, sh, cost = 1.0, 0.0, 0.0  # cost = 산 금액 합(평단 = cost / sh)
    unit = 0.0
    eq = np.zeros(len(c))
    cycles = wins = stops = 0
    inpos = 0
    for i in range(len(c)):
        if sh <= 1e-12:  # 새 사이클
            sh, cost = 0.0, 0.0
            unit = cash / 40
            q = unit / (c[i] * (1 + fee))
            sh, cost, cash = q, unit, cash - unit
            cycles += 1
            eq[i] = cash + sh * c[i]
            continue
        inpos += 1
        avg = cost / sh
        T = cost / unit
        tp = avg * (1 + target / 100)
        sold_all = False
        if not v2:
            if h[i] >= tp:
                cash += sh * tp * (1 - fee)
                sh, cost, sold_all = 0.0, 0.0, True
                wins += 1
            elif T < 39.5 and cash > 1e-9:
                spend = 0.0
                if c[i] <= avg:
                    spend += unit / 2
                if c[i] <= tp:
                    spend += unit / 2
                spend = min(spend, cash)
                if spend > 0:
                    sh += spend / (c[i] * (1 + fee))
                    cost += spend
                    cash -= spend
        else:
            star_pct = target - T * (target / 20)
            star = avg * (1 + star_pct / 100)
            q3 = sh * 0.75
            if h[i] >= tp:  # 3/4 지정가
                cash += q3 * tp * (1 - fee)
                cost *= (sh - q3) / sh
                sh -= q3
            if sh > 1e-12 and c[i] >= star:  # 1/4(남은 것) 별지점 LOC
                q = sh if h[i] >= tp else sh * 0.25
                cash += q * c[i] * (1 - fee)
                cost *= (sh - q) / sh
                sh -= q
            if sh <= 1e-9 * max(unit, 1e-12):
                sh, cost, sold_all = 0.0, 0.0, True
                wins += 1
            elif T >= 39 and cash < unit * 0.5:  # 소진 → 쿼터 손절(종가)
                q = sh * 0.25
                cash += q * c[i] * (1 - fee)
                cost *= 0.75
                sh -= q
                stops += 1
            else:
                avg = cost / sh
                star = avg * (1 + (target - (cost / unit) * (target / 20)) / 100)
                spend = 0.0
                if cost / unit < 20:
                    if c[i] <= avg:
                        spend += unit / 2
                    if c[i] < star:
                        spend += unit / 2
                elif c[i] < star:
                    spend += unit
                spend = min(spend, cash)
                if spend > 0:
                    sh += spend / (c[i] * (1 + fee))
                    cost += spend
                    cash -= spend
        if sold_all:
            sh = 0.0
        eq[i] = cash + sh * c[i]
    return pd.Series(eq, index=df.index), {"cycles": cycles, "wins": wins, "stops": stops}


def vr(df: pd.DataFrame, fee: float, G: float = 10, every: int = 10, start_stock: float = 0.5,
       use: float = 0.75) -> tuple[pd.Series, dict]:
    c = df["Close"].to_numpy()
    sh = start_stock / (c[0] * (1 + fee))
    pool = 1 - start_stock
    V = start_stock
    budget = pool * use
    eq = np.zeros(len(c))
    buys = sells = 0
    for i in range(len(c)):
        E = sh * c[i]
        if i > 0 and i % every == 0:
            V = V + pool / G + (E - V) / (2 * math.sqrt(G))
            budget = pool * use
        lo, hi = 0.85 * V, 1.15 * V
        if E < lo and budget > 0:
            amt = min(lo - E, budget, pool)
            if amt > 0:
                sh += amt / (c[i] * (1 + fee))
                pool -= amt
                budget -= amt
                buys += 1
        elif E > hi:
            amt = E - hi
            sh -= amt / c[i]
            pool += amt * (1 - fee)
            sells += 1
        eq[i] = pool + sh * c[i]
    return pd.Series(eq, index=df.index), {"buys": buys, "sells": sells}


def stats(eq: pd.Series) -> dict:
    eq = eq[eq > 0]
    yrs = max((eq.index[-1] - eq.index[0]).days / 365.25, 0.1)
    mult = eq.iloc[-1] / eq.iloc[0]
    mdd = float((eq / eq.cummax() - 1).min() * 100)
    ye = eq.groupby(eq.index.year).last()
    base = pd.concat([pd.Series({ye.index[0]: eq.iloc[0]}), ye.iloc[:-1].set_axis(ye.index[1:])])
    by_year = (ye / base - 1) * 100
    return {"cagr": (mult ** (1 / yrs) - 1) * 100, "mult": mult, "mdd": mdd, "by_year": by_year,
            "worst": float(by_year.min())}


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    L = [f"라오어 무한매수법 · VR 근사 백테스트 · {dt.date.today()} · 야후 일봉(수정주가) · 비용 차감 · 세금/환율/현금 이자 제외", ""]
    yrs_rows = []
    for label, sym, target, fee in SYMS:
        log(f"{label} 받는 중…")
        try:
            df = load(sym)
        except Exception as e:  # noqa: BLE001
            L.append(f"■ {label}: 데이터 못 받음 ({type(e).__name__})")
            continue
        if len(df) < 300:
            L.append(f"■ {label}: 데이터 부족")
            continue
        bh = df["Close"] / df["Close"].iloc[0]
        e1, i1 = infinite(df, target, fee, v2=False)
        e2, i2 = infinite(df, target, fee, v2=True)
        e3, i3 = vr(df, fee)
        L.append(f"■ {label} ({sym}) · {df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d} · 목표 {target:.0f}%")
        L.append(f"  {'방식':<26} {'연 수익':>7} {'배수':>8} {'최대 낙폭':>8} {'최악 해':>7}  기타")
        for name, eq, info in (("그냥 보유", bh, ""),
                               ("무한매수 V1", e1, f"사이클 {i1['cycles']} · 익절 {i1['wins']}"),
                               ("무한매수 V2 (별지점 근사)", e2,
                                f"사이클 {i2['cycles']} · 익절 {i2['wins']} · 쿼터손절 {i2['stops']}"),
                               ("VR (G10 · 2주 · ±15%)", e3, f"매수 {i3['buys']}일 · 매도 {i3['sells']}일")):
            s = stats(eq)
            L.append(f"  {name:<26} {s['cagr']:>+6.1f}% {s['mult']:>7.1f}배 {s['mdd']:>7.1f}% {s['worst']:>+6.0f}%  {info}")
            yrs_rows.append((f"{label} · {name}", s["by_year"]))
        L.append("")
    L.append("해마다 수익률")
    for name, by in yrs_rows:
        yy = [f"{y} {v:+.0f}%" for y, v in by.items()]
        L.append(f"  ■ {name}")
        for k in range(0, len(yy), 9):
            L.append("    " + "  ".join(yy[k:k + 9]))
    L += ["", "주의: 규칙은 공개된 설명을 단순화한 근사(특히 V2 별지점 · 쿼터손절 · VR 매수/매도 사다리). "
              "LOC 는 종가 체결, 지정가 매도는 고가가 닿으면 체결로 계산했다.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"laoer-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
