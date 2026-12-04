"use client";

import { Fragment, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type ISeriesPrimitive,
  type LogicalRange,
  type SeriesAttachedParameter,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { api } from "@/lib/api";
import { bigMoney, pct, price, retClass } from "@/lib/format";
import { bollinger, rsi, sma } from "@/lib/indicators";
import type { Bar, Spec, Trade } from "@/lib/types";

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

const RANGES = [
  { label: "3개월", bars: 63 },
  { label: "6개월", bars: 126 },
  { label: "1년", bars: 250 },
  { label: "2년", bars: 500 },
];

// 이평선 색: 5·20·60·120 은 증권사 차트에서 흔히 쓰는 구분, 240일선은 회색으로 조금 굵게.
// 색 값은 globals.css 토큰 (--ma-*: 어둡게는 파스텔, 밝게는 크림 위에서 보이게 진하게)
const MA_VARS: Record<number, string> = { 5: "--ma-5", 20: "--ma-20", 60: "--ma-60", 120: "--ma-120", 240: "--ma-240" };
const MA_WIDTH: Record<number, 1 | 2> = { 240: 2 };
const DEFAULT_MA = [5, 20, 60, 120, 240];
// 전략 이평선 (조건식에 쓴 기간 중 기본선에 없는 것). 점선으로 구분
const STRAT_VARS = ["--strat-1", "--strat-2", "--strat-3", "--strat-4"];
function strategyPeriods(spec: Spec): number[] {
  const text = `${spec.signal}\n${spec.exit?.exit_signal ?? ""}`;
  const ns = [...text.matchAll(/(?:지수이평|이평|ema|ma)\(\s*종가\s*,\s*(\d+)\s*\)/gi)].map((m) => +m[1]);
  return [...new Set(ns)].filter((n) => n >= 2 && n <= 300 && !DEFAULT_MA.includes(n)).sort((a, b) => a - b);
}

// 조건식에 쓴 지수 기간: 이평(지수, n) → 지수 칸에 점선, 이전(지수, n) → n일 등락률
function indexPeriods(spec: Spec): { ma: number[]; back: number[] } {
  const text = `${spec.signal}\n${spec.exit?.exit_signal ?? ""}`;
  const pick = (re: RegExp) =>
    [...new Set([...text.matchAll(re)].map((m) => +m[1]))].filter((n) => n >= 1 && n <= 300).sort((a, b) => a - b);
  return {
    ma: pick(/(?:지수이평|이평|ema|ma)\(\s*(?:지수|시장지수|index|idx)\s*,\s*(\d+)\s*\)/gi),
    back: pick(/이전\(\s*(?:지수|시장지수|index|idx)\s*,\s*(\d+)\s*\)/gi),
  };
}
const IDX_MA_VARS = ["--strat-1", "--strat-2", "--strat-3"];

interface Ind {
  ma: boolean;
  st: boolean; // 전략 이평선
  bb: boolean;
  rsi: boolean;
  ix: boolean; // 지수
}
const IND_KEY = "sbt-chart-ind";
function loadInd(): Ind {
  try {
    const v = JSON.parse(localStorage.getItem(IND_KEY) ?? "");
    if (v && typeof v === "object") return { ma: !!v.ma, st: !!v.st, bb: !!v.bb, rsi: !!v.rsi, ix: v.ix ?? true };
  } catch {}
  return { ma: true, st: false, bb: false, rsi: false, ix: true };
}

// 분봉 시각("2026-10-28 09:05")은 차트에 '한국시간 그대로' 보이도록 UTC 숫자로 바꾼다
function toTime(t: string): Time {
  if (t.length <= 10) return t as Time;
  const [d, hm] = t.split(" ");
  const [y, m, dd] = d.split("-").map(Number);
  const [hh, mi] = hm.split(":").map(Number);
  return (Date.UTC(y, m - 1, dd, hh, mi) / 1000) as Time;
}
function todayKST(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(new Date());
}
const SCOPES = [1, 5, 15, 30];
interface LiveQuote {
  date?: string | null; // 키움 체결 날짜 (YYYYMMDD)
  price: number;
  open: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
  value: number | null;
  mktcap: number | null;
}

// 오늘이 장이 서는 날인지 (주말·KRX 휴장일 제외). 휴장일 목록은 서버(KRX_HOLIDAYS)에서 한 번만 받아 둔다
let holidays: Promise<Set<string>> | null = null;
function krxHolidays(): Promise<Set<string>> {
  holidays ??= api<{ holidays?: string[] }>("/api/auto/daily")
    .then((r) => new Set(r.holidays ?? []))
    .catch(() => new Set<string>());
  return holidays;
}
function kstClock(): { date: string; hm: string; wd: number } {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", weekday: "short", hour12: false })
      .formatToParts(new Date())
      .map((x) => [x.type, x.value]),
  );
  const wd = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(p.weekday);
  return { date: `${p.year}-${p.month}-${p.day}`, hm: `${p.hour === "24" ? "00" : p.hour}:${p.minute}`, wd };
}

