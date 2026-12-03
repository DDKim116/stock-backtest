"use client";

import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import type { AutoView } from "@/lib/auto";
import type { Trade } from "@/lib/types";
import { Explain, InfoButton, InfoGroup } from "./ui/Info";

// 매매 → 키움 자동 → 달력: 날마다 실현 손익(판 종목) · 매수·매도 건수, 날짜를 누르면 그날 상세.
// 숫자는 홈의 손익 그래프(PnlChart)와 같은 /api/auto/daily — 실제 계좌 수수료·세금을 뺀 손익.

export interface DailyItem {
  code: string;
  name: string;
  strategy_id: number | null;
  reason: string | null;
  ret: number | null;
  pnl: number;
  entry_date: string;
  slip?: number | null;
  id?: number;
  entry_price?: number;
  exit_price?: number | null;
  qty?: number;
}
export interface DailyDay {
  date: string;
  pnl: number;
  gross?: number;
  cost?: number;
  items: DailyItem[];
}
export interface DailyBuy {
  date: string;
  id: number;
  plan_id: number | null;
  code: string;
  name: string;
  qty: number;
  entry_price: number;
  strategy_id: number | null;
  status: string;
}
export interface Daily {
  days: DailyDay[];
  equity: { date: string; assets: number }[];
  start?: string | null;
  buys?: DailyBuy[];
  holidays?: string[];
  etf_days?: EtfDay[]; // 노는 돈 ETF 실현 손익 (v2b 와 따로)
}
export interface EtfDay {
  date: string;
  pnl: number;
  items: { id: number; qty: number; amount: number; pnl: number; ret: number | null; reason: string }[];
}
const START = 50_000_000; // 모의투자 계좌 시작 금액 (손익 그래프와 같음)
const WD = ["일", "월", "화", "수", "목", "금", "토"];

// 그날 매매 하나 (차트로 열 때·이전/다음에 쓴다)
export type CalEntry = { kind: "sell"; date: string; it: DailyItem } | { kind: "buy"; date: string; b: DailyBuy };

export const kstToday = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
const pad = (n: number) => String(n).padStart(2, "0");
const mdText = (d: string) => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
// +12만 / −3.4만 / +1.2억 (부호를 늘 붙여 색만으로 구분하지 않게)
export function manS(v: number): string {
  const a = Math.abs(v);
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  if (a >= 1e8) return `${sign}${(a / 1e8).toLocaleString("ko-KR", { maximumFractionDigits: 2 })}억`;
  if (a >= 1e5) return `${sign}${Math.round(a / 1e4).toLocaleString("ko-KR")}만`;
  if (a === 0) return "0";
  return `${sign}${(a / 1e4).toLocaleString("ko-KR", { maximumFractionDigits: 1 })}만`;
}
const won = (v: number) => `${Math.round(v).toLocaleString("ko-KR")}원`;
const tone = (v: number) => (v > 0 ? "text-up" : v < 0 ? "text-down" : "text-muted");

