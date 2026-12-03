"""v2b 노는 돈을 지수 ETF 로 · 주도주 계좌 다시 확인.

  python -m sbt.data.cli idle-test

1부. v2b 계좌(5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만 = 지금 설정)에서 신호가 없어 노는 현금을
     코스피200(또는 코스닥150) ETF 에 넣어 두면? 매수 신호가 나오면 필요한 만큼 ETF 를 팔아 산다.
     ETF 는 지수로 대신 계산(배당 제외), 사고팔 때 0.05% (국내 주식형 ETF 는 거래세 없음).
     안전장치: 지수가 200일선(또는 60일선) 위일 때만 ETF, 아래면 현금.
     평가는 v2b 종목은 매수금(청산 때 실현), ETF 는 매일 시세 — 최대 낙폭은 이 평가액 기준.
2부. 주도주 계좌(bull-plan) 결과가 운인지: 고르는 종목 수 3·5·7·10 × 모멘텀 기간 3·6·12개월 × 정리 규칙.
     매달 말 코스피 시총 상위 100 중 최근 N개월 가장 많이 오른 종목을 똑같이 나눠 한 달 · 코스피 200일선 필터(매일).
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import breadth, config
from .data.indices import attach as indices_attach
from .data.indices import load as index_load
from .data.panel import Panel
from .engine.run import Runner
from .research import _family_spec
from .research7 import V2B, Leg
from .research14 import PERIODS, kospi_frame
from .research16 import _row, leader_path, picks_by_month

CAPITAL = 50_000_000
PCT, CAP, DAILY = 0.10, 20_000_000, 10
ETF_COST = 0.0005


def v2b_etf(g: Leg, days: pd.DatetimeIndex, idx_ret: np.ndarray, on: np.ndarray | None) -> tuple[pd.Series, float, int]:
    """v2b + 노는 돈 ETF. on=None 이면 ETF 안 씀(지금처럼 현금). on[i] = 어제 종가 기준 ETF 들어도 되는지.
    반환: 일간 수익률, ETF 비율 평균, 산 종목 수."""
    by_day: dict = {}
    for k in np.lexsort((np.nan_to_num(g.value, nan=np.inf), g.fill)):
        by_day.setdefault(pd.Timestamp(g.fill[k]), []).append(k)
    cash, etf = float(CAPITAL), 0.0
    open_: list[list] = []  # [청산일, 매수금, 수익률%, 코드]
    held: set[str] = set()
    out = np.zeros(len(days))
    in_etf = np.zeros(len(days))
    taken = 0
    for i, d in enumerate(days):
        start = cash + etf + sum(x[1] for x in open_)
        etf *= 1 + idx_ret[i]
        keep = []
        for e, cost, r, code in open_:
            if pd.notna(e) and pd.Timestamp(e) < d:
                cash += cost * (1 + r / 100)
                held.discard(code)
            else:
                keep.append([e, cost, r, code])
        open_ = keep
        eq = cash + etf + sum(x[1] for x in open_)
        n = 0
        for k in by_day.get(d, []):
            if n >= DAILY or g.code[k] in held:
                continue
            amt = min(eq * PCT, CAP)
            if cash < amt and etf > 0:  # 모자라면 ETF 를 팔아 채운다
                sell = min((amt - cash) / (1 - ETF_COST), etf)
                etf -= sell
                cash += sell * (1 - ETF_COST)
            if cash < amt:
                continue
            cash -= amt
            n += 1
            taken += 1
            held.add(g.code[k])
            open_.append([g.exit[k] if g.done[k] else pd.NaT, amt, float(g.ret[k]), g.code[k]])
        if on is not None:
            if on[i] and cash > 1:
                etf += cash * (1 - ETF_COST)
                cash = 0.0
            elif not on[i] and etf > 0:
                cash += etf * (1 - ETF_COST)
                etf = 0.0
        end = cash + etf + sum(x[1] for x in open_)
        out[i] = end / start - 1 if start > 0 else 0.0
        in_etf[i] = etf / end if end > 0 else 0.0
    return pd.Series(out, index=days), float(in_etf.mean()), taken


def _years(series: dict[str, pd.Series], start: pd.Timestamp) -> list[str]:
    ys = {k: (1 + s[s.index >= start]).groupby(s[s.index >= start].index.year).prod() - 1 for k, s in series.items()}
    years = sorted(set().union(*[set(v.index) for v in ys.values()]))
    L = ["    해    " + "".join(f"{k[:12]:>14}" for k in ys)]
    for y in years:
        L.append(f"    {y}  " + "".join(f"{ys[k].get(y, np.nan) * 100:>+13.0f}%" for k in ys))
    return L


def _head() -> str:
    return f"  {'':<34} {'배수':>6} {'연':>7} {'최대 낙폭':>8} {'ETF/투자':>5}" + "".join(f"{n[:10]:>13}" for n, _, _ in PERIODS[:-1])


def run(dataset: str = "kr", log=print) -> Path:
    t0 = time.time()
    log("데이터 읽는 중…")
    panel = Panel.load(config.dataset_dir(dataset) / "prices.parquet")
    if not indices_attach(panel, dataset):
        raise SystemExit("지수 데이터가 없습니다. 먼저 index-update 를 실행하세요.")
    breadth.attach(panel)
    runner = Runner(panel, {"name": dataset, "markets": ["KOSPI", "KOSDAQ"], "currency": "KRW"})
    log("v2b 거래 계산 중…")
    g = Leg("v2b", runner, _family_spec(V2B, ["코스피", "코스닥"]), 0, DAILY)
    days = pd.DatetimeIndex(np.unique(panel.dates))
    start = max(pd.Timestamp("2011-01-01"), pd.Timestamp(g.fill.min()))
    days = days[days >= start]
    idx = {}
    for key in ("KOSPI", "KOSDAQ"):
        s = index_load(key)
        if s is None:
            raise SystemExit(f"{key} 지수 데이터가 없습니다.")
        idx[key] = s.reindex(s.index.union(days)).ffill().reindex(days)

    L = [f"v2b 노는 돈 ETF · 주도주 다시 확인 · {dt.date.today()} · 데이터 ~{days[-1].date()} · {days[0].date()}~ 매일",
         "v2b = 지금 설정(5천만 · 계좌 10% × 하루 10종목 · 1회 최대 2천만) · ETF 는 지수로 계산(배당 제외) · 사고팔 때 0.05%",
         "", "1부. v2b + 노는 돈 지수 ETF", _head()]
    series: dict[str, pd.Series] = {}
    variants: list[tuple[str, str | None, int | None]] = [
        ("v2b 그대로 (노는 돈 현금)", None, None),
        ("+ 코스피200 늘 보유", "KOSPI", 0),
        ("+ 코스피200 · 200일선 위만", "KOSPI", 200),
        ("+ 코스피200 · 60일선 위만", "KOSPI", 60),
        ("+ 코스닥150 늘 보유", "KOSDAQ", 0),
        ("+ 코스닥150 · 200일선 위만", "KOSDAQ", 200),
    ]
    for label, key, ma in variants:
        log(label + "…")
        if key is None:
            r, share, n = v2b_etf(g, days, np.zeros(len(days)), None)
        else:
            k = idx[key]
            ret = k.pct_change().fillna(0.0).to_numpy()
            on = np.ones(len(days), bool) if not ma else (k > k.rolling(ma).mean()).shift(1, fill_value=False).to_numpy()
            r, share, n = v2b_etf(g, days, ret, on)
        series[label] = r
        L.append(_row(label, r, share) + f"   산 것 {n:,}")
    for key, name in (("KOSPI", "코스피 지수만 그냥 보유"), ("KOSDAQ", "코스닥 지수만 그냥 보유")):
        r = idx[key].pct_change().fillna(0.0)
        series[name] = r
        L.append(_row(name, r, None))
    L += ["  ETF/투자 = 계좌 중 ETF 에 들어가 있던 비율 평균 · 산 것 = v2b 종목 산 수 (ETF 를 팔아 사니 지금과 거의 같아야 함)",
          "", "  해마다 (v2b 그대로 / +코스피200 늘 / +코스피200 200일선 / 코스피만)"]
    pick = ["v2b 그대로 (노는 돈 현금)", "+ 코스피200 늘 보유", "+ 코스피200 · 200일선 위만", "코스피 지수만 그냥 보유"]
    L += _years({k: series[k] for k in pick}, days[0])

    # 2부
    log("주도주 표 만드는 중…")
    if "mktcap" not in panel.cols:
        L += ["", "2부. 시가총액 데이터가 없어 건너뜀"]
    else:
        df = kospi_frame(panel, ("KOSPI",))
        df["close"] = panel.cols["close"][df["row"].to_numpy()]
        R = df.pivot_table(index="date", columns="code", values="ret")
        C = df.pivot_table(index="date", columns="code", values="close").reindex(R.index)
        MA = C.rolling(50, min_periods=50).mean()
        k = index_load("KOSPI")
        k = k.reindex(R.index.union(k.index)).ffill().reindex(R.index)
        k_on = k > k.rolling(200).mean()
        L += ["", "2부. 주도주 계좌 다시 확인 (매달 말 코스피 시총 상위 100 중 최근 N개월 가장 많이 오른 종목 · 코스피 200일선 필터)",
              _head()]
        s0 = pd.Timestamp("2012-01-01")  # 12개월 모멘텀이 생기는 때부터 모두 같은 기간으로
        L.append(_row("코스피 지수 그냥 보유", k.pct_change().fillna(0.0)[lambda x: x.index >= s0], None))
        beat: list[tuple[str, int, int]] = []
        for look in (3, 6, 12):
            for top in (3, 5, 7, 10):
                picks = picks_by_month(df, top, look)
                for tag, stop, ma in (("50일선 정리", None, True), ("-15% 정리", 0.15, False)):
                    label = f"주도주 {top} · {look}개월 · {tag}"
                    short = f"{top}종목/{look}개월/{'50일선' if ma else '-15%'}"
                    log(label + "…")
                    s, inv = leader_path(R, C, MA, k_on, picks, stop, ma)
                    s = s[s.index >= s0]
                    L.append(_row(label, s, inv))
                    kk = k.pct_change().fillna(0.0)
                    w = 0
                    for _, a, b in PERIODS[:-1]:
                        seg_s = s[(s.index >= a) & (s.index <= b)]
                        seg_k = kk[(kk.index >= a) & (kk.index <= b)]
                        if len(seg_s) and (1 + seg_s).prod() > (1 + seg_k).prod():
                            w += 1
                    beat.append((short, w, len(PERIODS) - 1))
        good = sum(1 for _, w, n in beat if w >= n - 1)
        L += ["", f"  구간별로 코스피 지수를 이긴 횟수 (6개 구간): {good}/{len(beat)}개 설정이 5구간 이상 이김",
              "  " + " · ".join(f"{lab} {w}" for lab, w, _ in beat)]

    L += ["", "읽는 법:",
          "1부: '+ 코스피200' 줄의 연 수익이 v2b 그대로보다 높고 최대 낙폭이 감당할 만하면(예: −20% 안쪽) 노는 돈을 ETF 로.",
          "     200일선 안전장치가 낙폭을 크게 줄이면서 수익을 덜 깎으면 그쪽. '산 것'이 v2b 그대로와 비슷해야 v2b 를 방해하지 않은 것.",
          "2부: 숫자(종목 수·기간)를 바꿔도 대부분 지수를 이기면 운이 아님. 한두 설정만 좋으면 운 → 주도주 계좌는 보류.",
          f"소요 {round((time.time() - t0) / 60, 1)}분"]
    report = "\n".join(L)
    out = config.DATA_DIR / "research"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"idle-test-{dt.datetime.now().strftime('%Y%m%d-%H%M')}.txt"
    path.write_text(report)
    log("")
    log(report)
    return path