// 누른 봉 주변을 은은하게 밝히는 표시 (봉 뒤에 그려서 꼬리·몸통을 가리지 않음)
type BitmapTarget = {
  useBitmapCoordinateSpace: (cb: (s: { context: CanvasRenderingContext2D; horizontalPixelRatio: number; verticalPixelRatio: number }) => void) => void;
};
export class PinGlow implements ISeriesPrimitive<Time> {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<"Candlestick"> | null = null;
  private request: (() => void) | null = null;
  private bar: { time: Time; high: number; low: number } | null = null;
  private color = "";
  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart as IChartApi;
    this.series = p.series as ISeriesApi<"Candlestick">;
    this.request = p.requestUpdate;
  }
  detached() {
    this.chart = this.series = this.request = null;
  }
  set(bar: { time: Time; high: number; low: number } | null, color: string) {
    this.bar = bar;
    this.color = color;
    this.request?.();
  }
  paneViews() {
    return [
      {
        zOrder: () => "bottom" as const,
        renderer: () => ({
          draw: () => {},
          drawBackground: (target: BitmapTarget) => {
            const { chart, series, bar } = this;
            if (!chart || !series || !bar) return;
            const x = chart.timeScale().timeToCoordinate(bar.time);
            const yh = series.priceToCoordinate(bar.high);
            const yl = series.priceToCoordinate(bar.low);
            if (x == null || yh == null || yl == null) return;
            const half = Math.max(5, chart.timeScale().options().barSpacing * 0.85);
            target.useBitmapCoordinateSpace(({ context: c, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
              c.save();
              c.fillStyle = this.color;
              c.shadowColor = this.color;
              c.shadowBlur = 14 * hr;
              c.globalAlpha = 0.32;
              const top = (yh - 10) * vr;
              const h = (yl - yh + 20) * vr;
              c.beginPath();
              c.roundRect((x - half) * hr, top, half * 2 * hr, h, 6 * hr);
              c.fill();
              c.restore();
            });
          },
        }),
      },
    ];
  }
}

function shiftDate(d: string, days: number): string {
  const t = new Date(d + "T00:00:00Z");
  t.setUTCDate(t.getUTCDate() + days);
  return t.toISOString().slice(0, 10);
}

// 지정가 식이 (시가+종가)/2 면 '중간값'
export function limitLabel(spec: Spec): string {
  const e = spec.entry.price.replace(/\s/g, "");
  return spec.entry.type === "limit" && /^\(?(시가\+종가|종가\+시가)\)?\/2$/.test(e) ? "중간값" : "지정가";
}

