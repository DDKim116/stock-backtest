"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api } from "@/lib/api";
import { useCachedState } from "@/lib/useCachedState";
import { pct, retClass } from "@/lib/format";
import { type AutoView, etfShown, heldDays, pnlOf, type Position as Pos, stratOf, wonShort } from "@/lib/auto";
import type { Spec, Trade } from "@/lib/types";
import { useBackClose } from "@/lib/useBackClose";
import { Upcoming } from "./Calendar";
import MarketPulse from "./MarketPulse";
import { EtfHomeRow, signalText } from "./EtfRow";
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
  balance: { assets: number | null; pnl: number | null; ret: number | null; holdings?: { code: string; pnl: number | null }[] };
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
interface GlobalQ {
  items: Record<string, { name: string; price: number | null; change_pct?: number | null; at?: string | null; stale?: boolean }>;
  source?: string;
}
function readLS(k: string, ok: string[]): string | null {
  try {
    const v = typeof window !== "undefined" ? localStorage.getItem(k) : null;
    return v && ok.includes(v) ? v : null;
  } catch {
    return null;
  }
}
function writeLS(k: string, v: string | null) {
  try {
    if (v) localStorage.setItem(k, v);
    else localStorage.removeItem(k);
  } catch {}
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
  const [auto, setAuto] = useCachedState<AutoView | null>("today.auto", null);
  const [acct, setAcct] = useCachedState<Account | null>("today.acct", null);
  const [real, setReal] = useCachedState<RealAccount | null>("today.real", null);
  const [daily, setDaily] = useCachedState<Daily | null>("today.daily", null);
  const [pulse, setPulse] = useCachedState<Pulse | null>("today.pulse", null);
  const [quotes, setQuotes] = useCachedState<Record<string, Quote>>("today.quotes", {});
  const [index, setIndex] = useCachedState<Record<string, IndexQ> | null>("today.index", null);
  const [watch, setWatch] = useCachedState<WatchView | null>("today.watch", null);
  const [at, setAt] = useCachedState<string | null>("today.at", null);
  const [err, setErr] = useState<string | null>(null);
  const [now, setNow] = useState(kstNow);
  const [chart, setChart] = useState<{ trade: Trade; spec: Spec; real?: boolean; sub?: string } | null>(null);
  const [global, setGlobal] = useCachedState<GlobalQ | null>("today.global", null);
  // 누른 계좌 카드 (실전/모의) → 보유 목록을 그 계좌 것만. 다시 누르면 전체. 이 기기에 기억
  const [selAcct, setSelAcct] = useState<"real" | "mock" | null>(null);
  const selGlow = selAcct ? GLOW : "";
  const selStyle = selAcct ? glowVars(acctColor(selAcct)) : undefined;
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 기억한 선택은 화면이 붙은 뒤에 읽는다 (정적 HTML 과 어긋나지 않게)
    setSelAcct(readLS("sbt-home-acct", ["real", "mock"]) as "real" | "mock" | null);
  }, []);
  const pickAcct = (k: "real" | "mock") => {
    const v = selAcct === k ? null : k;
    setSelAcct(v);
    writeLS("sbt-home-acct", v);
  };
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
      codes.push(a.etf?.conf.code ?? "069500"); // 노는 돈 ETF(코스피200) 지금 가격 — 시장 카드에 늘 보임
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
        // 미국 지수·환율 (서버가 90초 캐시 · 실패하면 마지막 값)
        api<GlobalQ>("/api/live/global").then(setGlobal, () => {}),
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
  }, [setAcct, setAt, setAuto, setDaily, setGlobal, setIndex, setPulse, setQuotes, setReal, setWatch]);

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

  // 노는 돈 ETF(코스피200) 차트: 내 체결만 보는 모드 · 위에 코스피 100일선·40일선 신호
  const openEtf = () => {
    const e = auto?.etf;
    const code = e?.conf.code ?? "069500";
    back.push();
    setChart({
      trade: {
        code, name: e?.conf.name ?? "KODEX 200", market: "", signal_date: now.date, signal_close: null, limit: null, fill_date: null,
        fill_price: e && e.hold.qty > 0 ? e.hold.avg : null, outcome: "노는 돈 ETF", outcome_opt: "노는 돈 ETF", uncertain: false,
        exit_date: null, exit_price: null, days: null, ret: null, ret_opt: null, mfe: null, mae: null,
      },
      spec: NO_SPEC,
      real: true,
      sub: e ? `노는 돈 ETF · ${signalText(e)}` : "노는 돈 ETF (기능 꺼짐)",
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
              selected={selAcct === "real"}
              onPick={() => pickAcct("real")}
              kind="real"
              tag="실전"
              title="키움 실전"
              amount={realReady ? rb!.assets : null}
              empty={!real?.saved ? "실전 키 없음 · 준비 중" : real.error ? "조회 안 됨 · 준비 중" : "준비 중 · 실전 주문 막힘"}
              main={realReady ? { label: "평가", v: rb!.pnl } : null}
              lines={realReady ? [`보유 ${rb!.holdings.length}`, `현금 ${man(real!.cash?.orderable)}`, "조회만 · 주문 막힘"] : []}
            />
            <AccountCard
              selected={selAcct === "mock"}
              onPick={() => pickAcct("mock")}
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
          <Explain label="계좌 금액 기준">
            <p className="text-[11px] text-faint">모의 카드는 키움 모의 계좌 금액 기준 · 손익 그래프의 %는 실거래 비용 기준이라 다를 수 있어요</p>
          </Explain>
          {auto && !auto.key_saved && <p className="text-xs text-warning">설정 → 키움 연결에 키를 넣으면 실시간 값이 보입니다.</p>}

          {/* 실전 주문이 시작되고 실전 일별 기록이 생기면, 따로 그래프를 두지 않고 이 손익 그래프에 실전 선을 겹친다 */}
          {auto && selAcct === "real" && (
            <div className={`rounded-xl border border-border bg-card p-4 ${selGlow}`} style={selStyle}>
              <h3 className="font-bold">손익 그래프 · 실전</h3>
              <p className="mt-1 text-sm text-muted">실전 매매 기록이 아직 없어요. 실전 주문을 시작하면 여기에 실전 손익이 나와요.</p>
            </div>
          )}
          {auto && selAcct !== "real" && (
            <div className={`rounded-xl ${selGlow}`} style={selStyle}>
            <PnlChart
              assets={acct?.balance.assets ?? null}
              unrealized={(() => {
                // 들고 있는 종목 평가손익에서 노는 돈 ETF 몫은 뺀다 (v2b 숫자와 섞지 않게)
                const pnl = acct?.balance.pnl;
                if (pnl == null) return null;
                const code = etfShown(auto)?.conf.code;
                const h = code ? acct!.balance.holdings?.find((x) => x.code === code) : undefined;
                return pnl - (h?.pnl ?? 0);
              })()}
              colorOf={(sid) => auto.strategies.find((x) => x.id === sid)?.color ?? "var(--faint)"}
              onCalendar={onTradeCalendar}
            />
            </div>
          )}
        </div>

        <div className="min-w-0 space-y-3">
          {/* 보유: 모의 + 실전 (계좌 카드를 누르면 그 계좌 것만) */}
          <section className={`rounded-2xl border border-border bg-card px-4 py-3 ${selGlow}`} style={selStyle} aria-label="보유 종목">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="font-bold">보유</h3>
              {selAcct ? (
                <span className="flex items-center gap-2 text-xs">
                  <span className={selAcct === "real" ? "font-semibold text-accent" : "font-semibold text-on-lav"}>{selAcct === "real" ? "실전만" : "모의만"}</span>
                  <button type="button" onClick={() => pickAcct(selAcct)} className="min-h-8 text-muted underline-offset-2 hover:underline">
                    전체 보기
                  </button>
                </span>
              ) : (
                <span className="text-xs text-muted">
                  {realReady && `실전 ${rb!.holdings.length} · `}모의 {active.length}
                </span>
              )}
            </div>
            {(sess === "장 마감" || sess === "장 전") && active.length > 0 && selAcct !== "real" && (
              <Swap
                label="현재가"
                className="mt-0.5 text-[11px] text-warning"
                short={<p>현재가는 시간외 값일 수 있어요 · 자동 매도는 정규장(09:00~15:30)에서만</p>}
              >
                <p>
                  지금 현재가는 장 마감 뒤 거래(시간외·넥스트레이드) 값일 수 있어요. 목표가·손절 자동 매도는 정규장(09:00~15:30)에서만 해요 — 다음 날 시가가 목표가 이상이면 시가에 팔려요.
                </p>
              </Swap>
            )}
            {(() => {
              const showReal = selAcct !== "mock" && realReady ? rb!.holdings : [];
              const showMock = selAcct !== "real" ? active : [];
              const etf = selAcct !== "real" ? etfShown(auto) : null;
              return (
                <div className="mt-0.5 divide-y divide-border">
                  {showReal.length === 0 && showMock.length === 0 && !etf && (
                    <p className="py-2.5 text-sm text-faint">
                      {selAcct !== "real"
                        ? "보유 종목이 없습니다."
                        : !real?.saved
                          ? "실전 키 없음 · 조회 안 됨"
                          : real.error
                            ? "실전 계좌 조회 실패 · 잠시 뒤 다시 확인해요"
                            : "실전 보유 종목이 없습니다."}
                    </p>
                  )}
                  {showReal.map((h) => (
                    <button key={`r-${h.code}`} type="button" onClick={() => openReal(h)} className="block w-full py-1.5 text-left">
                      <span className="flex items-center gap-2">
                        <AcctTag kind="real" />
                        <span className="min-w-0 flex-1 truncate text-sm font-medium">{h.name}</span>
                        <span className={`tabular whitespace-nowrap text-base font-extrabold leading-tight ${retClass(h.ret)}`}>{pct(h.ret, 2, true)}</span>
                      </span>
                      <span className="tabular block text-[11px] leading-snug text-muted">{h.qty.toLocaleString("ko-KR")}주 · 앱 규칙 없음</span>
                      <span className="tabular block text-[11px] leading-snug text-faint">
                        매수 {won(h.avg_price)} · 현재 {won(h.price)}
                      </span>
                    </button>
                  ))}
                  {showMock.slice(0, 6).map((p) => {
                    const q = quotes[p.code];
                    const r = q ? (q.price / p.entry_price - 1) * 100 : null;
                    const hold = (p as unknown as { hold_days?: number | null }).hold_days ?? stratOf(auto!, p.strategy_id)?.rules.hold ?? null;
                    return (
                      <button key={p.id} type="button" onClick={() => open(p)} className="block w-full py-1.5 text-left">
                        {/* 1줄: 표식 · 종목 · 수익률 / 2줄: 매수일 · n일째 / 3줄: 매수가 · 목표가 · 현재가 (+ 손절~목표 막대) */}
                        <span className="flex items-center gap-2">
                          <AcctTag kind="mock" />
                          <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: color(p) }} aria-hidden />
                          <span className="min-w-0 flex-1 truncate text-sm font-medium">{p.name}</span>
                          <span className={`tabular whitespace-nowrap text-base font-extrabold leading-tight ${retClass(r)}`}>{pct(r, 2, true)}</span>
                        </span>
                        <span className="tabular block text-[11px] leading-snug text-muted">
                          {md(p.entry_date)} 매수 · {p.held ?? heldDays(p.entry_date, now.date)}일째{hold ? `/${hold}` : ""}
                          {p.status === "closing" ? ` · ${p.exit_reason} 매도 중` : ""}
                        </span>
                        <span className="flex items-center gap-2">
                          <span className="tabular min-w-0 flex-1 text-[11px] leading-snug text-faint">
                            매수 {won(p.entry_price)} · 목표 {p.target_price ? won(p.target_price) : "–"} · 현재 {q ? won(q.price) : "–"}
                          </span>
                          <StopTarget p={p} price={q?.price ?? null} />
                        </span>
                      </button>
                    );
                  })}
                  {etf && <EtfHomeRow e={etf} price={quotes[etf.conf.code]?.price} onClick={openEtf} />}
                  {showMock.length > 6 && (
                    <button type="button" onClick={() => onGo("auto")} className="min-h-10 w-full text-left text-xs text-accent">
                      외 {showMock.length - 6}종목 · 모두 보기
                    </button>
                  )}
                </div>
              );
            })()}
          </section>

          <MarketCard
            index={index}
            pulse={pulse}
            global={global}
            onMarket={() => onGo("market")}
            etf={{ name: auto?.etf?.conf.name ?? "KODEX 200", q: quotes[auto?.etf?.conf.code ?? "069500"], on: auto?.etf?.conf.enabled ? auto.etf.signal.on : undefined }}
            onEtf={openEtf}
          />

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

          {selAcct === "real" && (
            <section className="space-y-1.5">
              <div className="px-1 text-xs text-muted">최근 청산 · 실전</div>
              <p className={`rounded-2xl border border-border bg-card px-4 py-3 text-sm text-muted ${selGlow}`} style={selStyle}>
                실전 청산 기록이 아직 없어요 (실전 주문 시작 전)
              </p>
            </section>
          )}
          {selAcct !== "real" && (closed.length > 0 || newsCount > 0) && (
            <section className="space-y-1.5">
              <div className="flex justify-between px-1 text-xs text-muted">
                <span>최근 청산{selAcct === "mock" ? " · 모의" : ""}</span>
                {newsCount > 0 && (
                  <button type="button" onClick={() => onGo("paper")} className="text-accent">
                    모투 소식 {newsCount}
                  </button>
                )}
              </div>
              {closed.length > 0 && (
                <div className={`divide-y divide-border rounded-2xl border border-border bg-card ${selGlow}`} style={selStyle}>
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
          subtitle={chart.sub ?? (chart.real ? "실전 보유 · 앱 규칙 없음 · 조회만" : undefined)}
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

// 계좌 카드 (낮게): 금액 크게 · 손익 한 줄 · 보조 한 줄. 누르면 그 계좌를 고름 (테두리에 계좌 색 빛)
function AccountCard({
  kind,
  tag,
  title,
  amount,
  empty,
  main,
  lines,
  note,
  selected,
  onPick,
}: {
  kind: "real" | "mock";
  tag: string;
  title: string;
  amount: number | null | undefined;
  empty: string;
  main: { label: string; v: number | null } | null;
  lines: string[];
  note?: string;
  selected: boolean;
  onPick: () => void;
}) {
  const ring = acctColor(kind);
  return (
    <button
      type="button"
      onClick={onPick}
      aria-pressed={selected}
      aria-label={`${tag} 계좌${selected ? " (고름 · 보유 목록에 이 계좌만)" : " · 누르면 보유 목록에 이 계좌만"}`}
      className={`flex min-w-0 flex-col gap-0.5 rounded-2xl border bg-card px-3 py-2.5 text-left motion-safe:transition-shadow motion-safe:duration-200 ${
        kind === "real" ? "border-[1.5px] border-accent-fill/60" : "border-border"
      } ${selected ? "!border-[var(--r)] ring-[1.5px] ring-[var(--r)] motion-safe:shadow-[0_0_16px_1px_var(--g)]" : ""}`}
      // 고른 카드: 계좌 색 테두리 + (움직임 줄이기 설정이 아니면) 은은한 빛
      style={glowVars(ring)}
    >
      <span className="flex items-center justify-between gap-2">
        <AcctTag kind={kind} />
        <span className="min-w-0 truncate text-[11px] text-muted">{note ?? title}</span>
      </span>
      {amount != null ? (
        <>
          <span className="tabular whitespace-nowrap text-[clamp(1.35rem,4.2vw,1.9rem)] font-extrabold leading-none">{man(amount)}</span>
          <span className="tabular flex flex-wrap items-baseline gap-x-2 text-xs leading-snug text-muted">
            {main && (
              <span className={`whitespace-nowrap text-sm font-bold ${retClass(main.v)}`}>
                {main.label} {main.v == null ? "–" : `${main.v > 0 ? "+" : ""}${man(main.v)}`}
              </span>
            )}
            {lines.map((l) => (
              <span key={l} className="whitespace-nowrap">
                {l}
              </span>
            ))}
          </span>
        </>
      ) : (
        <span className="py-1 text-sm font-semibold text-muted">{empty}</span>
      )}
    </button>
  );
}

// 시장 칩 (하늘색)
function Chip({ label, value, cls = "", sub, plain }: { label: string; value: string; cls?: string; sub?: string; plain?: boolean }) {
  return (
    <span className={`flex min-w-0 flex-col justify-center rounded-xl px-3 py-2 ${plain ? "bg-background" : "bg-sky-soft"}`}>
      <span className={`text-[11px] ${plain ? "text-muted" : "text-on-sky"}`}>{label}</span>
      <b className={`whitespace-nowrap text-base ${cls}`}>{value}</b>
      {sub && <span className="truncate text-[11px] text-muted">{sub}</span>}
    </span>
  );
}

// 시장 카드: 앞면 = 국장(코스피·코스닥·공포탐욕·VIX), 뒷면 = 미장·환율. 카드를 누르거나 옆으로 밀면 뒤집힘.
// 시장 탭으로는 작은 '시장 ›' 링크로. 고른 면은 이 기기에 기억, 움직임 줄이기 설정이면 바로 바뀜
function MarketCard({
  index,
  pulse,
  global,
  onMarket,
  etf,
  onEtf,
}: {
  index: Record<string, IndexQ> | null;
  pulse: Pulse | null;
  global: GlobalQ | null;
  onMarket: () => void;
  etf: { name: string; q?: Quote; on?: boolean | null };
  onEtf: () => void;
}) {
  const [back, setBack] = useState(false);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 기억한 면은 화면이 붙은 뒤에 읽는다
    setBack(readLS("sbt-home-market", ["back"]) === "back");
  }, []);
  const flip = () => {
    setBack((b) => {
      writeLS("sbt-home-market", b ? null : "back");
      return !b;
    });
  };
  const start = useRef<{ x: number; y: number } | null>(null);
  const g = global?.items ?? {};
  const num = (v: number | null | undefined, nd = 2) => (v == null ? "–" : v.toLocaleString("ko-KR", { maximumFractionDigits: nd, minimumFractionDigits: nd }));
  const ats = Object.values(g).map((x) => x.at).filter(Boolean).sort() as string[];
  const at = ats.at(-1);
  const stale = Object.values(g).some((x) => x.stale);
  const chg = (k: string) => g[k]?.change_pct ?? null;
  return (
    <InfoGroup>
      <section className="rounded-2xl border border-border bg-card p-4" aria-label="시장">
        <div className="flex items-center justify-between gap-2">
          <h3 className="flex items-center font-bold">
            시장
            <InfoButton label="시장 카드" />
          </h3>
          <span className="flex items-center gap-1">
            <button
              type="button"
              onClick={flip}
              aria-pressed={back}
              aria-label={back ? "국장 보기" : "미장·환율 보기"}
              className="min-h-9 rounded-full border border-border px-3 text-xs text-muted"
            >
              {back ? "국장 ↺" : "미장·환율 ↻"}
            </button>
            <button type="button" onClick={onMarket} className="min-h-9 px-2 text-xs font-semibold text-accent">
              시장 ›
            </button>
          </span>
        </div>
        <Explain label="시장 카드">
          <p className="mt-1 text-[11px] text-faint">
            카드를 누르거나 옆으로 밀면 국장 ↔ 미장·환율 · 환율은 숫자가 오르면(원화 약세) 빨강, 내리면(원화 강세) 파랑 · 미장·환율은 야후 시세라 늦을 수 있어요(시각은 소스 기준)
          </p>
        </Explain>
        {/* 카드 몸통: 누르거나 밀면 뒤집힘 (키보드는 위 버튼) */}
        <div
          className="mt-2 [perspective:900px]"
          onPointerDown={(e) => (start.current = { x: e.clientX, y: e.clientY })}
          onPointerUp={(e) => {
            const s0 = start.current;
            start.current = null;
            if (!s0) return;
            const dx = e.clientX - s0.x;
            const dy = e.clientY - s0.y;
            if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy)) flip(); // 옆으로 밀기
            else if (Math.abs(dx) < 8 && Math.abs(dy) < 8) flip(); // 누르기
          }}
        >
          <div
            className={`tabular grid motion-safe:transition-transform motion-safe:duration-500 [transform-style:preserve-3d] ${back ? "[transform:rotateY(180deg)]" : ""}`}
          >
            {/* 앞면: 국장 */}
            {/* 앞면은 뒷면 높이에 맞춰 두 줄을 고르게 채운다 */}
            <div className="col-start-1 row-start-1 grid h-full auto-rows-fr grid-cols-2 gap-2 [backface-visibility:hidden]" aria-hidden={back}>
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
            </div>
            {/* 뒷면: 미장 · 환율 */}
            <div className="col-start-1 row-start-1 grid grid-cols-3 gap-1.5 [backface-visibility:hidden] [transform:rotateY(180deg)]" aria-hidden={!back}>
              {(["SP500", "NASDAQ", "DOW"] as const).map((k) => (
                <Chip key={k} label={g[k]?.name ?? k} value={g[k]?.change_pct != null ? pct(chg(k), 1, true) : "–"} cls={retClass(chg(k))} sub={num(g[k]?.price, 0)} />
              ))}
              {(["USDKRW", "JPYKRW", "EURKRW"] as const).map((k) => (
                <Chip key={k} label={g[k]?.name ?? k} value={num(g[k]?.price, k === "USDKRW" ? 1 : 1)} cls={retClass(chg(k))} sub={g[k]?.change_pct != null ? pct(chg(k), 2, true) : undefined} plain />
              ))}
              <p className="col-span-3 text-[11px] text-faint">
                야후 · 늦을 수 있음{at ? ` · ${+at.slice(5, 7)}/${+at.slice(8, 10)} ${at.slice(11, 16)} 기준` : ""}
                {stale && " · 일부는 마지막 값"}
              </p>
            </div>
          </div>
        </div>
        {/* 노는 돈 ETF(코스피200): 누르면 차트 (뒤집기 영역 밖) · ⓘ 에 사고파는 기준 */}
        <div className="mt-2 flex items-center gap-1">
        {(() => {
          const c = etf.q?.change_pct ?? null;
          // 오르면 붉은 계열, 내리면 푸른 계열 바탕 (코스피·코스닥 칸처럼 크게) · 글자로도 +/− 표시
          const tint = c == null || c === 0 ? undefined : `color-mix(in srgb, var(${c > 0 ? "--up" : "--down"}) 14%, transparent)`;
          return (
            <button
              type="button"
              onClick={onEtf}
              className={`tabular flex min-w-0 flex-1 items-center gap-3 rounded-xl px-3 py-2 text-left ${tint ? "" : "bg-sky-soft"}`}
              style={tint ? { background: tint } : undefined}
              aria-label={`${etf.name} 차트 보기`}
            >
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="flex items-center gap-1.5 text-[11px] text-on-sky">
                  <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: "var(--ix-1)" }} />
                  <span className="truncate">
                    {etf.name}
                    {etf.on != null ? ` · ${etf.on ? "ETF 들기 구간" : "현금 구간"}` : ""}
                  </span>
                </span>
                <span className="truncate text-[11px] text-muted">{etf.q?.price != null ? `${etf.q.price.toLocaleString("ko-KR")}원` : "–"}</span>
              </span>
              <b className={`whitespace-nowrap text-base ${retClass(c)}`}>{c != null ? pct(c, 2, true) : "–"}</b>
              <span className="text-faint" aria-hidden>
                ›
              </span>
            </button>
          );
        })()}
        <InfoButton label="노는 돈 ETF 기준" />
        </div>
        <Explain label="노는 돈 ETF 기준">
          <div className="mt-1 space-y-1 text-[11px] text-muted">
            <p>
              <b>사기</b>: 어제 <b>코스피 지수</b> 종가가 <b>100일선 위 그리고 40일선 위</b>(둘 다)면, 장 마감 전(15:10~)에 v2b 가 안 쓰는 남는 현금으로 KODEX 200 을 사요.
            </p>
            <p>
              <b>팔기</b>: 어제 종가가 <b>두 선 중 높은 선 아래</b>로 내려오면 다음 날 아침에 앱이 산 몫을 전부 팔아요 — 정배열(40일선이 위)이면 40일선, 역배열(100일선이 위)이면 100일선. 그래서 역배열에서 산 뒤 크게 밀리기 전에 나와요.
            </p>
            <p>v2b 매수에 돈이 모자라면 필요한 만큼만 아침에 팔아 써요. 목표가·손절은 없어요 · 원래 들고 있던 KODEX 200 은 건드리지 않아요.</p>
            <p className="text-faint">기준은 ETF 가격이 아니라 코스피 지수예요 · 시장 탭 코스피 차트의 분홍(100일)·하늘색(40일) 선 · 백테스트 v2b 혼자 연 +17.2% · 낙폭 −18.6% → ETF 더하면 연 +24.2% · 낙폭 −19.5%</p>
          </div>
        </Explain>
      </section>
    </InfoGroup>
  );
}

