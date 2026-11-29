"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api } from "@/lib/api";
import { pct, retClass } from "@/lib/format";
import { type AutoView, heldDays, pnlOf, type Position as Pos, stratOf, wonShort } from "@/lib/auto";
import type { Spec, Trade } from "@/lib/types";
import { useBackClose } from "@/lib/useBackClose";
import { Upcoming } from "./Calendar";
import MarketPulse from "./MarketPulse";
import { Explain, InfoButton, InfoGroup, Swap } from "./ui/Info";
import PnlChart from "./PnlChart";
import TradeChart from "./TradeChart";

interface Quote {
  price: number;
  change_pct: number | null;
}
interface IndexQ {
  price: number;
  change: number | null;
  change_pct: number | null;
}
interface Account {
  cash: { orderable: number | null };
  balance: { assets: number | null; pnl: number | null; ret: number | null };
}
interface RealAccount {
  saved: boolean;
  error?: string;
  at?: string;
  cash?: { deposit: number | null; orderable: number | null };
  balance?: { assets: number | null; total_eval: number | null; pnl: number | null; ret: number | null; holdings: { code: string; name: string; qty: number; avg_price: number; price: number; pnl: number | null; ret: number | null }[] };
}
interface Daily {
  days: { date: string; pnl: number }[];
  equity: { date: string; assets: number }[];
  start?: string | null;
  holidays?: string[];
}
// 실전 보유 차트용 빈 전략 (내 체결만 보는 모드라 전략 표시는 그리지 않음)
const NO_SPEC = { signal: "", exit: { exit_signal: "" }, entry: { type: "next_open", price: "" } } as unknown as Spec;
interface Pulse {
  kr?: { available: boolean; score?: number | null; label?: string };
  us?: { available: boolean; value?: number; label?: string };
}
const START = 50_000_000; // 모의투자 계좌 시작 금액 (손익 그래프와 같음)
interface WatchView {
  settings: { strategy_ids: number[] };
  items: { kind: string }[];
}