export default function TradeChart({
  trade,
  spec,
  dataset,
  currency,
  onClose,
  mine,
  strategy = true,
  startMode = "day",
  subtitle,
  head,
  footer,
}: {
  trade: Trade;
  spec: Spec;
  dataset: string;
  currency: string;
  onClose: () => void;
  mine?: { date: string; side: "buy" | "sell"; price: number }[]; // 매매일지의 내 체결
  strategy?: boolean; // false 면 전략 표시(신호·매수·청산·가격선)를 빼고 내 체결만
  startMode?: "day" | number; // 처음 보여 줄 것: 일봉 또는 분봉(분)
  subtitle?: string; // 머리 둘째 줄 (기본: 신호·결과 또는 '내 매수·매도 표시')
  head?: ReactNode; // 머리 오른쪽: 현재가·전일 대비 등 (부른 곳이 아는 값)
  footer?: ReactNode; // 아래: 부른 곳의 요약·이전/다음·종목 행동 (주면 기본 요약표 대신)
}) {
  const box = useRef<HTMLDivElement>(null);
  const backBtn = useRef<HTMLButtonElement>(null);
  // 전체 화면 차트: 열리면 '뒤로' 버튼에 초점, Esc 로 닫기 (휴대폰 '뒤로'는 부른 곳의 useBackClose 가 처리)
  useEffect(() => {
    backBtn.current?.focus({ preventScroll: true });
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const [dayBars, setDayBars] = useState<Bar[] | null>(null);
  const [live, setLive] = useState<Bar | null>(null); // 오늘 봉 (키움 실시간)
  const [mode, setMode] = useState<"day" | number>(startMode); // 일봉 또는 분봉 단위(분)
  const [mbars, setMbars] = useState<Bar[] | null>(null);
  const [liveAt, setLiveAt] = useState<string | null>(null);
  const [liveErr, setLiveErr] = useState<string | null>(null);
  const isDay = mode === "day";
  const lastDay = dayBars && dayBars.length ? dayBars[dayBars.length - 1].t : null;
  const withLive = dayBars && live && lastDay && live.t > lastDay ? [...dayBars, live] : dayBars;
  const bars = isDay ? withLive : mbars;
  const [ixName, setIxName] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [hover, setHover] = useState<Bar | null>(null);
  const [pinned, setPinned] = useState<Bar | null>(null); // 누른 봉 (손을 떼도 유지)
  const [pinLeft, setPinLeft] = useState(false); // 누른 곳 반대편에 정보 카드를 띄운다
  const [span, setSpan] = useState(RANGES[1].bars);
  const [ind, setInd] = useState<Ind>(loadInd);
  const toggle = (k: keyof Ind) =>
    setInd((v) => {
      const n = { ...v, [k]: !v[k] };
      try {
        localStorage.setItem(IND_KEY, JSON.stringify(n));
      } catch {}
      return n;
    });
  const stratMA = strategyPeriods(spec);
  // 지금 그릴 이평선: 기본선(이평선 버튼) + 전략 이평선(전략 이평선 버튼)
  const periods = isDay ? [...(ind.ma ? DEFAULT_MA : []), ...(ind.st ? stratMA : [])] : [];
  const isStrat = (n: number) => !DEFAULT_MA.includes(n);
  const maVar = (n: number): string | undefined => (isStrat(n) ? STRAT_VARS[stratMA.indexOf(n) % STRAT_VARS.length] : MA_VARS[n]);
  // 화면(범례)용은 var(...), 차트 그림용은 실제 색 값
  const maColor = (n: number) => {
    const v = maVar(n);
    return v ? `var(${v})` : undefined;
  };
  const maPaint = (n: number) => {
    const v = maVar(n);
    return (v ? cssVar(v) : undefined) as string;
  };
  const ixP = indexPeriods(spec);
  const hasIx = !!bars?.some((b) => b.x != null);
  const showIx = isDay && ind.ix && hasIx;
  const showBB = isDay && ind.bb;
  const showRSI = isDay && ind.rsi;
  const chartRef = useRef<IChartApi | null>(null);
  const pinRef = useRef<{
    candles: ISeriesApi<"Candlestick">;
    markers: ISeriesMarkersPluginApi<Time>;
    base: SeriesMarker<Time>[];
    glow: PinGlow;
    marked: Bar | null; // 지금 색을 바꿔 둔 봉
  } | null>(null);
  // 사용자가 끌거나 확대한 보기. 실시간 봉 갱신으로 차트를 다시 그려도 그대로 둔다 (종목·봉 단위·기간이 바뀌면 처음 보기로)
  const viewKey = `${trade.code}|${mode}|${span}`;
  const keepView = useRef<{ key: string; range: LogicalRange } | null>(null);
  const viewKeyRef = useRef(viewKey);
  useEffect(() => {
    viewKeyRef.current = viewKey;
  }, [viewKey]);

  useEffect(() => {
    const end = trade.exit_date ?? trade.fill_date ?? trade.signal_date;
    const q = new URLSearchParams({
      dataset,
      code: trade.code,
      start: shiftDate(trade.signal_date, -760),
      end: shiftDate(end, 370),
    });
    api<{ bars: Bar[]; index_name?: string | null }>(`/api/chart?${q}`)
      .then((r) => {
        setDayBars(r.bars);
        setIxName(r.index_name ?? null);
      })
      .catch((e) => setErr((e as Error).message));
  }, [trade, dataset]);

  // 오늘 봉: 일봉 데이터에 오늘이 아직 없으면 키움 현재가로 붙이고 20초마다 갱신 (국내만).
  // 봉 날짜는 키움이 준 체결 날짜(date)로 정하고, 그날이 마지막 일봉보다 뒤일 때만 붙인다.
  // 주말·휴장일에는 묻지 않는다 (예전엔 금요일 시세가 일요일 날짜로 한 봉 더 붙었음)
  useEffect(() => {
    if (dataset !== "kr" || !lastDay || lastDay >= todayKST()) return;
    let stop = false;
    let t: ReturnType<typeof setInterval> | undefined;
    const pull = () =>
      api<Record<string, LiveQuote>>(`/api/live/quote?codes=${trade.code}`)
        .then((r) => {
          const q = r[trade.code];
          if (stop || !q || !q.open) return;
          const now = kstClock();
          const d = q.date && /^\d{8}$/.test(q.date) ? `${q.date.slice(0, 4)}-${q.date.slice(4, 6)}-${q.date.slice(6, 8)}` : now.hm >= "09:00" ? now.date : null;
          if (!d || d <= lastDay) return;
          setLive({ t: d, o: q.open, h: q.high ?? q.price, l: q.low ?? q.price, c: q.price, v: q.volume ?? 0, a: q.value, m: q.mktcap });
          setLiveAt(new Date().toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
          setLiveErr(null);
        })
        .catch((e) => {
          if (!stop) setLiveErr((e as Error).message);
          stop = true; // 키가 없거나 오류면 더 묻지 않는다
        });
    krxHolidays().then((hol) => {
      const now = kstClock();
      if (stop || now.wd === 0 || now.wd === 6 || hol.has(now.date)) return; // 장이 안 서는 날
      pull();
      t = setInterval(() => !stop && pull(), 20_000);
    });
    return () => {
      stop = true;
      if (t) clearInterval(t);
    };
  }, [dataset, lastDay, trade.code]);

  // 분봉: 30초마다
  useEffect(() => {
    if (mode === "day") return;
    let stop = false;
    const pull = () =>
      api<{ bars: Bar[] }>(`/api/live/minute?code=${trade.code}&scope=${mode}`)
        .then((r) => {
          if (stop) return;
          setMbars(r.bars);
          setLiveAt(new Date().toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
          setLiveErr(null);
        })
        .catch((e) => !stop && setLiveErr((e as Error).message));
    pull();
    const t = setInterval(pull, 30_000);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [mode, trade.code]);

  useEffect(() => {
    if (!bars || !box.current) return;
    const up = cssVar("--up");
    const fg0 = cssVar("--foreground");
    const down = cssVar("--down");
    const text = cssVar("--muted");
    const grid = cssVar("--border");
    const chart: IChartApi = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { color: "transparent" },
        textColor: text,
        fontFamily: "'IBM Plex Sans KR', sans-serif",
        panes: { separatorColor: grid },
      },
      grid: { vertLines: { visible: false }, horzLines: { color: grid } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false, timeVisible: !isDay, secondsVisible: false, rightOffset: 6 },
      localization: { locale: "ko-KR" },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: up,
      downColor: down,
      borderUpColor: up,
      borderDownColor: down,
      wickUpColor: up,
      wickDownColor: down,
      priceLineVisible: false,
      priceFormat: { type: "custom", formatter: (p: number) => price(p, currency), minMove: 0.01 },
    });
    candles.setData(bars.map((b) => ({ time: toTime(b.t), open: b.o, high: b.h, low: b.l, close: b.c })));
    // 거래량은 아래 별도 칸에 (같은 축을 쓰면 가격 축에 0·음수 눈금이 생김)
    const vol = chart.addSeries(
      HistogramSeries,
      {
        priceFormat: { type: "volume" },
        lastValueVisible: false,
        priceLineVisible: false,
      },
      1,
    );
    // 보조지표
    const closes = bars.map((b) => b.c);
    const line = (vals: (number | null)[], color: string, pane = 0, style = LineStyle.Solid, width: 1 | 2 = 1) => {
      const ls = chart.addSeries(
        LineSeries,
        {
          color,
          lineWidth: width,
          lineStyle: style,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
          priceFormat: pane === 0 ? { type: "custom", formatter: (p: number) => price(p, currency), minMove: 0.01 } : undefined,
        },
        pane,
      );
      ls.setData(bars.map((b, i) => (vals[i] == null ? { time: toTime(b.t) } : { time: toTime(b.t), value: vals[i] as number })));
      return ls;
    };
    for (const n of periods) line(sma(closes, n), maPaint(n), 0, isStrat(n) ? LineStyle.Dashed : LineStyle.Solid, MA_WIDTH[n] ?? 1);
    if (showBB) {
      const bb = bollinger(closes, 20, 2);
      const c = cssVar("--muted");
      line(bb.up, c, 0, LineStyle.Dashed);
      line(bb.mid, c, 0, LineStyle.Dotted);
      line(bb.lo, c, 0, LineStyle.Dashed);
    }
    let nextPane = 2;
    if (showIx) {
      // 지수: 종가 선 + 조건식에 쓴 지수 이평선(점선). 칸이 따로라 축도 따로
      const ixVals = bars.map((b) => b.x ?? null);
      const ixFmt = { type: "custom" as const, formatter: (p: number) => p.toLocaleString("ko-KR", { maximumFractionDigits: 2 }), minMove: 0.01 };
      const xl = line(ixVals, fg0, nextPane);
      xl.applyOptions({ priceFormat: ixFmt, lastValueVisible: true, title: ixName ?? "지수" });
      ixP.ma.forEach((n, k) => {
        const s = line(smaGap(ixVals, n), cssVar(IDX_MA_VARS[k % IDX_MA_VARS.length]), nextPane, LineStyle.Dashed);
        s.applyOptions({ priceFormat: ixFmt });
      });
      nextPane++;
    }
    if (showRSI) {
      const r = line(rsi(closes, 14), cssVar("--chart-main"), nextPane);
      r.createPriceLine({ price: 70, color: up, lineStyle: LineStyle.Dotted, lineWidth: 1, title: "70" });
      r.createPriceLine({ price: 30, color: down, lineStyle: LineStyle.Dotted, lineWidth: 1, title: "30" });
    }
    const panes = chart.panes();
    panes[0].setStretchFactor(4);
    panes[1].setStretchFactor(1);
    for (const pn of panes.slice(2)) pn.setStretchFactor(1.3);
    candles.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.05 } });
    vol.setData(
      bars.map((b) => ({ time: toTime(b.t), value: b.v, color: (b.c >= b.o ? up : down) + "66" })),
    );

    const fg = cssVar("--foreground");
    const tag = mine ? "전략 " : "";
    const markers: SeriesMarker<Time>[] = strategy && isDay
      ? [{ time: trade.signal_date as Time, position: "aboveBar", shape: "circle", color: fg, text: "신호" }]
      : [];
    if (strategy && isDay && trade.fill_date)
      markers.push({ time: trade.fill_date as Time, position: "belowBar", shape: "arrowUp", color: up, text: tag + "매수" });
    if (strategy && isDay && trade.exit_date) {
      const label =
        trade.outcome === "목표도달"
          ? "목표"
          : trade.outcome === "손절" || trade.outcome === "추적손절" || trade.outcome === "조건청산"
            ? trade.outcome
            : "청산";
      markers.push({ time: trade.exit_date as Time, position: "aboveBar", shape: "arrowDown", color: down, text: tag + label });
    }
    const acc = cssVar("--accent");
    for (const f of isDay ? (mine ?? []) : [])
      markers.push(
        f.side === "buy"
          ? { time: f.date as Time, position: "belowBar", shape: "square", color: acc, text: "내 매수" }
          : { time: f.date as Time, position: "aboveBar", shape: "square", color: acc, text: "내 매도" },
      );
    markers.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
    // 누른 봉 표시용: 시리즈·마커·글로우를 기억해 두고, 누를 때는 그 봉만 바꾼다 (차트를 새로 만들지 않음)
    const glow = new PinGlow();
    candles.attachPrimitive(glow);
    pinRef.current = { candles, markers: createSeriesMarkers(candles, markers), base: markers, glow, marked: null };

    if (!strategy) {
      // 내 매매만 볼 때는 전략 가격선을 그리지 않는다
    } else if (trade.fill_price) {
      candles.createPriceLine({ price: trade.fill_price, color: fg, lineStyle: LineStyle.Dashed, lineWidth: 1, title: "매수가" });
      const t = spec.exit.target_pct;
      if (typeof t === "number")
        candles.createPriceLine({
          price: trade.fill_price * (1 + t / 100),
          color: up,
          lineStyle: LineStyle.Dotted,
          lineWidth: 1,
          title: `목표 +${t}%`,
        });
      const s = spec.exit.stop_pct;
      if (typeof s === "number")
        candles.createPriceLine({
          price: trade.fill_price * (1 - s / 100),
          color: down,
          lineStyle: LineStyle.Dotted,
          lineWidth: 1,
          title: `손절 -${s}%`,
        });
    } else if (trade.limit && spec.entry.type !== "limit") {
      candles.createPriceLine({ price: trade.limit, color: fg, lineStyle: LineStyle.Dashed, lineWidth: 1, title: "지정가" });
    }
    // 지정가 전략(중간값 등): 체결 뒤에도 그 가격을 포인트 색(라임) 실선으로 남긴다
    if (strategy && trade.limit && spec.entry.type === "limit")
      candles.createPriceLine({
        price: trade.limit,
        color: cssVar("--mid"),
        lineStyle: LineStyle.Solid,
        lineWidth: 2,
        title: limitLabel(spec),
      });

    chartRef.current = chart;

    const byTime = new Map(bars.map((b) => [String(toTime(b.t)), b]));
    chart.subscribeCrosshairMove((p) => {
      setHover(p.time ? (byTime.get(String(p.time)) ?? null) : null);
    });
    chart.subscribeClick((p) => {
      if (!p.time) return;
      setPinned(byTime.get(String(p.time)) ?? null);
      if (p.point && box.current) setPinLeft(p.point.x > box.current.clientWidth / 2);
    });
    // 손으로 움직인 보기만 기억 (코드가 정한 보기는 range 효과에서 다시 정함)
    let touched = false;
    const mark = () => {
      touched = true;
    };
    box.current.addEventListener("pointerdown", mark);
    box.current.addEventListener("wheel", mark, { passive: true });
    const el = box.current;
    chart.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (touched && r) keepView.current = { key: viewKeyRef.current, range: r };
    });
    return () => {
      el.removeEventListener("pointerdown", mark);
      el.removeEventListener("wheel", mark);
      chartRef.current = null;
      pinRef.current = null;
      chart.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- periods·maPaint 는 spec 에서 나옴
  }, [bars, trade, spec, currency, ind, mine, strategy, ixName, isDay]);

  // 누른 봉 표시: 테두리·꼬리를 포인트 색으로, 봉 뒤에 은은한 빛, 저가 밑 ▲ (밑에 매수 표시가 있으면 위에 ▼).
  // 몸통 색(상승·하락)은 그대로. 다른 봉을 누르면 옮겨 가고, 카드를 닫거나 봉 단위·종목이 바뀌면 사라진다
  useEffect(() => {
    const pr = pinRef.current;
    if (!pr || !bars) return;
    const acc = cssVar("--accent");
    if (pr.marked) {
      const m = pr.marked;
      try {
        pr.candles.update({ time: toTime(m.t), open: m.o, high: m.h, low: m.l, close: m.c }, true);
      } catch {}
      pr.marked = null;
    }
    const b = pinned ? bars.find((x) => x.t === pinned.t) : undefined;
    if (!b) {
      pr.glow.set(null, acc);
      pr.markers.setMarkers(pr.base);
      return;
    }
    const time = toTime(b.t);
    try {
      pr.candles.update({ time, open: b.o, high: b.h, low: b.l, close: b.c, borderColor: acc, wickColor: acc }, true);
      pr.marked = b;
    } catch {}
    pr.glow.set({ time, high: b.h, low: b.l }, cssVar("--accent-fill") || acc); // 빛은 꿀색 면 색 (라이트의 --accent 는 진한 갈색이라 빛이 묻힘)
    const below = pr.base.some((m) => m.time === time && m.position === "belowBar");
    const mk: SeriesMarker<Time> = below
      ? { time, position: "aboveBar", shape: "arrowDown", color: acc, text: "" }
      : { time, position: "belowBar", shape: "arrowUp", color: acc, text: "" };
    pr.markers.setMarkers([...pr.base, mk].sort((a, c) => (a.time < c.time ? -1 : a.time > c.time ? 1 : 0)));
    // 차트를 다시 만든 뒤(실시간 봉 갱신 등)에도 다시 칠하도록 차트 효과와 같은 값에 묶는다
  }, [pinned, bars, trade, spec, currency, ind, mine, strategy, ixName, isDay]);
  // 종목이 바뀌면 누른 봉을 지운다 (봉 단위 버튼은 누를 때 이미 지움)
  const [pinCode, setPinCode] = useState(trade.code);
  if (pinCode !== trade.code) {
    setPinCode(trade.code);
    setPinned(null);
  }

  // 보이는 기간: 매수·매도 지점이 오른쪽에 오도록 앞쪽을 span 만큼 보여 준다
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !bars) return;
    const kept = keepView.current;
    if (kept && kept.key === viewKey) {
      chart.timeScale().setVisibleLogicalRange(kept.range);
      return;
    }
    keepView.current = null;
    if (!isDay) {
      chart.timeScale().fitContent();
      return;
    }
    const idx = Math.max(0, bars.findIndex((b) => b.t >= trade.signal_date));
    const exitIdx = bars.findIndex((b) => b.t >= (trade.exit_date ?? trade.signal_date));
    const right = Math.min(bars.length - 1, Math.max(idx, exitIdx) + Math.max(10, Math.round(span * 0.12)));
    // 마지막 봉까지 보일 때는 오른쪽에 빈칸을 두어 매수가·목표·손절 표시에 봉이 가리지 않게
    const pad = right === bars.length - 1 ? Math.max(6, Math.round(span * 0.08)) : 1;
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, right - span), to: right + pad });
  }, [bars, trade, span, ind, isDay, viewKey]);

  const shown = hover ?? pinned ?? bars?.find((b) => b.t === trade.signal_date) ?? null;

  // 전일 종가: 일봉은 앞 봉, 분봉은 그 전 거래일의 일봉 종가 (분봉끼리 비교하면 1분 등락이라 의미가 없음)
  const prevClose = (i: number): number | null => {
    if (!bars || i < 0) return null;
    if (isDay) return i > 0 ? bars[i - 1].c : null;
    const day = bars[i].t.slice(0, 10);
    const pd = (dayBars ?? []).filter((b) => b.t < day);
    return pd.length ? pd[pd.length - 1].c : null;
  };
  const vs = (v: number, base: number | null | undefined) => (base ? (v / base - 1) * 100 : null);

  // 고른 봉의 등락률·이평·RSI·매수가 대비
  const info = useMemo(() => {
    if (!bars || !shown) return null;
    const i = bars.findIndex((b) => b.t === shown.t);
    if (i < 0) return null;
    const closes = bars.map((b) => b.c);
    const prev = prevClose(i);
    const mas = periods.map((n) => ({ n, v: sma(closes, n)[i] }));
    const r = showRSI ? rsi(closes, 14)[i] : null;
    const bb = showBB ? bollinger(closes, 20, 2) : null;
    const base = trade.fill_price ?? null;
    return {
      chg: prev ? (shown.c / prev - 1) * 100 : null,
      mas,
      rsi: r,
      bb: bb ? { up: bb.up[i], lo: bb.lo[i] } : null,
      vsBuy: base && shown.t >= (trade.fill_date ?? "") ? (shown.c / base - 1) * 100 : null,
      prev,
      hiBuy: base && shown.t >= (trade.fill_date ?? "") ? (shown.h / base - 1) * 100 : null,
      loBuy: base && shown.t >= (trade.fill_date ?? "") ? (shown.l / base - 1) * 100 : null,
      ix: showIx ? ixInfo(bars, i, ixP) : null,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- periods 는 spec 에서 나옴
  }, [bars, shown, ind, trade, spec, dayBars, isDay]);

  // 누른 봉 정보 카드 (항목, 값, 색)
  const pinCard = useMemo(() => {
    if (!bars || !pinned) return null;
    const i = bars.findIndex((b) => b.t === pinned.t);
    if (i < 0) return null;
    const closes = bars.map((b) => b.c);
    const prev = prevClose(i);
    const chg = prev ? (pinned.c / prev - 1) * 100 : null;
    const wp = (v: number) => {
      const d = vs(v, prev);
      return d == null ? price(v, currency) : `${price(v, currency)} (${pct(d, 1, true)})`;
    };
    const rows: [string, string, string?][] = [
      ["등락률", pct(chg, 2, true), retClass(chg)],
      ["시가", wp(pinned.o), retClass(vs(pinned.o, prev))],
      ["고가", wp(pinned.h), retClass(vs(pinned.h, prev))],
      ["저가", wp(pinned.l), retClass(vs(pinned.l, prev))],
      ["종가", price(pinned.c, currency)],
      ["거래량", Math.round(pinned.v).toLocaleString("ko-KR")],
    ];
    if (pinned.a != null) rows.push(["거래대금", bigMoney(pinned.a, currency)]);
    if (pinned.m != null) rows.push(["시가총액", bigMoney(pinned.m, currency)]);
    if (prev && i > 0 && bars[i - 1].v > 0) rows.push(["전일 대비 량", `${(pinned.v / bars[i - 1].v).toFixed(1)}배`]);
    for (const n of periods) {
      const v = sma(closes, n)[i];
      if (v != null) rows.push([`${n}일선${isStrat(n) ? " (전략)" : ""}`, price(v, currency)]);
    }
    if (showBB) {
      const bb = bollinger(closes, 20, 2);
      if (bb.up[i] != null) rows.push(["볼린저", `${price(bb.lo[i], currency)}~${price(bb.up[i], currency)}`]);
    }
    if (showRSI) {
      const r = rsi(closes, 14)[i];
      if (r != null) rows.push(["RSI", r.toFixed(1)]);
    }
    const xi = showIx ? ixInfo(bars, i, ixP) : null;
    if (xi) {
      rows.push([ixName ?? "지수", xi.v.toLocaleString("ko-KR", { maximumFractionDigits: 2 })]);
      rows.push(["지수 등락", pct(xi.chg, 2, true), retClass(xi.chg)]);
      for (const b of xi.back) rows.push([`지수 ${b.n}일 등락`, pct(b.r, 2, true), retClass(b.r)]);
      for (const m of xi.ma) if (m.v != null) rows.push([`지수 ${m.n}일선`, m.v.toLocaleString("ko-KR", { maximumFractionDigits: 2 })]);
    }
    const base = trade.fill_price ?? null;
    if (base && pinned.t >= (trade.fill_date ?? "")) {
      const d = (pinned.c / base - 1) * 100;
      rows.push(["매수가 대비 종가", pct(d, 2, true), retClass(d)]);
      const dh = (pinned.h / base - 1) * 100;
      const dl = (pinned.l / base - 1) * 100;
      rows.push(["매수가 대비 고가", pct(dh, 2, true), retClass(dh)]);
      rows.push(["매수가 대비 저가", pct(dl, 2, true), retClass(dl)]);
    }
    return rows;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- periods 는 spec 에서 나옴
  }, [bars, pinned, ind, trade, spec, currency, ixName, dayBars, isDay]);

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-background" role="dialog" aria-modal="true" aria-label={`${trade.name} 차트`}>
      <header className="flex items-center gap-2 border-b border-border py-2 pl-1 pr-4 fold:pl-3">
        <button
          ref={backBtn}
          type="button"
          onClick={onClose}
          aria-label="뒤로 (차트 닫기)"
          className="flex h-11 shrink-0 items-center gap-0.5 rounded-lg px-2 text-sm text-muted"
        >
          <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M15 18l-6-6 6-6" />
          </svg>
          뒤로
        </button>
        <div className="min-w-0 flex-1">
          <div className="truncate font-semibold">
            {trade.name} <span className="text-sm font-normal text-muted">{trade.code}{trade.market ? ` · ${trade.market}` : ""}</span>
          </div>
          <div className="truncate text-xs text-muted">
            {subtitle ?? (strategy ? `신호 ${trade.signal_date} · ${trade.outcome}` : "내 매수·매도 표시")}
            {trade.uncertain && ` (낙관적: ${trade.outcome_opt})`}
          </div>
        </div>
        {head && <div className="shrink-0 text-right">{head}</div>}
      </header>
      <div className="tabular space-y-0.5 px-4 py-2 text-xs text-muted">
        {shown ? (
          <>
            <div className="flex flex-wrap gap-x-3">
              <span className="font-semibold text-foreground">
                {shown.t}
                {pinned && pinned.t === shown.t && !hover && " 📌"}
              </span>
              {info?.chg != null && <span className={retClass(info.chg)}>{pct(info.chg, 2, true)}</span>}
              {(
                [
                  ["시", shown.o],
                  ["고", shown.h],
                  ["저", shown.l],
                  ["종", shown.c],
                ] as [string, number][]
              ).map(([k, v]) => {
                const d = k === "종" ? null : vs(v, info?.prev);
                return (
                  <span key={k}>
                    {k} {price(v, currency)}
                    {d != null && <span className={`ml-0.5 ${retClass(d)}`}>({pct(d, 1, true)})</span>}
                  </span>
                );
              })}
            </div>
            <div className="flex flex-wrap gap-x-3">
              <span>거래량 {Math.round(shown.v).toLocaleString("ko-KR")}</span>
              {shown.a != null && <span>거래대금 {bigMoney(shown.a, currency)}</span>}
              {shown.m != null && <span>시총 {bigMoney(shown.m, currency)}</span>}
              {info?.vsBuy != null && (
                <span>
                  매수가 대비 종 <span className={retClass(info.vsBuy)}>{pct(info.vsBuy, 2, true)}</span>
                  {info.hiBuy != null && (
                    <>
                      {" "}· 고 <span className={retClass(info.hiBuy)}>{pct(info.hiBuy, 1, true)}</span>
                    </>
                  )}
                  {info.loBuy != null && (
                    <>
                      {" "}· 저 <span className={retClass(info.loBuy)}>{pct(info.loBuy, 1, true)}</span>
                    </>
                  )}
                </span>
              )}
              {info?.mas.map((m) =>
                m.v != null ? (
                  <span key={m.n}>
                    {m.n}일 {price(m.v, currency)}
                  </span>
                ) : null,
              )}
              {info?.bb && info.bb.up != null && (
                <span>
                  밴드 {price(info.bb.lo, currency)}~{price(info.bb.up, currency)}
                </span>
              )}
              {info?.rsi != null && <span>RSI {info.rsi.toFixed(1)}</span>}
              {info?.ix && (
                <span>
                  {ixName ?? "지수"} {info.ix.v.toLocaleString("ko-KR", { maximumFractionDigits: 2 })}{" "}
                  <span className={retClass(info.ix.chg)}>{pct(info.ix.chg, 2, true)}</span>
                  {info.ix.back.map((b) => (
                    <span key={b.n}>
                      {" "}· {b.n}일 <span className={retClass(b.r)}>{pct(b.r, 1, true)}</span>
                    </span>
                  ))}
                </span>
              )}
            </div>
          </>
        ) : (
          <span>차트의 봉을 누르면 그날 정보가 나옵니다</span>
        )}
      </div>
      {dataset === "kr" && (
        <div className="flex flex-wrap items-center gap-1 px-4 pb-1">
          {([["day", "일봉"], ...SCOPES.map((n) => [n, `${n}분`])] as [("day" | number), string][]).map(([k, label]) => (
            <button
              key={String(k)}
              type="button"
              onClick={() => {
                setPinned(null);
                setMode(k);
              }}
              aria-pressed={mode === k}
              className={`rounded-md px-2.5 py-1 text-xs ${mode === k ? "bg-foreground text-background" : "border border-border text-muted"}`}
            >
              {label}
            </button>
          ))}
          {(liveAt || liveErr) && (
            <span className={`ml-auto text-[11px] ${liveErr ? "text-faint" : "text-accent"}`}>
              {liveErr ? "실시간 시세 없음" : `● 실시간 ${liveAt}`}
            </span>
          )}
        </div>
      )}
      {!isDay && mbars && mbars.length === 0 && <p className="px-4 pb-1 text-xs text-muted">분봉이 아직 없습니다 (장 시작 후 생깁니다).</p>}
      {isDay && (
      <div className="flex flex-wrap items-center gap-1 px-4 pb-1">
        {RANGES.map((r) => (
          <button
            key={r.label}
            type="button"
            onClick={() => setSpan(r.bars)}
            className={`rounded-md px-2.5 py-1 text-xs ${span === r.bars ? "bg-accent-chip text-on-accent-chip" : "border border-border text-muted"}`}
          >
            {r.label}
          </button>
        ))}
        <span className="mx-1 h-4 w-px bg-border" />
        {(
          [
            ["ma", "이평선"],
            ["st", "전략 이평선"],
            ["bb", "볼린저"],
            ["rsi", "RSI"],
            ["ix", "지수"],
          ] as const
        )
          .filter(([k]) => (k !== "st" || stratMA.length > 0) && (k !== "ix" || hasIx))
          .map(([k, label]) => (
          <button
            key={k}
            type="button"
            onClick={() => toggle(k)}
            aria-pressed={ind[k]}
            className={`rounded-md px-2.5 py-1 text-xs ${ind[k] ? "border border-accent text-accent" : "border border-border text-muted"}`}
          >
            {label}
          </button>
        ))}
      </div>
      )}
      {periods.length > 0 && (
        <div className="flex flex-wrap gap-x-3 px-4 pb-1 text-[11px] text-muted">
          {periods.map((n) => (
            <span key={n} className="inline-flex items-center gap-1">
              {isStrat(n) ? (
                <span className="inline-block w-3 border-t-2 border-dashed" style={{ borderColor: maColor(n) }} />
              ) : (
                <span className={`inline-block w-3 rounded ${MA_WIDTH[n] === 2 ? "h-1" : "h-0.5"}`} style={{ background: maColor(n) }} />
              )}
              {n}일{isStrat(n) && " (전략)"}
            </span>
          ))}
          {showBB && <span>볼린저 20일 ±2σ (점선)</span>}
        </div>
      )}
      {showIx && ixP.ma.length > 0 && (
        <div className="flex flex-wrap gap-x-3 px-4 pb-1 text-[11px] text-muted">
          {ixP.ma.map((n, k) => (
            <span key={n} className="inline-flex items-center gap-1">
              <span className="inline-block w-3 border-t-2 border-dashed" style={{ borderColor: `var(${IDX_MA_VARS[k % IDX_MA_VARS.length]})` }} />
              지수 {n}일
            </span>
          ))}
        </div>
      )}
      {periods.length === 0 && showBB && <div className="px-4 pb-1 text-[11px] text-muted">볼린저 20일 ±2σ (점선)</div>}
      <div className="relative min-h-0 flex-1">
        {err && <p className="p-4 text-sm text-critical">⚠ {err}</p>}
        {!bars && !err && <p className="p-4 text-sm text-muted">불러오는 중…</p>}
        {/* 두 손가락 벌리기·좁히기는 화면 전체가 아니라 차트만 확대 (전체 화면 차트라 페이지 스크롤이 필요 없음) */}
        <div ref={box} className="absolute inset-0" style={{ touchAction: "none" }} />
        {pinned && pinCard && (
          <div
            className={`tabular absolute top-2 z-10 w-44 rounded-lg border border-border bg-card/95 p-2 text-xs shadow-lg ${pinLeft ? "left-2" : "right-2 fold:right-16"}`}
          >
            <div className="mb-1 flex items-center justify-between">
              <span className="font-semibold">{pinned.t}</span>
              <button type="button" onClick={() => setPinned(null)} className="px-1 text-muted" aria-label="봉 정보 닫기">
                ✕
              </button>
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5">
              {pinCard.map(([k, v, cls]) => (
                <Fragment key={k}>
                  <dt className="text-muted">{k}</dt>
                  <dd className={`text-right ${cls ?? ""}`}>{v}</dd>
                </Fragment>
              ))}
            </dl>
          </div>
        )}
      </div>
      {footer}
      {!footer && strategy && !mine && (
      <dl className="tabular grid grid-cols-3 gap-px border-t border-border bg-border text-center text-sm">
        {[
          [limitLabel(spec), price(trade.limit, currency)],
          ["매수", trade.fill_date ? `${price(trade.fill_price, currency)}` : "미체결"],
          ["매도", trade.exit_date ? price(trade.exit_price, currency) : "–"],
          ["수익률", pct(trade.ret, 2, true)],
          ["최고", pct(trade.mfe, 1, true)],
          ["최저", pct(trade.mae, 1, true)],
        ].map(([k, v]) => (
          <div key={k} className="bg-card px-2 py-2">
            <dt className="text-xs text-muted">{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      )}
      <p className="bg-card px-4 pb-3 text-[11px] text-faint">{isDay ? "수정주가 기준 · 일봉 · 최고/최저는 보유기간 중 고가/저가 기준" : `${mode}분봉 · 키움 실시간 (가장 최근 거래일)`}</p>
    </div>
  );
}

// 지수에는 빈 날(null)이 있을 수 있어서 null 을 건너뛰지 않고 그 자리만 비운다
function smaGap(vals: (number | null)[], n: number): (number | null)[] {
  const out: (number | null)[] = new Array(vals.length).fill(null);
  let sum = 0;
  let cnt = 0;
  for (let i = 0; i < vals.length; i++) {
    const v = vals[i];
    if (v == null) {
      sum = 0;
      cnt = 0;
      continue;
    }
    sum += v;
    cnt++;
    if (cnt > n) sum -= vals[i - n] as number;
    if (cnt >= n) out[i] = sum / n;
  }
  return out;
}

function ixInfo(bars: Bar[], i: number, p: { ma: number[]; back: number[] }) {
  const v = bars[i].x;
  if (v == null) return null;
  const prev = i > 0 ? bars[i - 1].x : null;
  const vals = bars.map((b) => b.x ?? null);
  return {
    v,
    chg: prev ? (v / prev - 1) * 100 : null,
    back: (p.back.length ? p.back : [5])
      .map((n) => ({ n, b: i - n >= 0 ? bars[i - n].x : null }))
      .filter((o): o is { n: number; b: number } => o.b != null)
      .map((o) => ({ n: o.n, r: (v / o.b - 1) * 100 })),
    ma: p.ma.map((n) => ({ n, v: smaGap(vals, n)[i] })),
  };
}