// 달력 보기를 켤 때 받고, 장중(평일 09:00~15:40)에는 90초마다, 탭으로 돌아오면 다시 받는다
export function useDaily(on: boolean): Daily | null {
  const [d, setD] = useState<Daily | null>(null);
  useEffect(() => {
    if (!on) return;
    let stop = false;
    const load = () =>
      api<Daily>("/api/auto/daily").then(
        (r) => !stop && setD(r),
        (): void => {
          if (!stop) setD((x) => x ?? { days: [], equity: [] });
        },
      );
    load();
    const t = setInterval(() => {
      const p = Object.fromEntries(
        new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", weekday: "short", hour12: false })
          .formatToParts(new Date())
          .map((x) => [x.type, x.value]),
      );
      const hm = `${p.hour}:${p.minute}`;
      if (document.visibilityState === "visible" && p.weekday !== "Sat" && p.weekday !== "Sun" && hm >= "09:00" && hm <= "15:40") load();
    }, 90_000);
    const onVis = () => document.visibilityState === "visible" && load();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      stop = true;
      clearInterval(t);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [on]);
  return d;
}

// 날짜별로 묶기 + 누적 손익
function useIndex(data: Daily | null) {
  return useMemo(() => {
    const sells = new Map<string, DailyDay>();
    const buys = new Map<string, DailyBuy[]>();
    for (const d of data?.days ?? []) sells.set(d.date, d);
    for (const b of data?.buys ?? []) buys.set(b.date, [...(buys.get(b.date) ?? []), b]);
    const eq = new Map((data?.equity ?? []).map((e) => [e.date, e.assets]));
    const hol = new Set(data?.holidays ?? []);
    const etf = new Map((data?.etf_days ?? []).map((d) => [d.date, d]));
    const cumAt = (date: string) => {
      let v = 0;
      for (const d of data?.days ?? []) if (d.date <= date) v += d.pnl;
      return v;
    };
    return { sells, buys, eq, hol, cumAt, etf };
  }, [data]);
}

// 달 이동 · 계좌 · 이달 요약 · 달력 칸
export function CalendarMonth({
  data,
  month,
  setMonth,
  day,
  setDay,
  onFlash,
}: {
  data: Daily | null;
  month: string; // YYYY-MM
  setMonth: (m: string) => void;
  day: string | null;
  setDay: (d: string | null) => void;
  onFlash: (m: string) => void;
}) {
  const idx = useIndex(data);
  const [acct, setAcct] = useState<"mock" | "sum">("mock");
  const today = kstToday();
  const [y, m] = month.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1));
  const nDays = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = first.getUTCDay(); // 일요일 = 0
  const cells: (string | null)[] = [...Array(lead).fill(null), ...Array.from({ length: nDays }, (_, i) => `${month}-${pad(i + 1)}`)];
  while (cells.length % 7) cells.push(null);
  const shift = (k: number) => {
    const t = new Date(Date.UTC(y, m - 1 + k, 1));
    setMonth(`${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}`);
  };
  const monthDays = (data?.days ?? []).filter((d) => d.date.startsWith(month));
  const items = monthDays.flatMap((d) => d.items);
  const sum = monthDays.reduce((s, d) => s + d.pnl, 0);
  const wins = items.filter((x) => x.pnl > 0).length;
  const worst = monthDays.reduce<DailyDay | null>((w, d) => (d.pnl < 0 && (!w || d.pnl < w.pnl) ? d : w), null);
  const maxAbs = Math.max(1, ...monthDays.map((d) => Math.abs(d.pnl)));
  const thisMonth = today.slice(0, 7);
  const etfMonth = (data?.etf_days ?? []).filter((d) => d.date.startsWith(month));
  const etfSum = etfMonth.reduce((s, d) => s + d.pnl, 0);

  return (
    <InfoGroup>
      <section className="space-y-3 rounded-xl border border-border bg-card p-3" aria-label="매매 달력">
        <div className="flex items-center gap-1">
          <button type="button" onClick={() => shift(-1)} aria-label="이전 달" className="flex h-10 w-10 items-center justify-center rounded-lg text-lg text-muted">
            ‹
          </button>
          <h3 className="tabular min-w-0 flex-1 text-center font-bold" aria-live="polite">
            {y}년 {m}월
          </h3>
          <button type="button" onClick={() => shift(1)} aria-label="다음 달" className="flex h-10 w-10 items-center justify-center rounded-lg text-lg text-muted">
            ›
          </button>
          {month !== thisMonth && (
            <button type="button" onClick={() => setMonth(thisMonth)} className="min-h-9 shrink-0 rounded-lg border border-border px-2.5 text-xs">
              이번 달
            </button>
          )}
          <InfoButton label="매매 달력" />
        </div>
        <div className="flex gap-1 text-xs" role="group" aria-label="계좌">
          {(
            [
              ["mock", "모의", true],
              ["real", "실전", false],
              ["sum", "합계", true],
            ] as const
          ).map(([k, l, ready]) => (
            <button
              key={k}
              type="button"
              aria-pressed={ready ? acct === k : false}
              aria-disabled={!ready || undefined}
              onClick={() => (ready ? setAcct(k) : onFlash("실전 계좌 달력은 준비 중이에요 · 지금은 모의투자만 있어요"))}
              className={`min-h-8 rounded-full px-3 ${
                ready && acct === k ? "bg-accent-chip font-semibold text-on-accent-chip" : ready ? "border border-border text-muted" : "border border-dashed border-border text-faint"
              }`}
            >
              {l}
              {!ready && <span className="sr-only"> (준비 중)</span>}
            </button>
          ))}
          {acct === "sum" && <span className="self-center text-[11px] text-faint">합계 = 모의 (실전 준비 중)</span>}
        </div>
        <Explain label="매매 달력">
          <p className="text-[11px] text-faint">
            칸의 숫자 = 그날 판 종목의 실현 손익 (실거래 수수료 0.015%·거래세 0.20%를 뺀 값, 홈 손익 그래프와 같음) · 진할수록 크게 벌거나 잃은 날 · 매수는 체결한 날에 셉니다 ·
            승률은 직접 매도까지 넣고 수수료·세금을 뺀 손익으로 세서, &apos;오늘&apos;의 전략대로 청산 수익 건수(직접 매도 빼고, 수수료·세금 전)와 다를 수 있어요
          </p>
        </Explain>

        {/* 이달 요약 */}
        <dl className="tabular grid grid-cols-2 gap-1.5 text-center">
          {(
            [
              ["이달 실현 손익", data ? manS(sum) : "–", tone(sum)],
              ["승률", items.length ? `${Math.round((wins / items.length) * 100)}% (${wins}/${items.length})` : "–", ""],
              ["청산", `${items.length}건`, ""],
              ["가장 나빴던 날", worst ? `${mdText(worst.date)} ${manS(worst.pnl)}` : "없음", worst ? "text-down" : ""],
            ] as [string, string, string][]
          ).map(([k, val, cls]) => (
            <div key={k} className="min-w-0 rounded-lg bg-background px-1 py-1.5">
              <dt className="truncate text-[11px] text-muted">{k}</dt>
              <dd className={`truncate text-sm font-semibold ${cls}`}>{val}</dd>
            </div>
          ))}
        </dl>
        {etfMonth.length > 0 && (
          <p className="tabular -mt-1.5 flex justify-between rounded-lg bg-background px-2 py-1.5 text-xs">
            <span>
              노는 돈 ETF 실현 <span className="text-faint">· 위 숫자와 따로</span>
            </span>
            <b className={tone(etfSum)}>{manS(etfSum)}</b>
          </p>
        )}

        {/* 달력 (일~토) */}
        <div>
          <div className="grid grid-cols-7 text-center text-[11px] text-muted" aria-hidden>
            {WD.map((w, i) => (
              <span key={w} className={`py-1 ${i === 0 || i === 6 ? "text-faint" : ""}`}>
                {w}
              </span>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-0.5">
            {cells.map((date, i) => {
              if (!date) return <span key={`e${i}`} aria-hidden />;
              const wd = i % 7;
              const weekend = wd === 0 || wd === 6;
              const hol = idx.hol.has(date);
              const s = idx.sells.get(date);
              const nb = idx.buys.get(date)?.length ?? 0;
              const ne = idx.etf.get(date)?.items.length ?? 0;
              const ns = s?.items.length ?? 0;
              const pnl = s?.pnl ?? null;
              const on = day === date;
              const isToday = date === today;
              // 진하기: 손익 크기에 따라 8~45% (글자는 본문색이라 두 테마 모두 7:1 이상)
              const bg =
                pnl != null && pnl !== 0
                  ? `color-mix(in srgb, var(${pnl > 0 ? "--up" : "--down"}) ${Math.round(8 + (Math.abs(pnl) / maxAbs) * 37)}%, var(--card))`
                  : undefined;
              const label = `${+date.slice(5, 7)}월 ${+date.slice(8)}일 ${WD[wd]}요일${hol ? " 휴장" : ""} · ${
                ns || nb ? `${pnl != null ? `실현 손익 ${manS(pnl)} · ` : ""}매수 ${nb} · 매도 ${ns}` : "매매 없음"
              }${ne ? ` · ETF 매도 ${ne}` : ""}`;
              return (
                <button
                  key={date}
                  type="button"
                  onClick={() => setDay(on ? null : date)}
                  aria-pressed={on}
                  aria-label={label}
                  aria-current={isToday ? "date" : undefined}
                  className={`relative flex min-h-[3.6rem] min-w-0 flex-col items-stretch rounded-md border px-0.5 py-0.5 text-left ${
                    on ? "border-accent ring-2 ring-accent" : isToday ? "border-accent" : "border-transparent"
                  } ${!bg && (weekend || hol) && !ns && !nb ? "opacity-55" : ""}`}
                  style={{ background: bg ?? (weekend || hol ? "transparent" : "var(--background)") }}
                >
                  <span className={`tabular text-[11px] leading-tight ${weekend || hol ? "text-faint" : "text-muted"} ${isToday ? "font-bold text-accent" : ""}`}>
                    {+date.slice(8)}
                    {hol && <span className="ml-0.5 text-[9px]">휴장</span>}
                  </span>
                  {pnl != null && (
                    <span className="tabular truncate text-center text-[11px] font-semibold leading-tight text-foreground">{manS(pnl)}</span>
                  )}
                  {(nb > 0 || ns > 0 || ne > 0) && (
                    <span className="tabular mt-auto text-center text-[9px] leading-tight text-muted">
                      {nb > 0 && <span className="block">매수 {nb}</span>}
                      {ns > 0 && <span className="block">매도 {ns}</span>}
                      {ne > 0 && <span className="block">ETF</span>}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
        {!data && <p className="text-xs text-muted">불러오는 중…</p>}
      </section>
    </InfoGroup>
  );
}

// 고른 날 상세: 그날 손익 · 누적 손익 · 그날 마감 계좌 · 매도 목록 · 매수 목록
export function CalendarDay({
  data,
  day,
  v,
  onClear,
  onOpen,
}: {
  data: Daily | null;
  day: string | null;
  v: AutoView;
  onClear: () => void;
  onOpen: (list: CalEntry[], at: number) => void;
}) {
  const idx = useIndex(data);
  if (!day)
    return (
      <section className="rounded-xl border border-border bg-card p-4 text-sm text-muted" aria-label="고른 날">
        날짜를 누르면 그날 매수·매도한 종목, 손익, 누적 손익이 여기에 나와요.
      </section>
    );
  const s = idx.sells.get(day);
  const buys = idx.buys.get(day) ?? [];
  const etf = idx.etf.get(day);
  const cum = idx.cumAt(day);
  const eq = idx.eq.get(day);
  const wd = new Date(day + "T00:00:00Z").getUTCDay();
  const color = (sid: number | null) => v.strategies.find((x) => x.id === sid)?.color ?? "var(--faint)";
  const list: CalEntry[] = [
    ...(s?.items ?? []).map((it) => ({ kind: "sell" as const, date: day, it })),
    ...buys.map((b) => ({ kind: "buy" as const, date: day, b })),
  ];
  return (
    <section className="space-y-3 rounded-xl border border-border bg-card p-4" aria-label={`${+day.slice(5, 7)}월 ${+day.slice(8)}일 매매`}>
      <div className="flex items-start gap-2">
        <h3 className="min-w-0 flex-1 text-lg font-bold">
          {+day.slice(5, 7)}월 {+day.slice(8)}일 ({WD[wd]})
          {idx.hol.has(day) && <span className="ml-2 text-xs font-normal text-faint">휴장</span>}
        </h3>
        <button type="button" onClick={onClear} aria-label="날짜 선택 해제" className="-mr-2 -mt-2 flex h-10 w-10 shrink-0 items-center justify-center text-muted">
          ✕
        </button>
      </div>
      <dl className="tabular grid grid-cols-3 gap-1.5 text-center">
        {(
          [
            ["그날 실현 손익", s ? manS(s.pnl) : "0", tone(s?.pnl ?? 0)],
            ["누적 손익", manS(cum), tone(cum)],
            ["마감 계좌", eq != null ? `${Math.round(eq / 1e4).toLocaleString("ko-KR")}만` : "–", ""],
          ] as [string, string, string][]
        ).map(([k, val, cls]) => (
          <div key={k} className="min-w-0 rounded-lg bg-background px-1 py-1.5">
            <dt className="truncate text-[11px] text-muted">{k}</dt>
            <dd className={`truncate text-base font-semibold ${cls}`}>{val}</dd>
          </div>
        ))}
      </dl>
      <p className="tabular text-[11px] text-faint">
        실거래 기준 계좌 {Math.round((START + cum) / 1e4).toLocaleString("ko-KR")}만 (시작 5,000만 + 그날까지 판 손익)
        {eq != null && " · 마감 계좌 = 키움 모의투자 장 마감 금액"}
      </p>

      <div>
        <h4 className="mb-1 text-sm font-semibold">
          매도 <span className="tabular text-muted">{s?.items.length ?? 0}</span>
        </h4>
        {!s ? (
          <p className="text-xs text-faint">이날 판 종목이 없어요</p>
        ) : (
          <ul className="divide-y divide-border">
            {s.items.map((it, i) => (
              <li key={`${it.code}-${i}`}>
                <button
                  type="button"
                  onClick={() => onOpen(list, i)}
                  className="grid min-h-11 w-full grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3 py-1.5 text-left text-sm"
                >
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: color(it.strategy_id) }} aria-hidden />
                    <span className="truncate">{it.name}</span>
                    <span className="shrink-0 text-[11px] text-faint">
                      {it.reason} · {mdText(it.entry_date)} 매수
                    </span>
                  </span>
                  <span className={`tabular text-xs ${tone(it.ret ?? 0)}`}>{it.ret == null ? "–" : `${it.ret > 0 ? "+" : ""}${it.ret.toFixed(1)}%`}</span>
                  <span className={`tabular text-right font-semibold ${tone(it.pnl)}`}>{manS(it.pnl)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h4 className="mb-1 text-sm font-semibold">
          매수 <span className="tabular text-muted">{buys.length}</span>
        </h4>
        {buys.length === 0 ? (
          <p className="text-xs text-faint">이날 산 종목이 없어요</p>
        ) : (
          <ul className="divide-y divide-border">
            {buys.map((b, i) => (
              <li key={b.id}>
                <button
                  type="button"
                  onClick={() => onOpen(list, (s?.items.length ?? 0) + i)}
                  className="grid min-h-11 w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-3 py-1.5 text-left text-sm"
                >
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: color(b.strategy_id) }} aria-hidden />
                    <span className="truncate">{b.name}</span>
                    <span className="shrink-0 text-[11px] text-faint">{b.status === "closed" ? "판 종목" : "보유 중"}</span>
                  </span>
                  <span className="tabular text-right text-xs text-muted">
                    {b.qty.toLocaleString("ko-KR")}주 · {won(b.entry_price)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {etf && (
        <div>
          <h4 className="mb-1 text-sm font-semibold">
            노는 돈 ETF 매도 <span className="tabular text-muted">{etf.items.length}</span>
            <span className={`tabular ml-2 text-xs font-normal ${tone(etf.pnl)}`}>{manS(etf.pnl)}</span>
          </h4>
          <ul className="divide-y divide-border">
            {etf.items.map((it) => (
              <li key={it.id} className="grid min-h-11 grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3 py-1.5 text-sm">
                <span className="min-w-0 truncate text-xs text-muted">
                  {it.qty.toLocaleString("ko-KR")}주 · {it.reason}
                </span>
                <span className={`tabular text-xs ${tone(it.ret ?? 0)}`}>{it.ret == null ? "–" : `${it.ret > 0 ? "+" : ""}${it.ret.toFixed(1)}%`}</span>
                <span className={`tabular text-right font-semibold ${tone(it.pnl)}`}>{manS(it.pnl)}</span>
              </li>
            ))}
          </ul>
          <p className="mt-1 text-[11px] text-faint">그날 실현·누적 손익(위)에는 안 들어가요 · v2b 와 따로</p>
        </div>
      )}
    </section>
  );
}

// 차트로 열 거래 (매도: 매수~매도 / 매수: 매수만)
export function entryTrade(e: CalEntry): Trade {
  if (e.kind === "sell") {
    const it = e.it;
    const outcome = it.reason === "목표" ? "목표도달" : (it.reason ?? "청산");
    return {
      code: it.code, name: it.name, market: "", signal_date: it.entry_date, signal_close: null, limit: null,
      fill_date: it.entry_date, fill_price: it.entry_price ?? null, outcome, outcome_opt: outcome, uncertain: false,
      exit_date: e.date, exit_price: it.exit_price ?? null, days: null, ret: it.ret, ret_opt: it.ret, mfe: null, mae: null,
    };
  }
  const b = e.b;
  const outcome = b.status === "closed" ? "청산" : "진행중";
  return {
    code: b.code, name: b.name, market: "", signal_date: b.date, signal_close: null, limit: null,
    fill_date: b.date, fill_price: b.entry_price, outcome, outcome_opt: outcome, uncertain: false,
    exit_date: null, exit_price: null, days: null, ret: null, ret_opt: null, mfe: null, mae: null,
  };
}

// 전체 화면 차트 아래: 그 거래 요약 + 이전/다음 (그날 목록 안에서)
export function EntryFooter({ list, at, go }: { list: CalEntry[]; at: number; go: (d: -1 | 1) => void }) {
  const e = list[at];
  const rows: [string, string, string?][] =
    e.kind === "sell"
      ? [
          ["매도", `${e.it.reason ?? "–"} ${mdText(e.date)}`],
          ["수익", e.it.ret == null ? "–" : `${e.it.ret > 0 ? "+" : ""}${e.it.ret.toFixed(2)}%`, tone(e.it.ret ?? 0)],
          ["손익 (실거래)", manS(e.it.pnl), tone(e.it.pnl)],
          ["수량", e.it.qty != null ? `${e.it.qty.toLocaleString("ko-KR")}주` : "–"],
        ]
      : [
          ["매수", mdText(e.date)],
          ["가격", won(e.b.entry_price)],
          ["수량", `${e.b.qty.toLocaleString("ko-KR")}주`],
          ["지금", e.b.status === "closed" ? "판 종목" : "보유 중"],
        ];
  return (
    <div className="space-y-2 border-t border-border bg-card px-3 pb-2 pt-2.5 fold:px-4">
      <dl className="tabular grid grid-cols-4 gap-1 text-center">
        {rows.map(([k, val, cls]) => (
          <div key={k} className="min-w-0 rounded-lg bg-background px-1 py-1.5">
            <dt className="truncate text-[11px] text-muted">{k}</dt>
            <dd className={`truncate text-sm font-semibold ${cls ?? ""}`}>{val}</dd>
          </div>
        ))}
      </dl>
      <div className="flex items-center gap-2">
        <button type="button" disabled={at <= 0} onClick={() => go(-1)} className="min-h-11 rounded-lg border border-border px-3 text-sm disabled:opacity-40">
          ‹ 이전 종목
        </button>
        <span className="tabular text-xs text-muted">
          {at + 1}/{list.length} · {mdText(e.date)} 매매
        </span>
        <button type="button" disabled={at >= list.length - 1} onClick={() => go(1)} className="min-h-11 rounded-lg border border-border px-3 text-sm disabled:opacity-40">
          다음 종목 ›
        </button>
      </div>
    </div>
  );
}