const won = (v: number | null | undefined) => (v == null ? "–" : Math.round(v).toLocaleString("ko-KR"));
const man = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v / 10000).toLocaleString("ko-KR")}만`);
const md = (d?: string | null) => (d ? `${+d.slice(5, 7)}/${+d.slice(8, 10)}` : "–");

function kstNow() {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", weekday: "short", hour12: false,
    }).formatToParts(new Date()).map((x) => [x.type, x.value]),
  );
  return { date: `${p.year}-${p.month}-${p.day}`, hm: `${p.hour === "24" ? "00" : p.hour}:${p.minute}`, wd: p.weekday as string };
}
const WD: Record<string, string> = { Mon: "월", Tue: "화", Wed: "수", Thu: "목", Fri: "금", Sat: "토", Sun: "일" };
// 정적 내보내기 HTML 은 빌드한 날의 날짜로 그려져 있다. 날짜·시각 글자는 화면이 붙은 뒤에만 그려야
// 다른 날 열었을 때 React 가 '글자 다름'(#418)으로 문서 전체를 새로 그리며 밝게/어둡게 설정을 지우는 일이 없다.
const noop = () => () => {};
const useHydrated = () => useSyncExternalStore(noop, () => true, () => false);

function session(hm: string, wd: string): string {
  if (wd === "Sat" || wd === "Sun") return "휴장";
  if (hm < "09:00") return "장 전";
  if (hm < "15:30") return "장중";
  return "장 마감";
}

// 다음 자동 일정 (휴장일 목록까지는 보지 않음)
function nextEvent(hm: string, wd: string, approve: boolean): [string, string] {
  if (wd === "Sat" || wd === "Sun") return ["월 08:50", "매수 주문 · 목표가 다시 걸기"];
  const ev: [string, string][] = [
    ...(approve ? ([["08:45", "매수 후보 승인 마감"]] as [string, string][]) : []),
    ["08:50", "매수 주문 · 목표가 다시 걸기"],
    ["09:00", "장 시작 · 손절 감시"],
    ["14:30", "보유기간 만료 매도"],
    ["15:50", "다음 거래일 매수 후보 계산"],
  ];
  const n = ev.find(([t]) => t > hm);
  return n ?? [wd === "Fri" ? "월 08:50" : "내일 08:50", "매수 주문 · 목표가 다시 걸기"];
}

function asTrade(p: Pos): Trade {
  const outcome = p.status === "closed" ? (p.exit_reason === "목표" ? "목표도달" : (p.exit_reason ?? "청산")) : "진행중";
  return {
    code: p.code, name: p.name, market: "", signal_date: p.signal_date ?? p.entry_date, signal_close: null, limit: p.limit_price,
    fill_date: p.entry_date, fill_price: p.entry_price, outcome, outcome_opt: outcome, uncertain: false,
    exit_date: p.exit_date, exit_price: p.exit_price, days: null, ret: p.ret, ret_opt: p.ret, mfe: null, mae: null,
  };
}

// 홈 '오늘': 자동 매매 현황·보유 종목 실시간·다음 일정·지수·실시간 감시를 한 화면에
export default function Today({
  onGo,
  onTradeCalendar,
  newsCount,
}: {
  onGo: (tab: "auto" | "paper" | "run" | "market" | "calendar") => void;
  onTradeCalendar?: (date: string) => void; // 손익 막대에서 고른 날 → 매매 탭 달력
  newsCount: number;
}) {
  const [auto, setAuto] = useState<AutoView | null>(null);
  const [acct, setAcct] = useState<Account | null>(null);
  const [real, setReal] = useState<RealAccount | null>(null);
  const [daily, setDaily] = useState<Daily | null>(null);
  const [pulse, setPulse] = useState<Pulse | null>(null);
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [index, setIndex] = useState<Record<string, IndexQ> | null>(null);
  const [watch, setWatch] = useState<WatchView | null>(null);
  const [at, setAt] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [now, setNow] = useState(kstNow);
  const [chart, setChart] = useState<{ trade: Trade; spec: Spec; real?: boolean } | null>(null);
  const lastLoad = useRef(0); // 장 밖 2분에 한 번
  const lastDaily = useRef(0); // 손익 기록은 90초에 한 번
  const closeChart = useCallback(() => setChart(null), []);
  const back = useBackClose(!!chart, closeChart);

  const load = useCallback(async () => {
    lastLoad.current = Date.now();
    setNow(kstNow());
    try {
      const a = await api<AutoView>("/api/auto");
      setAuto(a);
      setErr(null);
      const codes = a.positions.filter((p) => p.status !== "closed").map((p) => p.code);
      const live = a.key_saved;
      const jobs: Promise<unknown>[] = [
        api<WatchView>("/api/watch").then(setWatch, () => {}),
        ...(Date.now() - lastDaily.current >= 90_000
          ? [api<Daily>("/api/auto/daily").then((d) => {
              lastDaily.current = Date.now();
              setDaily(d);
            }, () => {})]
          : []),
        api<Pulse>("/api/pulse").then(setPulse, () => {}),
        // 실전 계좌는 읽기만 (서버가 3분에 한 번만 키움을 부른다)
        api<RealAccount>("/api/real/account").then(setReal, () => setReal({ saved: false })),
      ];
      if (live) {
        jobs.push(api<Record<string, IndexQ>>("/api/live/index").then(setIndex, () => {}));
        jobs.push(api<Account>("/api/auto/account").then(setAcct, () => {}));
        if (codes.length) jobs.push(api<Record<string, Quote>>(`/api/live/quote?codes=${codes.join(",")}`).then(setQuotes, () => {}));
      }
      await Promise.all(jobs);
      setAt(kstNow().hm);
    } catch (e) {
      setErr((e as Error).message);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 처음 한 번 + 장중 20초 / 그 밖 2분마다
    load();
    const t = setInterval(() => {
      const n = kstNow();
      const open = session(n.hm, n.wd) === "장중";
      if (open || Date.now() - lastLoad.current >= 115_000) load();
    }, 20_000);
    return () => clearInterval(t);
  }, [load]);

  const hydrated = useHydrated();
  // 장이 서는 날인지 (주말·KRX 휴장일 제외 — 휴장일은 서버 목록)
  const tradingDay = now.wd !== "Sat" && now.wd !== "Sun" && !(daily?.holidays ?? []).includes(now.date);
  const sess = tradingDay ? session(now.hm, now.wd) : "휴장";
  const active = (auto?.positions ?? []).filter((p) => p.status !== "closed");
  const closed = (auto?.positions ?? []).filter((p) => p.status === "closed").slice(0, 3);
  const waiting = (auto?.plans ?? []).filter((p) => p.status === "proposed");
  const approve = auto?.settings.mode === "approve";
  const [nextT, nextL] = nextEvent(now.hm, now.wd, approve);
  const watchN = watch?.items.length ?? 0;
  const color = (p: Pos) => (auto && stratOf(auto, p.strategy_id)?.color) || "var(--faint)";
  const open = (p: Pos) => {
    const st = auto && stratOf(auto, p.strategy_id);
    if (!st) return;
    back.push();
    setChart({ trade: asTrade(p), spec: st.spec });
  };
  const openReal = (h: { code: string; name: string; avg_price: number }) => {
    // 실전 보유는 앱 규칙(목표·손절) 밖이라 내 체결만 보는 모드로 연다 (모의 전략이 없어도 열림)
    back.push();
    setChart({
      trade: {
        code: h.code, name: h.name, market: "", signal_date: now.date, signal_close: null, limit: null, fill_date: null, fill_price: h.avg_price,
        outcome: "실전 보유", outcome_opt: "실전 보유", uncertain: false, exit_date: null, exit_price: null, days: null, ret: null, ret_opt: null, mfe: null, mae: null,
      },
      spec: NO_SPEC,
      real: true,
    });
  };

  // 모의 카드는 모두 키움 기준 (큰 숫자 = 키움 추정자산):
  // 오늘 손익 = 지금 추정자산 − 전 거래일 장 마감 금액(at_equity = 키움 추정자산 기록) · 누적 = 추정자산 ÷ 시작 5,000만 − 1
  // 장이 안 서는 날은 '지난 거래일' = 마지막 장 마감 − 그 전 장 마감
  const eq = (daily?.equity ?? []).filter((e) => e.date <= now.date);
  const lastEq = eq.at(-1);
  const prevClose = tradingDay ? (eq.filter((e) => e.date < now.date).at(-1)?.assets ?? null) : (eq.filter((e) => e.date < (lastEq?.date ?? "")).at(-1)?.assets ?? null);
  const mockAssets = acct?.balance.assets ?? null;
  const dayBase = tradingDay ? mockAssets : (lastEq?.assets ?? null);
  const mockToday = dayBase != null && prevClose != null ? dayBase - prevClose : null;
  const mockCum = mockAssets != null ? (mockAssets / START - 1) * 100 : null;

  // 누적 수익률(%) 선: 모의 = 시작 5천만 + 그날까지 판 손익(실거래 비용 뺀 값), 오늘은 들고 있는 종목 평가 포함.
  // 실전은 기록이 생기면 같은 모양으로 겹친다 (지금은 실전 주문이 막혀 있어 비어 있음)
  const mockLine = useMemo(() => {
    if (!daily) return [];
    const first = [daily.start, daily.days[0]?.date].filter(Boolean).sort()[0] as string | undefined;
    const pts: { date: string; v: number }[] = first ? [{ date: first, v: 0 }] : [];
    let c = 0;
    for (const d of daily.days) {
      c += d.pnl;
      pts.push({ date: d.date, v: (c / START) * 100 });
    }
    if (acct?.balance.pnl != null && pts.length) pts.push({ date: now.date, v: ((c + acct.balance.pnl) / START) * 100 });
    return pts.filter((p, i) => i === pts.length - 1 || pts[i + 1].date !== p.date);
  }, [daily, acct, now.date]);

  const banner = approve && waiting.length > 0 && auto?.plan_date && (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-2xl bg-accent-soft px-4 py-3">
      <span className="min-w-0">
        <span className="block font-bold text-accent">승인 대기 {waiting.length}종목</span>
        <span className="text-xs text-muted">
          모의 · {md(auto.plan_date)} 08:45 마감 · {waiting.slice(0, 3).map((p) => p.name).join(", ")}
          {waiting.length > 3 && ` 외 ${waiting.length - 3}`}
        </span>
      </span>
      <button type="button" onClick={() => onGo("auto")} className="min-h-11 shrink-0 rounded-xl bg-accent-fill px-5 text-sm font-bold text-on-accent">
        승인하기
      </button>
    </div>
  );

  const noPlan = !banner && auto?.last_plan && auto.last_plan.count === 0 && waiting.length === 0 && (
    <div className="rounded-xl border border-border bg-card px-4 py-3">
      <div className="font-semibold">{md(auto.last_plan.trade_date)} 매수 후보 없음</div>
      <div className="text-sm text-muted">
        {md(auto.last_plan.signal_date)} 장 마감 기준으로 v2b 신호가 없었어요 · 다음 후보는 장 마감 뒤 15:50쯤
      </div>
    </div>
  );

  // 실전 카드: 실전 주문은 아직 막혀 있다 (조회만)
  const rb = real?.balance;
  const realReady = !!real?.saved && !real.error && rb?.assets != null && rb.assets > 0;

  return (
    <div className="space-y-3">
      <header className="flex items-end justify-between gap-2">
        <div>
          <h2 className="text-2xl font-extrabold">오늘</h2>
          <div className="text-sm text-muted">{hydrated ? `${+now.date.slice(5, 7)}/${+now.date.slice(8)} (${WD[now.wd]}) · ${sess}` : " "}</div>
        </div>
        {auto && (
          <button
            type="button"
            onClick={() => onGo("auto")}
            className={`flex min-h-9 items-center gap-1.5 rounded-full border border-border px-3 text-xs ${auto.settings.enabled ? "text-accent" : "text-faint"}`}
          >
            <span className={`h-2 w-2 rounded-full ${auto.settings.enabled ? "bg-accent-fill" : "bg-faint"}`} />
            자동 매매 {auto.settings.enabled ? "켜짐" : "꺼짐"}
          </button>
        )}
      </header>

      {err && <p className="text-sm text-critical">⚠ {err}</p>}
      {banner || noPlan}

      {/* 폴드(37.5rem~): 왼쪽 계좌·그래프 / 오른쪽 보유·시장·일정 */}
      <div className="space-y-3 fold:grid fold:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] fold:items-start fold:gap-4 fold:space-y-0">
        <div className="min-w-0 space-y-3">
          {/* 계좌 두 장: 실전(꿀색) · 모의(라벤더) */}
          <div className="grid grid-cols-2 gap-2 fold:gap-3">
            <AccountCard
              kind="real"
              tag="실전"
              title="키움 실전"
              amount={realReady ? rb!.assets : null}
              empty={!real?.saved ? "실전 키 없음 · 준비 중" : real.error ? "조회 안 됨 · 준비 중" : "준비 중 · 실전 주문 막힘"}
              main={realReady ? { label: "평가", v: rb!.pnl } : null}
              lines={realReady ? [`보유 ${rb!.holdings.length}`, `현금 ${man(real!.cash?.orderable)}`] : []}
              note={realReady ? "조회만 · 실전 주문 막힘" : undefined}
            />
            <AccountCard
              kind="mock"
              tag="모의"
              title={auto?.strategies.length ? `자동 ${auto.strategies.map((x) => x.name).join(" · ")}` : "키움 모의투자"}
              amount={mockAssets}
              empty={auto && !auto.key_saved ? "키 없음 · 설정에서 연결" : "계좌 불러오는 중"}
              main={{ label: tradingDay ? "오늘" : "지난 거래일", v: mockToday }}
              lines={[
                mockCum != null ? `누적 ${mockCum >= 0 ? "+" : ""}${mockCum.toFixed(1)}%` : "누적 –",
                `보유 ${active.length}`,
                `현금 ${man(acct?.cash.orderable)}`,
              ]}
              note={at ? `${at} 기준` : undefined}
            />
          </div>
          {auto && !auto.key_saved && <p className="text-xs text-warning">설정 → 키움 연결에 키를 넣으면 실시간 값이 보입니다.</p>}

          <ReturnChart mock={mockLine} real={[]} realStart={null} />

          {auto && (
            <PnlChart
              assets={acct?.balance.assets ?? null}
              unrealized={acct?.balance.pnl ?? null}
              colorOf={(sid) => auto.strategies.find((x) => x.id === sid)?.color ?? "var(--faint)"}
              onCalendar={onTradeCalendar}
            />
          )}
        </div>

        <div className="min-w-0 space-y-3">
          {/* 보유: 모의 + 실전 */}
          <section className="rounded-2xl border border-border bg-card p-4" aria-label="보유 종목">
            <div className="flex items-baseline justify-between">
              <h3 className="font-bold">보유</h3>
              <span className="text-xs text-muted">
                {realReady && `실전 ${rb!.holdings.length} · `}모의 {active.length}
              </span>
            </div>
            {(sess === "장 마감" || sess === "장 전") && active.length > 0 && (
              <Swap
                label="현재가"
                className="mt-1 text-[11px] text-warning"
                short={<p>현재가는 시간외 값일 수 있어요 · 자동 매도는 정규장(09:00~15:30)에서만</p>}
              >
                <p>
                  지금 현재가는 장 마감 뒤 거래(시간외·넥스트레이드) 값일 수 있어요. 목표가·손절 자동 매도는 정규장(09:00~15:30)에서만 해요 — 다음 날 시가가 목표가 이상이면 시가에 팔려요.
                </p>
              </Swap>
            )}
            <div className="mt-1 divide-y divide-border">
              {active.length === 0 && !(realReady && rb!.holdings.length) && <p className="py-3 text-sm text-faint">보유 종목이 없습니다.</p>}
              {realReady &&
                rb!.holdings.map((h) => (
                  <button key={`r-${h.code}`} type="button" onClick={() => openReal(h)} className="grid min-h-12 w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2 py-2 text-left">
                    <AcctTag kind="real" />
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium">{h.name}</span>
                      <span className="tabular text-[11px] text-faint">
                        {h.qty.toLocaleString("ko-KR")}주 · {won(h.avg_price)} → {won(h.price)}
                      </span>
                    </span>
                    <span className={`tabular whitespace-nowrap text-right text-base font-extrabold ${retClass(h.ret)}`}>{pct(h.ret, 2, true)}</span>
                  </button>
                ))}
              {active.slice(0, 6).map((p) => {
                const q = quotes[p.code];
                const r = q ? (q.price / p.entry_price - 1) * 100 : null;
                const hold = (p as unknown as { hold_days?: number | null }).hold_days ?? stratOf(auto!, p.strategy_id)?.rules.hold ?? null;
                return (
                  <button key={p.id} type="button" onClick={() => open(p)} className="w-full py-2 text-left">
                    <span className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2">
                      <AcctTag kind="mock" />
                      <span className="min-w-0">
                        <span className="flex items-center gap-1.5 truncate text-sm font-medium">
                          <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: color(p) }} aria-hidden />
                          {p.name}
                        </span>
                        <span className="tabular text-[11px] text-faint">
                          {p.held ?? heldDays(p.entry_date, now.date)}일째{hold ? `/${hold}` : ""} · {won(p.entry_price)} → {q ? won(q.price) : "–"}
                          {p.status === "closing" ? ` · ${p.exit_reason} 매도 중` : ""}
                        </span>
                      </span>
                      <span className={`tabular whitespace-nowrap text-right text-base font-extrabold ${retClass(r)}`}>{pct(r, 2, true)}</span>
                    </span>
                    <StopTarget p={p} price={q?.price ?? null} />
                  </button>
                );
              })}
              {active.length > 6 && (
                <button type="button" onClick={() => onGo("auto")} className="min-h-10 w-full text-left text-xs text-accent">
                  외 {active.length - 6}종목 · 모두 보기
                </button>
              )}
            </div>
          </section>

          {/* 시장: 하늘색 칩 */}
          <button type="button" onClick={() => onGo("market")} className="block w-full rounded-2xl border border-border bg-card p-4 text-left" aria-label="시장 탭으로">
            <span className="block font-bold">시장</span>
            <span className="tabular mt-2 grid grid-cols-2 gap-2">
              {(["KOSPI", "KOSDAQ"] as const).map((k) => {
                const q = index?.[k];
                return (
                  <Chip key={k} label={k === "KOSPI" ? "코스피" : "코스닥"} value={q ? pct(q.change_pct, 1, true) : "–"} cls={retClass(q?.change_pct ?? null)} sub={q ? q.price.toLocaleString("ko-KR", { maximumFractionDigits: 2 }) : undefined} />
                );
              })}
              <Chip
                label="공포·탐욕"
                value={pulse?.kr?.available && pulse.kr.score != null ? `${Math.round(pulse.kr.score)} ${pulse.kr.label ?? ""}` : "–"}
                cls={pulse?.kr?.score != null ? (pulse.kr.score < 45 ? "text-down" : pulse.kr.score > 55 ? "text-up" : "") : ""}
              />
              <Chip label="VIX" value={pulse?.us?.available && pulse.us.value != null ? pulse.us.value.toFixed(1) : "–"} sub={pulse?.us?.label} plain />
            </span>
          </button>

          {/* 다음 일정 */}
          <section className="rounded-2xl border border-border bg-card p-4" aria-label="다음 일정">
            <h3 className="font-bold">다음 일정</h3>
            <p className="tabular mt-1.5 flex items-center gap-3 text-sm">
              <b className="whitespace-nowrap rounded-lg bg-accent-soft px-2 py-0.5 text-accent">{hydrated ? nextT : "–"}</b>
              <span className="text-muted">{hydrated ? nextL : " "}</span>
            </p>
          </section>

          <button type="button" onClick={() => onGo("auto")} className="flex w-full items-center justify-between rounded-2xl border border-dashed border-border px-4 py-3 text-left">
            <span>
              <span className="block text-sm">장중 실시간 감시</span>
              <span className="text-[11px] text-muted">
                {watch && watch.settings.strategy_ids.length > 0 ? (watchN ? `지켜보는 종목 ${watchN}` : "지켜볼 종목 없음") : "감시할 전략을 고르세요"}
              </span>
            </span>
            <span className="tabular whitespace-nowrap text-[11px] text-muted">09:00–15:20</span>
          </button>

          {(closed.length > 0 || newsCount > 0) && (
            <section className="space-y-1.5">
              <div className="flex justify-between px-1 text-xs text-muted">
                <span>최근 청산</span>
                {newsCount > 0 && (
                  <button type="button" onClick={() => onGo("paper")} className="text-accent">
                    모투 소식 {newsCount}
                  </button>
                )}
              </div>
              {closed.length > 0 && (
                <div className="divide-y divide-border rounded-2xl border border-border bg-card">
                  {closed.map((p) => (
                    <button key={p.id} type="button" onClick={() => open(p)} className="flex w-full justify-between gap-2 px-4 py-2.5 text-left text-sm">
                      <span className="flex min-w-0 items-center gap-1.5 truncate">
                        <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: color(p) }} />
                        {p.name} <span className="text-xs text-faint">{p.exit_reason} · {p.exit_date && md(p.exit_date)}</span>
                      </span>
                      <span className="tabular shrink-0 whitespace-nowrap text-right">
                        <span className={retClass(p.ret)}>{pct(p.ret, 2, true)}</span>{" "}
                        <span className={`text-xs ${retClass(pnlOf(p))}`}>{wonShort(pnlOf(p))}</span>
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      <Upcoming onMore={() => onGo("calendar")} />

      <MarketPulse />

      {chart && (
        <TradeChart
          trade={chart.trade}
          spec={chart.spec}
          dataset="kr"
          currency="KRW"
          onClose={back.close}
          strategy={!chart.real}
          subtitle={chart.real ? "실전 보유 · 앱 규칙 없음 · 조회만" : undefined}
        />
      )}
    </div>
  );
}

// 계좌 표식: 실전 = 꿀색, 모의 = 라벤더
function AcctTag({ kind }: { kind: "real" | "mock" }) {
  return kind === "real" ? (
    <span className="whitespace-nowrap rounded-md bg-accent-chip px-1.5 py-0.5 text-[11px] font-bold text-on-accent-chip">실전</span>
  ) : (
    <span className="whitespace-nowrap rounded-md bg-lav-soft px-1.5 py-0.5 text-[11px] font-bold text-on-lav">모의</span>
  );
}

// 계좌 카드: 금액 크게 · 오늘(또는 평가) 손익 · 누적·보유·현금
function AccountCard({
  kind,
  tag,
  title,
  amount,
  empty,
  main,
  lines,
  note,
}: {
  kind: "real" | "mock";
  tag: string;
  title: string;
  amount: number | null | undefined;
  empty: string;
  main: { label: string; v: number | null } | null;
  lines: string[];
  note?: string;
}) {
  return (
    <section
      className={`flex min-w-0 flex-col gap-1.5 rounded-2xl border bg-card p-3 fold:p-4 ${kind === "real" ? "border-accent-fill/60 border-[1.5px]" : "border-border"}`}
      aria-label={`${tag} 계좌`}
    >
      <div className="flex items-center justify-between gap-2">
        <AcctTag kind={kind} />
        <span className="min-w-0 truncate text-[11px] text-muted">{title}</span>
      </div>
      {amount != null ? (
        <>
          <span className="tabular whitespace-nowrap text-[clamp(1.35rem,4.4vw,2rem)] font-extrabold leading-tight">{man(amount)}</span>
          {main && (
            <span className={`tabular whitespace-nowrap text-sm font-bold ${retClass(main.v)}`}>
              {main.label} {main.v == null ? "–" : `${main.v > 0 ? "+" : ""}${man(main.v)}`}
            </span>
          )}
          <span className="tabular flex flex-wrap gap-x-2 text-xs text-muted">
            {lines.map((l) => (
              <span key={l} className="whitespace-nowrap">
                {l}
              </span>
            ))}
          </span>
        </>
      ) : (
        <span className="py-2 text-sm font-semibold text-muted">{empty}</span>
      )}
      {note && <span className="text-[11px] text-faint">{note}</span>}
    </section>
  );
}

// 시장 칩 (하늘색)
function Chip({ label, value, cls = "", sub, plain }: { label: string; value: string; cls?: string; sub?: string; plain?: boolean }) {
  return (
    <span className={`flex min-w-0 flex-col rounded-xl px-3 py-2 ${plain ? "bg-background" : "bg-sky-soft"}`}>
      <span className={`text-[11px] ${plain ? "text-muted" : "text-on-sky"}`}>{label}</span>
      <b className={`whitespace-nowrap text-base ${cls}`}>{value}</b>
      {sub && <span className="truncate text-[11px] text-muted">{sub}</span>}
    </span>
  );
}

// 누적 수익률(%): 실전·모의를 같은 축에 겹쳐 본다. 실전이 시작되면 '실전 시작' 표시
type Pt = { date: string; v: number };
function ReturnChart({ mock, real, realStart }: { mock: Pt[]; real: Pt[]; realStart: string | null }) {
  const [range, setRange] = useState<"1m" | "3m" | "all">("3m");
  const lastDate = [...mock, ...real].map((p) => p.date).sort().at(-1);
  if (!lastDate || mock.length + real.length < 2) return null;
  const days = range === "1m" ? 31 : range === "3m" ? 92 : 100_000;
  const from = new Date(new Date(lastDate + "T00:00:00Z").getTime() - days * 86400e3).toISOString().slice(0, 10);
  const m = mock.filter((p) => p.date >= from);
  const r = real.filter((p) => p.date >= from);
  // 기간 처음을 0% 로 다시 맞춘다
  const rebase = (pts: Pt[]) => (pts.length ? pts.map((p) => ({ date: p.date, v: ((1 + p.v / 100) / (1 + pts[0].v / 100) - 1) * 100 })) : pts);
  const mm = rebase(m);
  const rr = rebase(r);
  const dates = [...new Set([...mm, ...rr].map((p) => p.date))].sort();
  if (dates.length < 2) return null;
  const vals = [0, ...mm.map((p) => p.v), ...rr.map((p) => p.v)];
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const W = 420;
  const H = 200;
  const x = (d: string) => (dates.indexOf(d) / (dates.length - 1)) * W;
  const y = (v: number) => (hi > lo ? H - 10 - ((v - lo) / (hi - lo)) * (H - 20) : H / 2);
  const path = (pts: Pt[]) => pts.map((p) => `${x(p.date).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
  const endM = mm.at(-1)?.v ?? null;
  const endR = rr.at(-1)?.v ?? null;
  return (
    <InfoGroup>
      <section className="space-y-2 rounded-2xl border border-border bg-card p-4" aria-label="누적 수익률">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center font-bold">
            누적 수익률
            <InfoButton label="누적 수익률" />
          </h3>
          <span className="flex gap-1 text-xs" role="group" aria-label="기간">
            {(
              [
                ["1m", "1달"],
                ["3m", "3달"],
                ["all", "전체"],
              ] as const
            ).map(([k, l]) => (
              <button
                key={k}
                type="button"
                aria-pressed={range === k}
                onClick={() => setRange(k)}
                className={`min-h-8 rounded-full px-3 ${range === k ? "bg-accent-chip font-bold text-on-accent-chip" : "bg-background text-muted"}`}
              >
                {l}
              </button>
            ))}
          </span>
        </div>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-44 w-full fold:h-52" role="img" aria-label={`누적 수익률 · 모의 ${endM == null ? "–" : pct(endM, 1, true)}${endR != null ? ` · 실전 ${pct(endR, 1, true)}` : ""}`}>
          <line x1={0} x2={W} y1={y(0)} y2={y(0)} stroke="var(--border)" strokeDasharray="3 4" vectorEffect="non-scaling-stroke" />
          {mm.length > 1 && <polyline points={path(mm)} fill="none" stroke="var(--series-1)" strokeWidth={2.2} vectorEffect="non-scaling-stroke" />}
          {rr.length > 1 && (
            <>
              <polygon points={`${x(rr[0].date)},${y(0)} ${path(rr)} ${x(rr.at(-1)!.date)},${y(0)}`} fill="var(--accent-chip)" opacity={0.45} />
              <polyline points={path(rr)} fill="none" stroke="var(--chart-main)" strokeWidth={3.2} vectorEffect="non-scaling-stroke" />
            </>
          )}
          {realStart && dates.includes(realStart) && (
            <line x1={x(realStart)} x2={x(realStart)} y1={0} y2={H} stroke="var(--chart-main)" strokeDasharray="2 3" vectorEffect="non-scaling-stroke" />
          )}
        </svg>
        <div className="tabular flex flex-wrap gap-x-4 gap-y-1 text-sm">
          <span className="whitespace-nowrap font-bold" style={{ color: "var(--chart-main)" }}>
            ● 실전 {endR == null ? <span className="font-normal text-muted">기록 없음 · 주문 막힘</span> : pct(endR, 1, true)}
          </span>
          <span className="whitespace-nowrap font-bold" style={{ color: "var(--series-1)" }}>
            ● 모의 {endM == null ? "–" : pct(endM, 1, true)} <span className="text-[11px] font-normal text-muted">실거래 비용 기준</span>
          </span>
          {endM != null && endR != null && <span className="whitespace-nowrap text-muted">차이 {pct(endR - endM, 1, true)}p</span>}
        </div>
        <Explain label="누적 수익률">
          <p className="text-[11px] text-faint">
            고른 기간 처음을 0%로 · 실거래 비용 기준: 모의 = 시작 5,000만 + 판 손익(실거래 수수료·세금 뺀 값), 오늘은 들고 있는 종목 평가 포함 (위 계좌 카드는 키움 추정자산 기준이라 조금 다를 수 있어요) · 실전 주문이 시작되면 실전 선이 같이 그려져요
          </p>
        </Explain>
      </section>
    </InfoGroup>
  );
}

// 넓은 화면: 손절선(왼쪽)~목표가(오른쪽) 사이 현재가 위치
function StopTarget({ p, price }: { p: Pos; price: number | null }) {
  if (!p.stop_price || !p.target_price || price == null) return <span className="hidden md:block" />;
  const f = Math.min(1, Math.max(0, (price - p.stop_price) / (p.target_price - p.stop_price)));
  return (
    <span className="relative hidden h-1.5 rounded-full bg-background md:block" title="손절 ← → 목표">
      <span className="absolute top-1/2 h-2.5 w-1 -translate-y-1/2 rounded-sm bg-foreground" style={{ left: `calc(${f * 100}% - 2px)` }} />
    </span>
  );
}
