"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Explain } from "./ui/Info";

interface Item {
  id: string;
  name: string;
  date: string | null;
  note?: string;
  auto?: boolean;
  approx?: boolean;
  left: number | null;
  level: "none" | "past" | "soon" | "near" | "ok";
}
interface View {
  items: Item[];
  alert: Item[];
}

const LEVEL: Record<Item["level"], string> = {
  past: "bg-critical/15 text-critical",
  soon: "bg-critical/15 text-critical",
  near: "bg-warning/15 text-warning",
  ok: "bg-border text-muted",
  none: "bg-border text-faint",
};

function dLabel(x: Item): string {
  if (x.left == null) return "날짜 없음";
  if (x.left < 0) return `${-x.left}일 지남`;
  if (x.left === 0) return "오늘 만료";
  return `D-${x.left}`;
}

// 화면 맨 위 띠: 30일 안에 끝나는 키·기간이 있으면 (설정 → 만료 알림에서 날짜 관리)
export function ExpiryBanner({ onOpen }: { onOpen?: () => void }) {
  const [v, setV] = useState<View | null>(null);
  useEffect(() => {
    api<View>("/api/expiry")
      .then(setV)
      .catch(() => setV(null));
  }, []);
  if (!v || v.alert.length === 0) return null;
  const worst = v.alert[0];
  const red = worst.level === "past" || worst.level === "soon";
  return (
    <button
      type="button"
      onClick={onOpen}
      className={`mb-4 block w-full rounded-xl border p-3 text-left text-sm ${red ? "border-critical/40 bg-critical/10" : "border-warning/40 bg-warning/10"}`}
    >
      <div className="font-semibold">⏰ 곧 끝나는 키·기간 {v.alert.length}개</div>
      <div className="mt-0.5 text-xs text-muted">
        {v.alert
          .slice(0, 3)
          .map((x) => `${x.name} ${dLabel(x)}`)
          .join(" · ")}
        {onOpen && " · 누르면 설정"}
      </div>
    </button>
  );
}

// 설정 탭 '만료 알림': 모든 키·기간의 만료일을 한곳에서. 키 값은 다루지 않고 이름·날짜만.
export default function ExpirySettings() {
  const [v, setV] = useState<View | null>(null);
  const [edit, setEdit] = useState<{ id?: string; name: string; date: string; note: string } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setV(await api<View>("/api/expiry"));
    } catch (e) {
      setMsg((e as Error).message);
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 처음 한 번 목록을 불러온다
    load();
  }, [load]);

  const save = async () => {
    if (!edit) return;
    try {
      await api("/api/expiry", { body: { id: edit.id, name: edit.name, date: edit.date || null, note: edit.note } });
      setEdit(null);
      setMsg(null);
      await load();
    } catch (e) {
      setMsg((e as Error).message);
    }
  };
  const del = async (id: string) => {
    if (!confirm("이 항목을 지울까요?")) return;
    await api(`/api/expiry/${id}`, { method: "DELETE" });
    await load();
  };

  return (
    <section id="expiry" className="scroll-mt-4">
      <h2 className="mb-3 text-lg font-bold">만료 알림</h2>
      <div className="space-y-2 rounded-xl border border-border bg-card p-4">
        <Explain label="어떻게 알려 주나요">
          <p className="text-xs text-muted">
            만료 30일·7일·1일 전과 당일에 휴대폰으로 알려요(주말이면 다음 평일 아침). 지난 뒤에는 7일 동안 매일. 30일 안이면 화면 맨 위에도 띠가 떠요. 키 값은 여기
            넣지 않아요 — 이름과 날짜만.
          </p>
        </Explain>
        {!v && !msg && <p className="text-sm text-muted">불러오는 중…</p>}
        <ul className="divide-y divide-border">
          {v?.items.map((x) => (
            <li key={x.id} className="flex items-start gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium">{x.name}</div>
                <div className="tabular text-xs text-muted">
                  {x.date ? `${x.date}${x.approx ? " (대략)" : ""}` : "날짜를 넣어 주세요"}
                  {x.note ? ` · ${x.note}` : ""}
                </div>
              </div>
              <span className={`tabular shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold ${LEVEL[x.level]}`}>{dLabel(x)}</span>
              {!x.auto && (
                <span className="flex shrink-0 gap-2 text-xs">
                  <button
                    type="button"
                    className="text-accent"
                    onClick={() => setEdit({ id: x.id, name: x.name, date: x.date ?? "", note: x.note ?? "" })}
                  >
                    바꾸기
                  </button>
                  {x.id !== "kiwoom-mock-account" && (
                    <button type="button" className="text-faint" onClick={() => del(x.id)}>
                      지우기
                    </button>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
        <p className="text-[11px] text-faint">키움 API 키는 설정 → 키움 증권 연결, KRX 는 띠의 &apos;연장 완료&apos;에서 날짜가 바뀌어요.</p>
        {edit ? (
          <div className="space-y-2 rounded-lg border border-border p-3">
            <input
              className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm"
              placeholder="이름 (예: 키움 모의투자 기간)"
              value={edit.name}
              onChange={(e) => setEdit({ ...edit, name: e.target.value })}
            />
            <input
              type="date"
              className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm"
              value={edit.date}
              onChange={(e) => setEdit({ ...edit, date: e.target.value })}
            />
            <input
              className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm"
              placeholder="메모 (어디서 연장하는지 등 · 키 값은 넣지 마세요)"
              value={edit.note}
              onChange={(e) => setEdit({ ...edit, note: e.target.value })}
            />
            <div className="flex gap-2">
              <button type="button" onClick={save} className="rounded-lg bg-accent-fill px-3 py-1.5 text-xs font-semibold text-on-accent">
                저장
              </button>
              <button type="button" onClick={() => setEdit(null)} className="rounded-lg border border-border px-3 py-1.5 text-xs">
                취소
              </button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setEdit({ name: "", date: "", note: "" })}
            className="rounded-lg border border-border px-3 py-1.5 text-xs"
          >
            + 항목 더하기
          </button>
        )}
        {msg && <p className="text-xs text-critical">⚠ {msg}</p>}
      </div>
    </section>
  );
}
