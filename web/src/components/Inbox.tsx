"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useBackClose } from "@/lib/useBackClose";

// 앱 안 알림함: 서버가 보낸 알림을 모두 남겨 두고(휴대폰 알림을 지워도 여기엔 남음), 누르면 해당 화면으로.
// 목록 모양은 'B 왼쪽 테두리 띠': 카드 왼쪽 5px 종류 색 · 안 읽은 건 빨간 점 · 경고만 빨간 바탕.

export interface Notif {
  id: number;
  ts: string;
  kind: string; // signal · watch · auto_mock · auto_real · warn · info
  color: string; // lime · lav · honey · red · gray 또는 전략 #RRGGBB
  title: string;
  body: string;
  link: string;
  read: boolean;
}

// 종류 색 이름 → globals.css 토큰 (라이트·다크 둘 다 맞게)
const COLOR_VAR: Record<string, string> = {
  lime: "var(--mid)",
  lav: "var(--on-lav)",
  honey: "var(--accent-fill)",
  red: "var(--critical)",
  gray: "var(--faint)",
};
export const notifColor = (c: string) => COLOR_VAR[c] ?? (/^#[0-9a-fA-F]{6}$/.test(c) ? c : "var(--faint)");

const when = (ts: string) => `${+ts.slice(5, 7)}/${+ts.slice(8, 10)} ${ts.slice(11, 16)}`;

export async function markRead(ids: number[] | "all"): Promise<number | null> {
  try {
    const r = await api<{ unread: number }>("/api/notifications/read", { body: ids === "all" ? { all: true } : { ids } });
    return r.unread;
  } catch {
    return null;
  }
}

// 안 읽은 개수: 화면이 보일 때 60초마다 · 다시 보일 때 바로 (가볍게 개수만)
export function useUnread(on: boolean): [number, (n?: number) => void] {
  const [n, setN] = useState(0);
  const load = useCallback(() => {
    api<{ unread: number }>("/api/notifications/unread").then(
      (r) => setN(r.unread),
      () => {},
    );
  }, []);
  const refresh = useCallback((v?: number) => (typeof v === "number" ? setN(v) : load()), [load]);
  useEffect(() => {
    if (!on) return;
    load();
    const t = setInterval(() => document.visibilityState === "visible" && load(), 60_000);
    const onVis = () => document.visibilityState === "visible" && load();
    document.addEventListener("visibilitychange", onVis);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [on, load]);
  return [n, refresh];
}

export function InboxButton({ count, onOpen }: { count: number; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`알림함${count ? ` · 안 읽은 알림 ${count}개` : ""}`}
      className="relative flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted"
    >
      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8" />
        <path d="M10.3 20a1.9 1.9 0 0 0 3.4 0" />
      </svg>
      {count > 0 && (
        <span className="tabular absolute -right-1.5 -top-1.5 min-w-[1.15rem] rounded-full bg-critical px-1 text-center text-[10px] font-bold leading-[1.15rem] text-background">
          {count > 99 ? "99+" : count}
        </span>
      )}
    </button>
  );
}

// 알림함 (휴대폰: 화면 가득 · 넓은 화면: 오른쪽 칸). 휴대폰 '뒤로'로 닫힌다
export function InboxSheet({ onClose, onGo, onUnread }: { onClose: () => void; onGo: (link: string) => void; onUnread: (n: number) => void }) {
  const [items, setItems] = useState<Notif[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const back = useBackClose(true, onClose);
  useEffect(() => {
    back.push();
    api<{ items: Notif[]; unread: number }>("/api/notifications?limit=150").then(
      (r) => {
        setItems(r.items);
        onUnread(r.unread);
      },
      (e) => setErr((e as Error).message),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 열 때 한 번
  }, []);
  const open = async (it: Notif) => {
    if (!it.read) {
      setItems((xs) => xs?.map((x) => (x.id === it.id ? { ...x, read: true } : x)) ?? xs);
      const n = await markRead([it.id]);
      if (n != null) onUnread(n);
    }
    // 바로 닫고 (휴대폰 '뒤로' 기록도 되돌림) 해당 화면으로
    onClose();
    if (window.history.state?.sbtOverlay) window.history.back();
    if (it.link) onGo(it.link);
  };
  const allRead = async () => {
    setItems((xs) => xs?.map((x) => ({ ...x, read: true })) ?? xs);
    const n = await markRead("all");
    if (n != null) onUnread(n);
  };
  const unread = items?.filter((x) => !x.read).length ?? 0;
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="알림함">
      <button type="button" aria-label="닫기" onClick={back.close} className="absolute inset-0 hidden bg-black/40 fold:block" />
      <div className="relative flex h-full w-full flex-col bg-background fold:max-w-md fold:border-l fold:border-border">
        <header className="flex items-center gap-2 border-b border-border px-4 py-3 pt-[calc(0.75rem+env(safe-area-inset-top))]">
          <h2 className="min-w-0 flex-1 font-semibold">
            알림함 {unread > 0 && (
              <span className="text-sm font-normal text-muted">
                안 읽음 <span className="tabular">{unread}</span>
              </span>
            )}
          </h2>
          <button
            type="button"
            disabled={!unread}
            onClick={allRead}
            className="min-h-9 rounded-lg border border-border px-3 text-sm disabled:opacity-40"
          >
            모두 읽음
          </button>
          <button type="button" onClick={back.close} className="min-h-9 rounded-lg border border-border px-3 text-sm">
            닫기
          </button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3 pb-[calc(1rem+env(safe-area-inset-bottom))]">
          {err && <p className="text-sm text-critical">⚠ {err}</p>}
          {!items && !err && <p className="text-sm text-muted">불러오는 중…</p>}
          {items?.length === 0 && <p className="p-2 text-sm text-muted">받은 알림이 없어요. 신호·키움 자동·모투 소식이 오면 여기에 남아요.</p>}
          <ul className="space-y-2">
            {items?.map((it) => {
              const warn = it.kind === "warn";
              return (
                <li key={it.id}>
                  <button
                    type="button"
                    onClick={() => open(it)}
                    aria-label={`${it.read ? "" : "안 읽음 · "}${it.title} · ${when(it.ts)}`}
                    className={`relative block w-full rounded-xl border border-l-[5px] px-3 py-2.5 text-left ${
                      warn ? "border-critical/40 bg-critical/10" : "border-border bg-card"
                    }`}
                    style={{ borderLeftColor: notifColor(it.color) }}
                  >
                    {!it.read && <span aria-hidden className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-critical" />}
                    <span className="flex items-baseline justify-between gap-2">
                      <b className={`min-w-0 text-[13px] ${warn ? "text-critical" : ""}`}>{it.title}</b>
                      <time className="tabular shrink-0 text-xs text-muted" dateTime={it.ts}>
                        {when(it.ts)}
                      </time>
                    </span>
                    {it.body && (
                      <span className="mt-0.5 line-clamp-4 block whitespace-pre-line text-[13px] text-muted">{it.body}</span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
          {items && items.length > 0 && <p className="mt-3 text-center text-[11px] text-faint">최근 300건 · 60일까지 남아요 · 누르면 해당 화면으로</p>}
        </div>
      </div>
    </div>
  );
}
