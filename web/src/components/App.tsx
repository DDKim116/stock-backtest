"use client";

import { strategyTone } from "@/lib/auto";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, apiUrl, setApiUrl, setToken } from "@/lib/api";
import { pct } from "@/lib/format";
import { idbGet, idbSet } from "@/lib/persist";
import type { DatasetInfo, JournalPrefill, RunResult, ScanResult, SingleResult, Spec, Strategy } from "@/lib/types";
import { useAIStatus } from "./AIAsk";
import Editor, { DEFAULT_SPEC } from "./Editor";
import Results from "./Results";
import ScanResults from "./ScanResults";
import Explore from "./Explore";
import Journal from "./Journal";
import KrxBanner from "./KrxBanner";
import ExpirySettings, { ExpiryBanner } from "./ExpirySettings";
import Market from "./Market";
import Paper from "./Paper";
import NumInput from "./NumInput";
import Notes from "./Notes";
import PushSettings from "./PushSettings";
import BrokerSettings from "./BrokerSettings";
import DartSettings from "./DartSettings";
import EcosSettings from "./EcosSettings";
import FredSettings from "./FredSettings";
import Today from "./Today";
import AutoTrade from "./AutoTrade";
import Lab from "./Lab";
import Calendar from "./Calendar";
import { syncThemeColor } from "@/lib/theme";
import { InboxButton, InboxSheet, markRead, useUnread } from "./Inbox";
import { Explain, ExplainToggle, Swap } from "./ui/Info";

type Tab = "today" | "run" | "explore" | "journal" | "auto" | "paper" | "market" | "calendar" | "lab" | "saved" | "more";
const TAB_KEYS: Tab[] = ["today", "run", "explore", "journal", "auto", "paper", "market", "calendar", "lab", "saved", "more"];
// 아래 메뉴 6개 (시안 A). 둘 이상 묶인 곳은 위에 작은 탭으로 고른다
// 탭 이름 뒤 셋째 값은 작은 설명 (매매: 실제 주문인지 앱 계산인지 한눈에)
const GROUPS: { label: string; tabs: [Tab, string, string?][]; icon: string }[] = [
  { label: "오늘", tabs: [["today", "오늘"]], icon: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" },
  { label: "검증", tabs: [["run", "검증"], ["explore", "탐색"]], icon: "M4 19h16M7 16V9M12 16V5M17 16v-4" },
  { label: "매매", tabs: [["auto", "키움 자동", "실제 주문"], ["paper", "앱 모의", "계산만"], ["journal", "실투", "내 매매 기록"]], icon: "M4 7h13l-3-3M20 17H7l3 3" },
  { label: "시장", tabs: [["market", "지수"], ["calendar", "일정"]], icon: "M3 17l5-6 4 4 8-9" },
  { label: "연구", tabs: [["lab", "연구"]], icon: "M9 3h6M10 3v6l-5.5 9.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3M7 15h10" },
  { label: "더보기", tabs: [["saved", "전략"], ["more", "설정"]], icon: "M5 12h.01M12 12h.01M19 12h.01" },
];
const groupOf = (t: Tab) => GROUPS.find((g) => g.tabs.some(([k]) => k === t)) ?? GROUPS[0];
// 알림을 눌러 열면 주소 끝의 #paper 같은 탭으로
function hashTab(): Tab | null {
  const h = window.location.hash.slice(1) as Tab;
  return TAB_KEYS.includes(h) ? h : null;
}

// 다시 열었을 때 이어 볼 화면
interface Session {
  v: 1;
  savedAt: string;
  dataset: string;
  tab: Tab;
  spec: Spec;
  runSpec: Spec;
  result: RunResult | null;
  detail: SingleResult | null;
  scan: ScanResult | null;
}
const SESSION_KEY = "session";

const KEY_DATASET = "sbt.dataset";

function readLS(k: string) {
  try {
    return localStorage.getItem(k) ?? "";
  } catch {
    return "";
  }
}

function writeLS(k: string, v: string) {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* 무시 */
  }
}

/** 데이터셋을 바꾸면 시장·비용 기본값을 그 나라에 맞춘다 (같은 나라면 그대로). */
function fitToDataset(s: Spec, d: DatasetInfo): Spec {
  if (s.universe.markets.some((m) => d.markets.includes(m))) return s;
  return {
    ...s,
    universe: { ...s.universe, markets: d.markets },
    costs: { ...d.costs },
    fx_krw: false,
  };
}

// 저장한 전략을 불러와 돌린 결과면 제목 옆에 전략 이름
function StrategyTag({ name }: { name?: string }) {
  if (!name) return null;
  const t = strategyTone(name);
  return (
    <span
      className="rounded-md px-2 py-0.5 text-sm font-semibold"
      style={{ color: `var(${t})`, background: `color-mix(in srgb, var(${t}) 16%, transparent)` }}
    >
      {name}
    </span>
  );
}

