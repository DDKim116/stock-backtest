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
import { api, cachedApi } from "@/lib/api";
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

// 코스피 차트에만: 노는 돈 ETF 의 기준선 (100일선 위에서 사고, 40일선 아래면 팜) — 굵고 눈에 띄게
const SIG: [number, string, number][] = [
  [100, "--sig-100", 2.5],
  [40, "--sig-40", 2],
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

  // 오늘 봉 (장중 실시간): 국내는 키움 업종현재가 20초마다, 미국은 야후 1분마다. 서버가 준 날짜(day)가 마지막 일봉보다 뒤일 때만 붙인다
  const [live, setLive] = useState<(Bar & { key: string; at: string }) | null>(null);
  const lastT = bars?.[bars.length - 1]?.t;
  useEffect(() => {
    if (!lastT) return;
    const kr = ixKey === "KOSPI" || ixKey === "KOSDAQ";
    const us = ixKey === "SP500" || ixKey === "NASDAQ";
    if (!kr && !us) return;
    let stop = false;
    type Q = { price: number | null; open?: number | null; high?: number | null; low?: number | null; day?: string | null; at?: string | null; time?: string | null };
    const pull = async () => {
      try {
        const q: Q | undefined = kr
          ? (await api<Record<string, Q>>("/api/live/index"))[ixKey]
          : (await api<{ items: Record<string, Q> }>("/api/live/global")).items[ixKey];
        if (stop || !q || !q.price || !q.day || q.day <= lastT) return false;
        const c = q.price;
        setLive((prev) => {
          const same = prev && prev.key === ixKey && prev.t === q.day;
          const o = q.open ?? (same ? prev.o : c);
          return {
            key: ixKey,
            t: q.day!,
            o,
            h: Math.max(q.high ?? c, c, o, same ? prev.h : c),
            l: Math.min(q.low ?? c, c, o, same ? prev.l : c),
            c,
            at: new Date().toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
          };
        });
        return true;
      } catch {
        return false;
      }
    };
    let timer: ReturnType<typeof setInterval> | null = null;
    pull().then((ok) => {
      if (!stop && ok) timer = setInterval(pull, kr ? 20_000 : 60_000); // 장중일 때만 계속 (주말·장 전에는 한 번 묻고 끝)
    });
    return () => {
      stop = true;
      if (timer) clearInterval(timer);
    };
  }, [ixKey, lastT]);
  const liveBar = live && live.key === ixKey && lastT && live.t > lastT ? live : null;
  const allBars = bars && liveBar ? [...bars, liveBar] : bars;
  const allRef = useRef<Bar[] | null>(null);
  useEffect(() => {
    allRef.current = allBars;
  });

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
      handleScroll: { vertTouchDrag: false }, // 위아래로 미는 건 페이지 스크롤에 양보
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
    const sig = ixKey === "KOSPI";
    const lines: [number, string, number][] = sig ? [[20, "--ma-20", 1], ...SIG] : MAS.map(([n, c]) => [n, c, 1]);
    for (const [n, c, w] of lines) {
      const v = sma(closes, n);
      const s = chart.addSeries(LineSeries, {
        color: cssVar(c),
        lineWidth: w as 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      s.setData(bars.map((b, i) => (v[i] == null ? { time: b.t as Time } : { time: b.t as Time, value: v[i] as number })));
    }
    const find = (t: unknown) => (allRef.current ?? bars).find((b) => b.t === String(t)) ?? null;
    chart.subscribeCrosshairMove((p) => setHover(p.time ? find(p.time) : null));
    chart.subscribeClick((p) => {
      if (p.time) setPinned(find(p.time));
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
  }, [bars, ixKey]);

  // 오늘 봉을 차트에 (마지막 봉만 갈아 끼움 — 차트를 새로 만들지 않음)
  useEffect(() => {
    const pr = pinRef.current;
    if (!pr || !liveBar) return;
    try {
      pr.candles.update({ time: liveBar.t as Time, open: liveBar.o, high: liveBar.h, low: liveBar.l, close: liveBar.c });
    } catch {}
  }, [liveBar, bars]);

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
    const b = pinned ? (allBars ?? bars).find((x) => x.t === pinned.t) : undefined;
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
    // eslint-disable-next-line react-hooks/exhaustive-deps -- allBars 는 bars·liveBar 에서 나옴
  }, [pinned, bars, liveBar, color]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !bars) return;
    const right = bars.length - 1;
    if (span === 0) chart.timeScale().fitContent();
    else chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, right - span), to: right + 1 });
  }, [span, bars]);

  const last = allBars?.[allBars.length - 1];
  const shown = hover ?? pinned ?? last;
  const i = shown && allBars ? allBars.findIndex((b) => b.t === shown.t) : -1;
  const prev = i > 0 && allBars ? allBars[i - 1].c : null;
  const chg = shown && prev ? (shown.c / prev - 1) * 100 : null;

  return (
    <section className={bare ? "space-y-2" : "space-y-2 rounded-xl border border-border bg-card p-3"}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="flex items-center gap-1.5 font-semibold">
          <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: color }} />
          {name} 일봉
          {liveBar && <span className="text-[11px] font-normal text-accent">● 실시간 {live?.at}</span>}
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
          {(ixKey === "KOSPI" ? ([[20, "--ma-20", 1], ...SIG] as [number, string, number][]) : MAS.map(([n, c]) => [n, c, 1] as [number, string, number])).map(
            ([n, c, w]) => (
              <span key={n} className={`flex items-center gap-1 ${w > 1 ? "font-semibold" : ""}`} style={w > 1 ? { color: `var(${c})` } : undefined}>
                <span className="inline-block w-3 rounded" style={{ background: `var(${c})`, height: w > 1 ? 3 : 2 }} />
                {n}일{w > 1 ? (n === 100 ? " 사는 선" : " 파는 선") : ""}
              </span>
            ),
          )}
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
        {/* 두 손가락으로 차트만 확대 · 한 손가락 위아래는 페이지 스크롤 · 좌우는 차트 이동 */}
        <div ref={box} className="h-72 w-full fold:h-80" style={{ touchAction: "pan-y" }} />
      </div>
      <Explain label="자료">
        <p className="text-[11px] text-faint">종가는 연도별 분석과 같은 값, 시가·고가·저가는 야후 일봉. 장중에는 오늘 봉을 실시간으로 그려요 (국내: 키움 20초마다 · 미국: 야후 1분마다, 지연될 수 있음). 장 마감 뒤 공식 값으로 바뀝니다.</p>
      </Explain>
    </section>
  );
}
