"use client";

import { useEffect, useRef, useState } from "react";
import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  LineSeries,
  type Time,
} from "lightweight-charts";
import { cachedApi } from "@/lib/api";
import { pct, retClass } from "@/lib/format";
import { sma } from "@/lib/indicators";
import { PinGlow } from "./TradeChart";
import { Explain } from "./ui/Info";

interface Bar {
  t: string;
  o: number;
  h: number;
  l: number;
  c: number;
}
const RANGES: [string, number][] = [
  ["3개월", 63],
  ["6개월", 126],
  ["1년", 250],
  ["3년", 750],
  ["전체", 0],
];
// 이평선 색 토큰 (globals.css --ma-*)
const MAS: [number, string][] = [
  [20, "--ma-20"],
  [60, "--ma-60"],
  [120, "--ma-120"],
];

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
const num = (x: number | null | undefined) => (x == null ? "–" : x.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

// 시장 탭: 고른 지수 하나의 일봉 (요약 상자를 누르면 바뀐다)
export default function IndexChart({ ixKey, name, color, bare = false }: { ixKey: string; name: string; color: string; bare?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const [data, setData] = useState<{ key: string; bars: Bar[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [span, setSpan] = useState(250);
  const [hover, setHover] = useState<Bar | null>(null);
  const [pinned, setPinned] = useState<Bar | null>(null); // 누른 봉 (손을 떼도 유지)
  const [pinKey, setPinKey] = useState(ixKey);
  if (pinKey !== ixKey) {
    setPinKey(ixKey);
    setPinned(null);
  }
  const pinRef = useRef<{
    candles: ISeriesApi<"Candlestick">;
    markers: ISeriesMarkersPluginApi<Time>;
    glow: PinGlow;
    marked: Bar | null;
  } | null>(null);

  useEffect(() => {
    let stop = false;
    cachedApi<{ bars: Bar[] }>(`/api/indices/bars?key=${ixKey}`)
      .then((r) => {
        if (stop) return;
        setData({ key: ixKey, bars: r.bars });
        setErr(null);
      })
      .catch((e) => !stop && setErr((e as Error).message));
    return () => {
      stop = true;
    };
  }, [ixKey]);

  const bars = data?.key === ixKey ? data.bars : null;

  useEffect(() => {
    if (!bars || !bars.length || !box.current) return;
    const up = cssVar("--up");
    const down = cssVar("--down");
    const grid = cssVar("--border");
    const chart = createChart(box.current, {
      autoSize: true,
      layout: { background: { color: "transparent" }, textColor: cssVar("--muted"), fontFamily: "'IBM Plex Sans KR', sans-serif" },
      grid: { vertLines: { visible: false }, horzLines: { color: grid } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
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
      priceFormat: { type: "custom", formatter: (p: number) => num(p), minMove: 0.01 },
    });
    candles.setData(bars.map((b) => ({ time: b.t as Time, open: b.o, high: b.h, low: b.l, close: b.c })));
    const closes = bars.map((b) => b.c);
    for (const [n, c] of MAS) {
      const v = sma(closes, n);
      const s = chart.addSeries(LineSeries, {
        color: cssVar(c),
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      s.setData(bars.map((b, i) => (v[i] == null ? { time: b.t as Time } : { time: b.t as Time, value: v[i] as number })));
    }
    const byT = new Map(bars.map((b) => [b.t, b]));
    chart.subscribeCrosshairMove((p) => setHover(p.time ? (byT.get(String(p.time)) ?? null) : null));
    chart.subscribeClick((p) => {
      if (p.time) setPinned(byT.get(String(p.time)) ?? null);
    });
    const glow = new PinGlow();
    candles.attachPrimitive(glow);
    pinRef.current = { candles, markers: createSeriesMarkers(candles, []), glow, marked: null };
    chartRef.current = chart;
    return () => {
      chartRef.current = null;
      pinRef.current = null;
      chart.remove();
    };
  }, [bars]);

  // 누른 봉: 테두리·꼬리를 그 지수 색(코스피 꿀색 · 코스닥 연보라 …)으로, 봉 뒤에 은은한 빛, 저가 밑 ▲ (세로줄 없음)
  useEffect(() => {
    const pr = pinRef.current;
    if (!pr || !bars) return;
    const c = color.startsWith("var(") ? cssVar(color.slice(4, -1)) : color;
    if (pr.marked) {
      const m = pr.marked;
      try {
        pr.candles.update({ time: m.t as Time, open: m.o, high: m.h, low: m.l, close: m.c }, true);
      } catch {}
      pr.marked = null;
    }
    const b = pinned ? bars.find((x) => x.t === pinned.t) : undefined;
    if (!b) {
      pr.glow.set(null, c);
      pr.markers.setMarkers([]);
      return;
    }
    try {
      pr.candles.update({ time: b.t as Time, open: b.o, high: b.h, low: b.l, close: b.c, borderColor: c, wickColor: c }, true);
      pr.marked = b;
    } catch {}
    pr.glow.set({ time: b.t as Time, high: b.h, low: b.l }, c);
    pr.markers.setMarkers([{ time: b.t as Time, position: "belowBar", shape: "arrowUp", color: c, text: "" }]);
  }, [pinned, bars, color]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !bars) return;
    const right = bars.length - 1;
    if (span === 0) chart.timeScale().fitContent();
    else chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, right - span), to: right + 1 });
  }, [span, bars]);

  const last = bars?.[bars.length - 1];
  const shown = hover ?? pinned ?? last;
  const i = shown && bars ? bars.indexOf(shown) : -1;
  const prev = i > 0 && bars ? bars[i - 1].c : null;
  const chg = shown && prev ? (shown.c / prev - 1) * 100 : null;

  return (
    <section className={bare ? "space-y-2" : "space-y-2 rounded-xl border border-border bg-card p-3"}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="flex items-center gap-1.5 font-semibold">
          <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: color }} />
          {name} 일봉
        </h3>
        {shown && (
          <span className="tabular text-xs text-muted">
            {shown.t} · 시 {num(shown.o)} · 고 {num(shown.h)} · 저 {num(shown.l)} · 종{" "}
            <span className="text-foreground">{num(shown.c)}</span> <span className={retClass(chg)}>{pct(chg, 2, true)}</span>
            {pinned && pinned.t === shown.t && !hover && (
              <button type="button" onClick={() => setPinned(null)} aria-label="누른 봉 표시 지우기" className="ml-1.5 text-faint hover:text-foreground">
                📌 ✕
              </button>
            )}
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1 text-xs">
        {RANGES.map(([l, n]) => (
          <button
            key={l}
            type="button"
            onClick={() => setSpan(n)}
            className={`rounded-md border px-2.5 py-1 ${span === n ? "border-accent bg-accent-chip text-on-accent-chip" : "border-border text-muted"}`}
          >
            {l}
          </button>
        ))}
        <span className="ml-auto flex gap-2 text-muted">
          {MAS.map(([n, c]) => (
            <span key={n} className="flex items-center gap-1">
              <span className="inline-block h-0.5 w-3 rounded" style={{ background: `var(${c})` }} />
              {n}일
            </span>
          ))}
        </span>
      </div>
      {err && <p className="text-sm text-critical">⚠ {err}</p>}
      {!bars && !err && <p className="text-sm text-muted">불러오는 중…</p>}
      {/* 차트 테두리: 그 지수 색으로 은은하게 빛남 (봉을 누르면 조금 더 밝게) */}
      <div
        className="rounded-xl border p-1 motion-safe:transition-shadow motion-safe:duration-300"
        style={{
          borderColor: `color-mix(in srgb, ${color} 45%, transparent)`,
          boxShadow: `0 0 ${pinned ? 18 : 12}px color-mix(in srgb, ${color} ${pinned ? 38 : 24}%, transparent)`,
        }}
      >
        <div ref={box} className="h-72 w-full fold:h-80" />
      </div>
      <Explain label="자료">
        <p className="text-[11px] text-faint">종가는 연도별 분석과 같은 값, 시가·고가·저가는 야후 일봉. 오늘 봉은 장 마감 뒤 저녁에 더해집니다.</p>
      </Explain>
    </section>
  );
}