// 손절선(왼쪽)~목표가(오른쪽) 사이 현재가 위치: 보유 3줄 오른쪽에 얇게 (넓은 칸에서만)
function StopTarget({ p, price }: { p: Pos; price: number | null }) {
  if (!p.stop_price || !p.target_price || price == null) return null;
  const f = Math.min(1, Math.max(0, (price - p.stop_price) / (p.target_price - p.stop_price)));
  return (
    <span className="relative hidden h-1 w-14 shrink-0 rounded-full bg-background sm:block" title="손절 ← → 목표" aria-hidden>
      <span className="absolute top-1/2 h-2 w-1 -translate-y-1/2 rounded-sm bg-foreground" style={{ left: `calc(${f * 100}% - 2px)` }} />
    </span>
  );
}

// 고른 계좌 색 (실전 꿀색 · 모의 라벤더) — 계좌 카드와, 고른 동안 보유·손익 그래프·최근 청산 테두리에 같이 쓴다
function acctColor(kind: "real" | "mock"): string {
  return kind === "real" ? "var(--accent-fill)" : "var(--on-lav)";
}
function glowVars(ring: string): React.CSSProperties {
  return { ["--r" as string]: ring, ["--g" as string]: `color-mix(in srgb, ${ring} 55%, transparent)` };
}
const GLOW = "ring-[1.5px] ring-[var(--r)] motion-safe:shadow-[0_0_16px_1px_var(--g)] motion-safe:transition-shadow motion-safe:duration-200";