export default function App() {
  const [tab, setTab] = useState<Tab>("today");
  const [notes, setNotes] = useState(false);
  const [newsCount, setNewsCount] = useState(0); // 모투 새 소식 (체결·미체결·청산)
  const clearNews = useCallback(() => setNewsCount(0), []);
  const [spec, setSpec] = useState<Spec>(DEFAULT_SPEC);
  const [result, setResult] = useState<RunResult | null>(null);
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [journalPrefill, setJournalPrefill] = useState<JournalPrefill | null>(null);
  const [restored, setRestored] = useState(false); // 저장된 화면을 읽기 전에는 덮어쓰지 않도록
  const [restoredAt, setRestoredAt] = useState<string | null>(null);
  // 복원한 '오늘 신호'가 서버 최신 데이터보다 오래됐을 때 자동 다시 계산: 진행 중이면 최신 날짜, 실패하면 짧은 오류
  const [autoScan, setAutoScan] = useState<{ state: "running" | "failed"; end: string; msg?: string } | null>(null);
  const autoTried = useRef<string | null>(null); // 이 세션에서 한 번 본 '데이터셋|신호 기준일' (무한 반복·중복 방지)
  // 실행 세대: 검증·오늘 신호를 시작할 때마다 1 올린다. 끝났을 때 세대가 바뀌었으면(그 뒤 다른 실행이 시작됨) 결과를 버린다
  // → 늦게 끝난 옛 요청이 새 결과를 덮거나, 먼저 끝난 쪽이 버튼을 일찍 켜는 일이 없다
  const gen = useRef(0);
  const clearPrefill = useCallback(() => setJournalPrefill(null), []);
  // 홈 손익 막대 → 매매 탭 키움 자동 달력의 그날
  const [calJump, setCalJump] = useState<string | null>(null);
  const clearCalJump = useCallback(() => setCalJump(null), []);
  const [detail, setDetail] = useState<SingleResult | null>(null);
  const [running, setRunning] = useState(false);
  const [runSpec, setRunSpec] = useState<Spec>(DEFAULT_SPEC);
  const [error, setError] = useState<string | null>(null);
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [dataset, setDataset] = useState("kr");
  const [needLogin, setNeedLogin] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  // 알림함 · 알림을 눌러 온 이동 대상 (#run/scan/12 · #auto/plans · #more/keys …)
  const [inboxOpen, setInboxOpen] = useState(false);
  const [unread, setUnread] = useUnread(!needLogin);
  const [autoFocus, setAutoFocus] = useState<{ to: "plans" | "watch" | "top"; n: number } | null>(null);
  const [pendingLink, setPendingLink] = useState<string | null>(null);
  const clearAutoFocus = useCallback(() => setAutoFocus(null), []);

  const loadDatasets = useCallback(async () => {
    try {
      const ds = await api<DatasetInfo[]>("/api/datasets");
      setDatasets(ds);
      setNeedLogin(false);
      const saved = readLS(KEY_DATASET);
      const ready = ds.filter((d) => d.ready);
      const pick = ready.find((d) => d.name === saved) ?? ready.find((d) => !d.synthetic) ?? ready[0];
      if (pick) {
        setDataset(pick.name);
        setSpec((s) => fitToDataset(s, pick));
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setNeedLogin(true);
      else setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 첫 화면에서 서버 상태를 한 번 불러온다
    loadDatasets();
  }, [loadDatasets]);

  // 마지막 화면 불러오기
  useEffect(() => {
    idbGet<Session>(SESSION_KEY).then((ss) => {
      if (ss && ss.v === 1 && ss.dataset === (readLS(KEY_DATASET) || ss.dataset)) {
        setSpec(ss.spec);
        setRunSpec(ss.runSpec);
        setResult(ss.result);
        setDetail(ss.detail);
        setScan(ss.scan);
        setTab(ss.tab);
        if (ss.result || ss.scan) setRestoredAt(ss.savedAt);
      }
      // 알림을 눌러 열었으면 주소에 '?n=<알림 id>#<이동 대상>' — 읽음 처리하고, 이동은 데이터셋을 읽은 뒤에
      const n = Number(new URLSearchParams(window.location.search).get("n"));
      if (n > 0) markRead([n]).then((u) => u != null && setUnread(u));
      const h = hashTab();
      const link = window.location.hash;
      if (h) setTab(h);
      else if (link.length > 1) setPendingLink(link);
      if (h || link.length > 1 || n > 0) history.replaceState(null, "", window.location.pathname);
      setRestored(true);
    });
  }, [setUnread]);

  // 앱이 열려 있을 때 알림을 누르면 서비스 워커가 탭 이름을 보내 준다
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    const on = (e: MessageEvent) => {
      if (e.data?.type === "open-link") {
        // 새 알림: 그 알림만 읽음 처리하고 해당 화면으로
        const id = Number(e.data.id);
        if (id > 0) markRead([id]).then((u) => u != null && setUnread(u));
        if (e.data.link) setPendingLink(String(e.data.link));
        return;
      }
      const t = e.data?.type === "open-tab" ? (e.data.tab as Tab) : null;
      if (t && TAB_KEYS.includes(t)) setTab(t);
    };
    navigator.serviceWorker.addEventListener("message", on);
    return () => navigator.serviceWorker.removeEventListener("message", on);
  }, [setUnread]);

  // 바뀔 때마다 저장 (0.5초 모아서)
  useEffect(() => {
    if (!restored) return;
    const t = setTimeout(() => {
      const ss: Session = {
        v: 1,
        savedAt: new Date().toISOString(),
        dataset,
        tab,
        spec,
        runSpec,
        result,
        detail,
        scan,
      };
      idbSet(SESSION_KEY, ss);
    }, 500);
    return () => clearTimeout(t);
  }, [restored, dataset, tab, spec, runSpec, result, detail, scan]);

  const flash = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(null), Math.min(5000, 1800 + m.length * 40));
  };

  const run = async (s: Spec, keepSweep = false) => {
    const my = ++gen.current; // 진행 중인 자동 다시 계산·옛 요청은 버려진다
    setRunning(true);
    setError(null);
    setAutoScan(null);
    try {
      const r = await api<RunResult>("/api/run", { body: { dataset, spec: s } });
      if (my !== gen.current) return;
      if (keepSweep && r.kind === "single") setDetail(r);
      else {
        setRunSpec(s);
        setResult(r);
        setDetail(null);
        setScan(null);
        setRestoredAt(null);
      }
      setTimeout(() => document.getElementById("results")?.scrollIntoView({ behavior: "smooth" }), 50);
    } catch (e) {
      if (my !== gen.current) return;
      if (e instanceof ApiError && e.status === 401) setNeedLogin(true);
      setError((e as Error).message);
    } finally {
      if (my === gen.current) setRunning(false);
    }
  };

  // 오늘 신호: 마지막 거래일 기준으로 조건에 맞는 종목과 주문 상태
  // ds: 계산할 데이터셋 (클로저의 dataset 에 기대지 않게 부르는 쪽이 넘긴다)
  // auto: 복원한 결과를 최신 데이터로 저절로 다시 계산 — 실패해도 큰 오류 칸 대신 '지난번 결과' 줄에 짧게, 화면도 움직이지 않는다.
  //   still(): 결과를 반영하기 직전에 '아직 그 복원 화면 그대로인지' 확인 (아니면 조용히 버림)
  // 반환: 오류 문구 (성공 또는 버려짐이면 null)
  const doScan = async (s: Spec, ds: string, auto?: { still: () => boolean }): Promise<string | null> => {
    const my = ++gen.current;
    setRunning(true);
    if (!auto) {
      setError(null);
      setAutoScan(null);
    }
    try {
      const r = await api<ScanResult>("/api/scan", { body: { dataset: ds, spec: s } });
      if (my !== gen.current || (auto && !auto.still())) return null; // 그사이 다른 실행이 시작됐거나 화면이 바뀜
      setScan(r);
      setResult(null);
      setDetail(null);
      setRestoredAt(null);
      setAutoScan(null);
      if (!auto) setTimeout(() => document.getElementById("scan")?.scrollIntoView({ behavior: "smooth" }), 50);
      return null;
    } catch (e) {
      if (my !== gen.current || (auto && !auto.still())) return null;
      if (e instanceof ApiError && e.status === 401) setNeedLogin(true);
      if (!auto) setError((e as Error).message);
      return (e as Error).message || "오류";
    } finally {
      if (my === gen.current) setRunning(false);
    }
  };

  // 검증 탭에 들어올 때: 복원한 '오늘 신호'의 기준일보다 서버 데이터가 새로우면 한 번 저절로 다시 계산 (일반 '검증' 복원은 그대로)
  const scanRef = useRef(doScan);
  // 자동 쪽이 기다리는 동안 화면이 바뀌었는지 보려고 지금 값을 ref 로 (효과에서만 갱신)
  const live = useRef({ dataset, scan, restoredAt });
  useEffect(() => {
    scanRef.current = doScan; // 아래 효과가 늘 최신 doScan 을 쓰게 (먼저 실행됨)
    live.current = { dataset, scan, restoredAt };
  });
  useEffect(() => {
    if (tab !== "run" || !restoredAt || !scan || running) return;
    // 데이터셋 목록을 읽어 지금 데이터셋이 정해진 뒤에만 (첫 화면에서 기본값 'kr' 로 잘못 계산하지 않게)
    if (datasets.length === 0 || (scan.dataset?.name && scan.dataset.name !== dataset)) return;
    const key = `${dataset}|${scan.as_of}`;
    if (autoTried.current === key) return;
    autoTried.current = key; // 확인 요청 전에 적어 둔다 (두 번 불려도 한 번만)
    const g0 = gen.current;
    const ds0 = dataset;
    const scan0 = scan;
    const at0 = restoredAt;
    // 그대로인지: 그사이 수동 실행이 없고, 같은 데이터셋·같은 복원 결과를 보고 있음
    const still = () => {
      const l = live.current;
      return l.dataset === ds0 && l.scan === scan0 && l.restoredAt === at0;
    };
    api<DatasetInfo[]>("/api/datasets").then(
      (dl) => {
        if (gen.current !== g0 || !still()) return; // 기다리는 사이 사용자가 직접 실행했거나 화면이 바뀜 → 포기
        const end = dl.find((d) => d.name === ds0)?.meta?.end;
        if (!end || end <= scan0.as_of) return; // 같은 날(또는 모름)이면 그대로
        setAutoScan({ state: "running", end });
        scanRef.current(scan0.spec, ds0, { still }).then((err) => {
          if (err) setAutoScan({ state: "failed", end, msg: err.replace(/\s+/g, " ").slice(0, 60) });
          else if (!still()) setAutoScan(null); // 버려졌으면 '계산 중' 문구도 지운다
        });
      },
      () => {}, // 최신 날짜를 못 읽으면 지금처럼 '다시 실행' 버튼만
    );
  }, [tab, restoredAt, scan, running, dataset, datasets]);

  // ---------------------------------------------------------------- 알림 → 해당 화면
  // 넣을 곳이 늦게 그려질 수 있어 잠깐 기다렸다가 (찾으면 한 번만) 그 칸으로
  const scrollToId = (id: string) => {
    let k = 0;
    const tryIt = () => {
      const el = document.getElementById(id);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "start" });
        if (k < 99) setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: "start" }), 700); // 위 칸이 늦게 채워져 밀린 만큼 한 번 더
        k = 99;
      } else if (++k < 30) setTimeout(tryIt, 150);
    };
    setTimeout(tryIt, 60);
  };
  // 오늘 신호 알림: 그 전략(id)의 '오늘 신호'를 그 전략 시장의 데이터로 바로 계산 (doScan 세대 규칙 그대로)
  const scanLinked = async (sid: number) => {
    setTab("run");
    const g0 = gen.current; // 전략을 읽는 사이 다른 실행이 시작되면 포기
    try {
      const st = (await api<Strategy[]>("/api/strategies")).find((x) => x.id === sid);
      if (!st) {
        flash("그 전략을 찾지 못했어요 (지웠을 수 있어요)");
        return;
      }
      const r = await api<{ spec: Spec }>("/api/parse", { body: { text: st.text } });
      if (gen.current !== g0) return;
      const named = { ...r.spec, name: st.name };
      const fits = (d: DatasetInfo) => d.ready && named.universe.markets.every((m) => d.markets.includes(m));
      const ds = datasets.find((d) => fits(d) && !d.synthetic) ?? datasets.find(fits) ?? datasets.find((d) => d.name === dataset);
      if (ds && ds.name !== dataset) {
        setDataset(ds.name);
        writeLS(KEY_DATASET, ds.name);
      }
      const fitted = ds ? fitToDataset(named, ds) : named;
      setSpec(fitted);
      await doScan(fitted, ds?.name ?? dataset);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const go = (link: string) => {
    const [head, a, b] = link.replace(/^#/, "").split("/");
    if (head === "run" && a === "scan" && Number(b) > 0) return void scanLinked(Number(b));
    if (head === "auto") {
      setTab("auto");
      setAutoFocus({ to: a === "plans" ? "plans" : a === "watch" ? "watch" : "top", n: Date.now() });
      return;
    }
    if (head === "more") {
      setTab("more");
      if (a) scrollToId(`more-${a}`);
      return;
    }
    if (TAB_KEYS.includes(head as Tab)) setTab(head as Tab);
  };
  const goRef = useRef(go);
  useEffect(() => {
    goRef.current = go;
  });
  // 알림으로 들어온 이동: 오늘 신호는 데이터셋 목록을 읽은 뒤에 (그 전략 시장의 데이터를 고르려고)
  useEffect(() => {
    if (!restored || !pendingLink) return;
    if (pendingLink.startsWith("#run/scan") && datasets.length === 0) return;
    const l = pendingLink;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 한 번 쓰면 비운다
    setPendingLink(null);
    goRef.current(l);
  }, [restored, pendingLink, datasets]);

  const save = async (s: Spec) => {
    const name = prompt("저장할 이름", s.name || "") ?? "";
    if (!name.trim()) return;
    try {
      const { text } = await api<{ text: string }>("/api/to-text", { body: { ...s, name: name.trim() } });
      const summary = result?.kind === "single" && !detail ? result.summary : (detail?.summary ?? null);
      // 같은 이름이 있으면 덮어쓸지 묻는다
      const same = (await api<Strategy[]>("/api/strategies")).find((x) => x.name === name.trim());
      if (same) {
        if (!confirm(`'${same.name}' 이(가) 이미 저장돼 있습니다.\n덮어쓸까요? (취소하면 저장하지 않습니다. 다른 이름으로 저장하려면 취소 후 다시 저장을 누르세요.)`))
          return;
        await api(`/api/strategies/${same.id}`, {
          method: "PUT",
          body: { name: same.name, text, note: same.note, last_summary: summary },
        });
        setSpec({ ...s, name: name.trim() });
        flash("덮어썼습니다");
        return;
      }
      await api("/api/strategies", { body: { name: name.trim(), text, last_summary: summary } });
      setSpec({ ...s, name: name.trim() });
      flash("저장했습니다");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  // 모투 새 소식 개수: 처음 열 때와 10분마다
  useEffect(() => {
    if (needLogin) return;
    const check = () =>
      api<{ unseen: number }>("/api/paper/news?limit=1")
        .then((r) => setNewsCount(r.unseen))
        .catch(() => {});
    check();
    const t = setInterval(check, 10 * 60 * 1000);
    return () => clearInterval(t);
  }, [needLogin]);

  const current = datasets.find((d) => d.name === dataset);
  const showDataset = datasets.length > 0 && ["run", "explore", "saved", "journal"].includes(tab);

  return (
    <div className="mx-auto min-h-dvh max-w-3xl px-4 pb-28 pt-4 fold:max-w-6xl fold:pb-10 fold:pl-[5.25rem] fold:pr-4 lg:pl-24 lg:pr-6">
      <header className="mb-4 flex items-center justify-between gap-2">
        <h1 className="flex shrink-0 items-center gap-2 text-lg font-bold">
          {/* eslint-disable-next-line @next/next/no-img-element -- 정적 내보내기라 next/image 최적화를 못 씀 */}
          <img src="/icon-192.png" alt="" width={24} height={24} className="rounded-md" />
          {/* 휴대폰에서 데이터셋 선택이 보일 땐 글자 이름을 숨겨 데이터셋 이름이 잘리지 않게 (화면 읽기 프로그램엔 그대로) */}
          <span className={showDataset ? "sr-only fold:not-sr-only" : ""}>Autobull</span>
        </h1>
        <div className="flex min-w-0 items-center gap-2">
        {showDataset && (
          // 휴대폰: 글자 크기를 줄일 수 없는 선택 상자(16px, iOS 확대 방지) 위에 작은 이름표를 보여 주고 상자는 투명하게 겹친다.
          // 누르면 기기 기본 목록이 전체 이름으로 뜬다. 넓은 화면은 원래 선택 상자 그대로.
          <div className="relative min-w-0 rounded-lg has-[select:focus-visible]:outline has-[select:focus-visible]:outline-2 has-[select:focus-visible]:outline-accent">
            <span
              aria-hidden="true"
              className="pointer-events-none flex items-center gap-1 rounded-lg border border-border bg-card px-2.5 py-1 text-sm fold:hidden"
            >
              <span className="truncate">{current?.label ?? ""}</span>
              <span className="text-[10px] text-faint">▼</span>
            </span>
            <select
              aria-label="데이터셋"
              value={dataset}
              onChange={(e) => {
                setDataset(e.target.value);
                writeLS(KEY_DATASET, e.target.value);
                const d = datasets.find((x) => x.name === e.target.value);
                if (d) setSpec(fitToDataset(spec, d));
              }}
              className="absolute inset-0 h-full opacity-0 fold:static fold:!w-auto fold:py-1 fold:opacity-100"
            >
              {datasets.map((d) => (
                <option key={d.name} value={d.name} disabled={!d.ready}>
                  {d.label}
                  {d.ready ? "" : " (준비 안 됨)"}
                </option>
              ))}
            </select>
          </div>
        )}
          {/* 알림함 (안 읽은 개수) */}
          {!needLogin && <InboxButton count={unread} onOpen={() => setInboxOpen(true)} />}
          {/* 설명 글 간단히 / 자세히 (이 기기에 기억) */}
          <ExplainToggle />
        </div>
      </header>

      {needLogin && <Login onDone={loadDatasets} />}
      {!needLogin && <KrxBanner />}
      {!needLogin && tab !== "more" && <ExpiryBanner onOpen={() => setTab("more")} />}

      {!needLogin && groupOf(tab).tabs.length > 1 && (
        <div className="mb-4 flex gap-1 rounded-xl border border-border bg-card p-1" role="tablist">
          {groupOf(tab).tabs.map(([k, label, sub]) => (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={tab === k}
              onClick={() => setTab(k)}
              className={`flex flex-1 flex-col items-center justify-center gap-x-1.5 rounded-lg px-1 py-2 text-sm fold:flex-row ${tab === k ? "bg-accent-soft font-semibold text-accent" : "text-muted"}`}
            >
              <span>
                {label}
                {k === "paper" && newsCount > 0 && <span className="ml-1 text-xs text-critical">●</span>}
              </span>
              {sub && <span className="text-[10px] font-normal fold:text-xs">{sub}</span>}
            </button>
          ))}
        </div>
      )}

      {!needLogin && tab === "today" && (
        <Today
          newsCount={newsCount}
          onGo={(t) => {
            setTab(t);
            window.scrollTo({ top: 0 });
          }}
          onTradeCalendar={(d) => {
            setCalJump(d);
            setTab("auto");
            window.scrollTo({ top: 0 });
          }}
        />
      )}

      {!needLogin && tab === "run" && (
        <>
          {current?.meta && (
            <p className="mb-3 text-xs text-faint">
              데이터 {current.meta.start} ~ {current.meta.end} · {current.meta.codes.toLocaleString("ko-KR")}종목
              {current.synthetic && " · ⚠ 가상 데이터"}
              {current.meta.provisional && (
                <span className="block text-warning">
                  {current.meta.provisional.date.slice(5)} 자료는 저녁 임시값(야후)입니다. 다음 날 아침 KRX 공식 값으로 바뀝니다.
                </span>
              )}
            </p>
          )}
          {/* 폴드(37.5rem~): 왼쪽 조건 · 오른쪽 결과 (64rem~ 결과 칸을 조금 넓게) · 좁은 화면은 위아래 */}
          <div className="fold:grid fold:grid-cols-2 fold:items-start fold:gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
          {/* 넓은 화면: 결과가 길어도 조건과 '검증 실행' 막대가 늘 보이게 왼쪽 칸을 붙여 두고 그 안에서 스크롤 */}
          <div className="min-w-0 fold:sticky fold:top-4 fold:max-h-[calc(100dvh-2rem)] fold:overflow-y-auto fold:pr-1">
          <Editor
            spec={spec}
            setSpec={setSpec}
            onRun={(s) => run(s)}
            onScan={(s) => doScan(s, dataset)}
            dataset={current}
            running={running}
            onSave={save}
          />
          {error && (
            <p className="mt-4 whitespace-pre-wrap rounded-xl border border-critical/40 bg-card p-3 text-sm text-critical">
              ⚠ {error}
            </p>
          )}
          {restoredAt && (result || scan) && (
            <div className="mt-6 flex items-center justify-between gap-2 rounded-xl border border-border bg-card px-3 py-2 text-xs text-muted">
              <span>
                지난번 {scan ? "오늘 신호" : "검증"} 결과입니다 ({new Date(restoredAt).toLocaleString("ko-KR", { dateStyle: "short", timeStyle: "short" })}
                ).{" "}
                {scan && autoScan?.state === "running" ? (
                  <span className="text-accent">최신 데이터({autoScan.end.slice(5).replace("-", "/")})로 다시 계산 중…</span>
                ) : scan && autoScan?.state === "failed" ? (
                  <span className="text-warning">최신 데이터로 다시 계산하지 못했어요 ({autoScan.msg}) · &apos;다시 실행&apos;을 눌러 주세요</span>
                ) : (
                  "그 뒤 데이터가 갱신됐을 수 있어요."
                )}
              </span>
              <button
                type="button"
                disabled={running}
                onClick={() => (scan ? doScan(scan.spec, dataset) : run(runSpec))}
                className="shrink-0 rounded-lg border border-accent px-2.5 py-1 font-semibold text-accent disabled:opacity-50"
              >
                다시 실행
              </button>
            </div>
          )}
          </div>
          <div className="min-w-0">
          {!scan && !result && (
            <div className="hidden rounded-xl border border-dashed border-border p-4 text-sm text-muted fold:block">
              조건을 고르고 &apos;검증 실행&apos;을 누르면 결과가 여기에 나와요 · &apos;오늘 신호&apos;는 마지막 거래일에 조건에 맞는 종목
            </div>
          )}
          {scan && (
            <section id="scan" className="mt-6 scroll-mt-4 fold:mt-0">
              <h2 className="mb-3 flex flex-wrap items-baseline gap-x-2 text-lg font-bold">
                오늘 신호
                <StrategyTag name={scan.spec.name} />
              </h2>
              <ScanResults
                r={scan}
                tone={strategyTone(scan.spec.name)}
                onBacktest={() => run(scan.spec)}
                onFlash={flash}
                onRecord={async (row) => {
                  let text = "";
                  try {
                    text = (await api<{ text: string }>("/api/to-text", { body: scan.spec })).text;
                  } catch {}
                  setJournalPrefill({
                    code: row.code,
                    name: row.name,
                    market: row.market,
                    signal_date: row.signal_date,
                    strategy_id: null,
                    strategy_name: scan.spec.name || "오늘 신호 조건",
                    strategy_text: text,
                    price: row.fill_price ?? row.limit ?? row.close,
                    date: row.fill_date,
                  });
                  setTab("journal");
                }}
              />
            </section>
          )}
          {result && (
            <section id="results" className="mt-6 scroll-mt-4 fold:mt-0">
              <h2 className="mb-3 flex flex-wrap items-baseline gap-x-2 text-lg font-bold">
                {result.kind === "sweep" ? "비교 결과" : "검증 결과"}
                <StrategyTag name={result.kind === "sweep" ? result.variants[0]?.spec.name : result.spec.name} />
              </h2>
              <Results
                result={result}
                detail={detail}
                runSpec={runSpec}
                onPick={(s) => run(s, true)}
                onBack={() => setDetail(null)}
                onLoadText={async (text) => {
                  try {
                    const r = await api<{ spec: Spec }>("/api/parse", { body: { text } });
                    setSpec(r.spec);
                    window.scrollTo({ top: 0, behavior: "smooth" });
                    flash("조건을 불러왔습니다. '검증 실행'을 누르세요");
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              />
            </section>
          )}
          </div>
          </div>
        </>
      )}

      {!needLogin && tab === "saved" && (
        <Saved
          onScan={async (st) => {
            try {
              const r = await api<{ spec: Spec }>("/api/parse", { body: { text: st.text } });
              const named = { ...r.spec, name: st.name };
              const fitted = current ? fitToDataset(named, current) : named;
              setSpec(fitted);
              setTab("run");
              await doScan(fitted, dataset);
            } catch (e) {
              setError((e as Error).message);
              setTab("run");
            }
          }}
          onLoad={async (st) => {
            try {
              const r = await api<{ spec: Spec }>("/api/parse", { body: { text: st.text } });
              // 저장된 전략 이름을 결과 제목에 표시, 시장은 지금 고른 데이터에 맞춘다
              const named = { ...r.spec, name: st.name };
              setSpec(current ? fitToDataset(named, current) : named);
              setResult(null);
              setDetail(null);
              setTab("run");
            } catch (e) {
              setError((e as Error).message);
              setTab("run");
            }
          }}
        />
      )}
      {!needLogin && tab === "explore" && (
        <Explore
          spec={spec}
          dataset={current}
          onSetSpec={(s) => setSpec(current ? fitToDataset(s, current) : s)}
          onUse={(s) => {
            const f = current ? fitToDataset(s, current) : s;
            setSpec(f);
            setTab("run");
            run(f);
          }}
        />
      )}
      {!needLogin && tab === "journal" && (
        <Journal dataset={current} prefill={journalPrefill} onPrefillUsed={clearPrefill} />
      )}
      {!needLogin && tab === "auto" && (
        <div className="space-y-3">
          <div className="flex items-center gap-2.5 rounded-xl bg-accent-soft px-3 py-2.5 text-xs text-accent">
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className="shrink-0">
              <path d="M12 3l9 16H3z" />
              <path d="M12 10v4M12 17h.01" />
            </svg>
            <span>
              키움 <b>모의투자</b> 계좌로 <b>실제 주문</b>이 나갑니다. 앱 안에서 계산만 하는 모투는 &apos;앱 모의&apos;에 있어요.
            </span>
          </div>
          {/* 장중 실시간 감시(WatchCard)는 키움 자동 화면의 '설정'으로 옮김 */}
          <AutoTrade onFlash={flash} jumpDate={calJump} onJumpUsed={clearCalJump} focus={autoFocus} onFocusUsed={clearAutoFocus} />
        </div>
      )}
      {!needLogin && tab === "paper" && (
        <Paper
          spec={spec}
          dataset={dataset}
          currency={current?.currency ?? "KRW"}
          onFlash={flash}
          onNewsSeen={clearNews}
          onLoadSpec={(sp) => {
            setSpec(current ? fitToDataset(sp, current) : sp);
            setResult(null);
            setDetail(null);
            setTab("run");
            window.scrollTo({ top: 0 });
          }}
        />
      )}
      {!needLogin && tab === "market" && <Market />}
      {!needLogin && tab === "lab" && <Lab />}
      {!needLogin && tab === "calendar" && <Calendar />}
      {tab === "more" && (
        <div className="space-y-8">
          <div id="more-server" className="scroll-mt-4">
            <Settings onSaved={loadDatasets} />
          </div>
          {!needLogin && (
            <div id="more-expiry" className="scroll-mt-4">
              <ExpirySettings />
            </div>
          )}
          {!needLogin && (
            <div id="more-push" className="scroll-mt-4">
              <PushSettings />
            </div>
          )}
          {!needLogin && (
            <div id="more-keys" className="scroll-mt-4">
              <BrokerSettings />
            </div>
          )}
          {!needLogin && <DartSettings />}
          {!needLogin && <FredSettings />}
          {!needLogin && <EcosSettings />}
          {!needLogin && (
            <section>
              <h2 className="mb-3 text-lg font-bold">제작 노트</h2>
              <button
                type="button"
                onClick={() => setNotes(true)}
                className="w-full rounded-xl border border-border bg-card p-4 text-left"
              >
                <div className="font-medium">지금까지 만든 것 정리</div>
                <div className="mt-0.5 text-xs text-muted">구조 · 서버의 하루 · 계산 방식 · 탭별 기능 · 전략 연구 결과 · 만든 순서 · 관리 방법</div>
              </button>
            </section>
          )}
          {!needLogin && (
            <section>
              <h2 className="mb-3 text-lg font-bold">도움말</h2>
              <Help />
            </section>
          )}
        </div>
      )}

      {notes && <Notes onClose={() => setNotes(false)} />}
      {inboxOpen && <InboxSheet onClose={() => setInboxOpen(false)} onGo={(l) => setPendingLink(l)} onUnread={setUnread} />}

      {toast && (
        <div className="fixed inset-x-0 bottom-24 z-40 fold:bottom-8 mx-auto w-fit rounded-full bg-foreground px-4 py-2 text-sm text-background">
          {toast}
        </div>
      )}

      {/* 폰: 아래 메뉴 / 폴드 펼침·태블릿(넓은 화면): 왼쪽 세로 메뉴 */}
      <nav
        aria-label="주 메뉴"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-border bg-nav/95 pb-[env(safe-area-inset-bottom)] backdrop-blur fold:inset-y-0 fold:right-auto fold:w-16 fold:border-r fold:border-t-0 fold:pb-0"
      >
        <div className="mx-auto grid max-w-3xl grid-cols-6 fold:mt-16 fold:grid-cols-1 fold:gap-2">
          {GROUPS.map((g) => {
            const on = groupOf(tab) === g;
            return (
              <button
                key={g.label}
                type="button"
                onClick={() => {
                  if (!on) setTab(g.tabs[0][0]);
                  window.scrollTo({ top: 0 });
                }}
                aria-current={on ? "page" : undefined}
                className={`relative mx-1 flex flex-col items-center gap-1 rounded-xl py-2.5 text-[11px] transition-colors ${on ? "bg-nav-on font-semibold text-accent" : "text-muted"}`}
              >
                <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={on ? 2 : 1.7} strokeLinecap="round" strokeLinejoin="round">
                  <path d={g.icon} />
                </svg>
                {g.label}
                {g.label === "매매" && newsCount > 0 && (
                  <span className="absolute right-[calc(50%-20px)] top-1.5 min-w-4 rounded-full bg-critical px-1 text-[10px] font-semibold leading-4 text-background">
                    {newsCount > 9 ? "9+" : newsCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </nav>
    </div>
  );
}

function Login({ onDone }: { onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <form
      className="space-y-3 rounded-xl border border-border bg-card p-4"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          const r = await api<{ token: string }>("/api/login", { body: { password: pw } });
          setToken(r.token);
          onDone();
        } catch (e2) {
          setErr((e2 as Error).message);
        }
      }}
    >
      <h2 className="font-semibold">로그인</h2>
      <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} placeholder="비밀번호" autoFocus />
      {err && <p className="text-sm text-critical">⚠ {err}</p>}
      <button className="w-full rounded-xl bg-accent-fill py-3 font-semibold text-on-accent">들어가기</button>
    </form>
  );
}

function Saved({ onLoad, onScan }: { onLoad: (s: Strategy) => void; onScan: (s: Strategy) => void }) {
  const [items, setItems] = useState<Strategy[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => {
    api<Strategy[]>("/api/strategies")
      .then(setItems)
      .catch((e) => setErr((e as Error).message));
  }, []);
  useEffect(load, [load]);
  if (err) return <p className="text-sm text-critical">⚠ {err}</p>;
  if (!items) return <p className="text-sm text-muted">불러오는 중…</p>;
  if (!items.length) return <p className="text-sm text-muted">저장한 전략이 없습니다. 검증 화면에서 &apos;저장&apos;을 누르세요.</p>;
  return (
    <ul className="space-y-2">
      {items.map((s) => (
        <li key={s.id} className="rounded-xl border border-border bg-card p-3">
          <div className="flex items-start justify-between gap-2">
            <button type="button" className="min-w-0 flex-1 text-left" onClick={() => onLoad(s)}>
              <div className="font-medium">{s.name}</div>
              <div className="truncate text-xs text-muted">{s.text.split("\n").slice(1, 3).join(" ")}</div>
              {s.last_summary && (
                <div className="tabular mt-1 text-xs text-faint">
                  저장 당시: {s.last_summary.n_complete}건 · 성공률 {pct(s.last_summary.success_rate)} · 평균{" "}
                  {pct(s.last_summary.avg_ret, 2, true)}
                </div>
              )}
              <div className="text-[11px] text-faint">{s.updated_at.replace("T", " ")}</div>
            </button>
            <button
              type="button"
              className="shrink-0 rounded-lg bg-accent-fill px-2.5 py-1.5 text-xs font-semibold text-on-accent"
              onClick={() => onScan(s)}
            >
              오늘 신호
            </button>
            <button
              type="button"
              className="text-xs text-critical"
              onClick={async () => {
                if (!confirm(`'${s.name}' 을(를) 삭제할까요?`)) return;
                await api(`/api/strategies/${s.id}`, { method: "DELETE" });
                load();
              }}
            >
              삭제
            </button>
          </div>
        </li>
      ))}
    </ul>
  );
}

interface Reference {
  fields: { name: string; desc: string }[];
  functions: { name: string; desc: string; example: string }[];
  logic: string[];
}

const EXAMPLE_TEXT = `[신호]
거래량 >= 거래량(1) * 5
AND 등락률 >= 12

[매수]
지정가 = (시가 + 종가) / 2
유효기간 = 5

[청산]
목표 = 3
기준 = 고가
손절 = 없음
보유기간 = 10

[대상]
시장 = 코스피, 코스닥
기간 = 2010-01-01 ~ 오늘
제외 = 스팩, 우선주`;

const TREND_EXIT = `[청산]
목표 = 없음
손절 = 8
보유기간 = 120
추적손절 = 10
청산조건 = 종가 < 이평(종가, 20)`;

function Help() {
  const [ref, setRef] = useState<Reference | null>(null);
  useEffect(() => {
    api<Reference>("/api/reference").then(setRef).catch(() => setRef(null));
  }, []);
  return (
    <div className="space-y-4 text-sm leading-relaxed">
      <section className="rounded-xl border border-border bg-card p-4">
        <h2 className="mb-2 font-semibold">어떻게 계산하나요?</h2>
        <ol className="list-decimal space-y-1 pl-5 text-muted">
          <li>대상 기간의 모든 종목·모든 날에서 신호 조건을 만족하는 날을 찾습니다.</li>
          <li>매수 방식에 따라 체결 여부를 봅니다. 지정가는 다음 날부터 유효기간 동안 저가가 지정가 이하로 내려오면 체결입니다 (시가가 더 낮으면 시가 체결).</li>
          <li>체결 후 보유기간 안에 목표가(고가 기준)에 닿으면 성공, 손절가(저가 기준)에 닿으면 손절, 둘 다 아니면 마지막 날 종가로 청산합니다.</li>
          <li>
            추적손절을 넣으면 매수 후 최고가(전날까지의 고가)에서 그 비율만큼 빠질 때 팝니다. 청산 조건식을 넣으면 장 마감 때 그 식이 참인
            다음 날 시가에 팝니다. 여러 청산 규칙 중 먼저 걸리는 쪽으로 청산하며, 목표를 &apos;없음&apos;으로 두면 성공률은 &apos;이익으로 끝난 비율&apos;이 됩니다.
          </li>
          <li>같은 날 목표와 손절에 모두 닿은 경우처럼 일봉으로 순서를 알 수 없으면 &apos;불확실&apos;로 표시하고, 기본 성공률은 불리한 쪽(보수적)으로 계산합니다.</li>
          <li>같은 매수·청산 규칙으로 &apos;아무 날이나 샀을 때&apos;의 성공률을 함께 계산해 조건의 효과를 비교합니다.</li>
        </ol>
      </section>
      <section className="rounded-xl border border-border bg-card p-4">
        <h2 className="mb-2 font-semibold">조건식 예시</h2>
        <pre className="overflow-x-auto rounded-lg bg-background p-3 text-xs">{EXAMPLE_TEXT}</pre>
        <p className="mt-2 text-muted">추세를 길게 따라가는 청산 예시 (목표 없이 추적손절·조건식으로 팔기):</p>
        <pre className="mt-1 overflow-x-auto rounded-lg bg-background p-3 text-xs">{TREND_EXIT}</pre>
        <p className="mt-2 text-muted">
          숫자 자리에 <code>[10, 12, 15]</code> 처럼 쓰면 각 값으로 모두 돌려 비교표를 만듭니다. 조립 화면의 숫자 칸은 <code>3, 5, 7</code> 처럼 쉼표로 씁니다.
        </p>
      </section>
      {ref && (
        <>
          <section className="rounded-xl border border-border bg-card p-4">
            <h2 className="mb-2 font-semibold">값</h2>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              {ref.fields.map((f) => (
                <div key={f.name} className="contents">
                  <dt className="font-medium">{f.name}</dt>
                  <dd className="text-muted">{f.desc}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-2 text-muted">숫자 뒤에 만·억·조를 붙일 수 있습니다 (예: 거래대금 &gt;= 100억). % 기호는 쓰지 않습니다.</p>
          </section>
          <section className="rounded-xl border border-border bg-card p-4">
            <h2 className="mb-2 font-semibold">함수</h2>
            <ul className="space-y-2">
              {ref.functions.map((f) => (
                <li key={f.name}>
                  <div className="font-medium">{f.name}</div>
                  <div className="text-muted">{f.desc}</div>
                  <code className="text-xs text-accent">{f.example}</code>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-muted">논리: {ref.logic.join(" · ")}</p>
          </section>
        </>
      )}
    </div>
  );
}

function readTheme(): string {
  try {
    return (typeof window !== "undefined" && localStorage.getItem("sbt-theme")) || "dark";
  } catch {
    return "dark";
  }
}

function Settings({ onSaved }: { onSaved: () => void }) {
  const [url, setUrl] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [theme, setTheme] = useState(readTheme);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- 저장된 주소를 입력칸에 채운다
  useEffect(() => setUrl(apiUrl()), []);
  const pickTheme = (t: string) => {
    setTheme(t);
    try {
      localStorage.setItem("sbt-theme", t);
    } catch {}
    const root = document.documentElement;
    if (t === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", t);
    syncThemeColor();
  };
  return (
    <div className="space-y-4">
      <section className="space-y-3 rounded-xl border border-border bg-card p-4">
        <h2 className="font-semibold">화면</h2>
        <div className="flex gap-1 rounded-lg border border-border p-1" role="radiogroup" aria-label="화면 밝기">
          {[
            ["dark", "어둡게"],
            ["light", "밝게"],
            ["system", "기기 설정 따름"],
          ].map(([k, label]) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={theme === k}
              onClick={() => pickTheme(k)}
              className={`flex-1 rounded-md py-2 text-sm ${theme === k ? "bg-accent-chip text-on-accent-chip font-semibold" : "text-muted"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="text-sm text-muted">설명 글</div>
        <ExplainToggle size="md" />
        <p className="text-xs text-faint">간단히: 핵심만 보이고 ⓘ 를 누르면 그 항목 설명이 펼쳐집니다 · 자세히: 설명이 처음부터 다 보입니다 (이 기기에만 기억)</p>
      </section>
      <section className="space-y-3 rounded-xl border border-border bg-card p-4">
        <h2 className="font-semibold">분석 서버 주소</h2>
        <Swap label="서버 주소" className="text-sm text-muted" short={<p>보통은 비워 두세요.</p>}>
          <p>보통은 비워 두면 됩니다(이 화면을 연 주소의 서버를 사용). 화면을 다른 곳(예: Vercel)에 올린 경우에만 서버 주소를 넣으세요.</p>
        </Swap>
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://..." autoCapitalize="off" />
        <div className="flex gap-2">
          <button
            type="button"
            className="flex-1 rounded-xl bg-accent-fill py-2.5 font-semibold text-on-accent"
            onClick={async () => {
              setApiUrl(url);
              try {
                const h = await api<{ ok: boolean; auth_required: boolean }>("/api/health");
                setMsg(h.ok ? "연결 성공" + (h.auth_required ? " · 로그인 필요" : "") : "응답 이상");
                onSaved();
              } catch (e) {
                setMsg((e as Error).message);
              }
            }}
          >
            저장 후 연결 확인
          </button>
          <button
            type="button"
            className="rounded-xl border border-border px-4 text-sm"
            onClick={() => {
              setToken("");
              setMsg("로그아웃했습니다");
              onSaved();
            }}
          >
            로그아웃
          </button>
        </div>
        {msg && <p className="text-sm text-muted">{msg}</p>}
      </section>
      <AISettings />
    </div>
  );
}

function AISettings() {
  const { status, reload } = useAIStatus();
  const [limitKrw, setLimitKrw] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [prevLimit, setPrevLimit] = useState<number | null>(null);
  if (status && status.limit_krw !== prevLimit) {
    setPrevLimit(status.limit_krw);
    setLimitKrw(String(status.limit_krw));
  }
  if (!status) return null;

  const save = async (body: Record<string, unknown>) => {
    try {
      await api("/api/ai/settings", { method: "PUT", body });
      setMsg("저장했습니다");
      reload();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };

  return (
    <section className="space-y-3 rounded-xl border border-border bg-card p-4 text-sm">
      <h2 className="font-semibold">AI 질문·해설</h2>
      {!status.enabled ? (
        <Swap label="AI 켜는 법" className="text-muted" short={<p>꺼져 있음</p>}>
          <p>
            꺼져 있음. 서버 <code>.env</code> 에 <code>ANTHROPIC_API_KEY</code> 를 넣고 <code>sudo systemctl restart sbt-api</code> 를
            실행하면 켜집니다. 키는 console.anthropic.com 에서 발급하고 크레딧을 선불 충전해 사용합니다.
          </p>
        </Swap>
      ) : (
        <>
          <div className="tabular rounded-lg bg-background p-3">
            이번 달 사용: <b>{status.month_krw.toLocaleString("ko-KR")}원</b> / 한도 {status.limit_krw.toLocaleString("ko-KR")}원 ·{" "}
            {status.month_count}회
            <div className="mt-2 h-2 rounded-full bg-[var(--bar-track)]">
              <div
                className="h-2 rounded-full bg-accent-fill"
                style={{ width: `${Math.min(100, (status.month_krw / Math.max(1, status.limit_krw)) * 100)}%` }}
              />
            </div>
            <div className="mt-1 text-xs text-faint">
              1회 예상: 질문 약 {status.estimate_krw.translate.toLocaleString("ko-KR")}원 · 해설 약{" "}
              {status.estimate_krw.explain.toLocaleString("ko-KR")}원 (환율 {status.krw_rate.toLocaleString("ko-KR")}원/$ 기준 추정)
            </div>
          </div>
          <label className="block">
            <span className="text-muted">모델</span>
            <select className="mt-1" value={status.model} onChange={(e) => save({ model: e.target.value })}>
              {status.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="text-muted">월 한도 (원)</span>
            <div className="mt-1 flex gap-2">
              <NumInput value={limitKrw} onChange={setLimitKrw} />
              <button
                type="button"
                className="shrink-0 rounded-lg border border-border px-3"
                onClick={() => save({ monthly_limit_usd: Number(limitKrw || 0) / status.krw_rate })}
              >
                저장
              </button>
            </div>
          </label>
          <Explain label="한도">
            <p className="text-xs text-faint">한도에 도달하면 그달에는 AI 기능이 멈춥니다. 조건식 검증은 계속 무료입니다.</p>
          </Explain>
          {msg && <p className="text-muted">{msg}</p>}
        </>
      )}
    </section>
  );
}
