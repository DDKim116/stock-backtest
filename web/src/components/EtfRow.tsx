"use client";

import { useState } from "react";
import { type EtfOrder, type EtfView, md, won, wonShort } from "@/lib/auto";
import { pct, retClass } from "@/lib/format";
import NumInput from "./NumInput";
import { Explain, InfoButton, InfoGroup, Swap } from "./ui/Info";

// 노는 돈 → 코스피200 ETF: 매매 탭(오늘·설정)과 홈 보유에 같이 쓰는 조각들.
// v2b 포지션과 따로 (목표·손절·기간 규칙 없음) — 서버 autotrade_etf.py.

// 지금 가격(실시간 시세가 있으면 그것)으로 평가액·수익률
export function etfLive(e: EtfView, price?: number | null) {
  const p = price ?? e.hold.price;
  const value = p ? e.hold.qty * p : e.hold.value;
  const ret = p && e.hold.avg ? (p / e.hold.avg - 1) * 100 : e.hold.ret;
  const pnl = p && e.hold.avg ? e.hold.qty * (p - e.hold.avg) : null;
  return { price: p ?? null, value, ret, pnl };
}

// 켜짐/꺼짐/모름 칩 (색만으로 구분하지 않게 글자도)
export function SignalChip({ e }: { e: EtfView }) {
  const on = e.signal.on;
  if (!e.conf.enabled) return <span className="whitespace-nowrap rounded-md border border-border px-1.5 py-0.5 text-[11px] text-faint">기능 꺼짐</span>;
  return on === true ? (
    <span className="whitespace-nowrap rounded-md bg-accent-chip px-1.5 py-0.5 text-[11px] font-bold text-on-accent-chip">ON · 들기</span>
  ) : on === false ? (
    <span className="whitespace-nowrap rounded-md bg-sky-soft px-1.5 py-0.5 text-[11px] font-bold text-on-sky">OFF · 현금</span>
  ) : (
    <span className="whitespace-nowrap rounded-md bg-warning/15 px-1.5 py-0.5 text-[11px] font-bold text-warning">모름 · 안 삼</span>
  );
}

// '코스피 2,950 · 100일선 2,800 (+5.3%) · 40일선 2,900 (+1.7%) · 12/2 종가' (두 선 사이면 '그대로')
const num = (v?: number) => Math.round(v ?? 0).toLocaleString("ko-KR");
const sg = (v?: number) => `${(v ?? 0) > 0 ? "+" : ""}${(v ?? 0).toFixed(1)}%`;
export function signalText(e: EtfView): string {
  const s = e.signal;
  if (s.on == null) return s.why ?? "신호 모름";
  return `코스피 ${num(s.close)} · ${s.ma_days ?? e.conf.entry_ma}일선 ${num(s.ma)} (${sg(s.gap)}) · ${s.exit_days ?? e.conf.exit_ma}일선 ${num(s.ma_exit)} (${sg(s.gap_exit)}) · ${md(s.basis)} 종가${s.kept ? " · 높은 선 아래라 쉬는 중" : ""}`;
}
const ruleText = (c: { entry_ma: number; exit_ma: number }) =>
  `${c.entry_ma}일선·${c.exit_ma}일선 둘 다 위면 사고, 둘 중 높은 선 아래로 내려오면 팔아요 (정배열이면 ${c.exit_ma}일선, 역배열이면 ${c.entry_ma}일선)`;

const STATUS: Record<string, string> = {
  sending: "보내는 중",
  sent: "주문함",
  unknown: "결과 확인 중",
  done: "체결",
  nofill: "미체결",
  failed: "실패",
};
export const orderText = (o: EtfOrder) =>
  `${o.side === "buy" ? "매수" : "매도"} ${o.filled ? `${o.filled.toLocaleString("ko-KR")}/` : ""}${o.qty.toLocaleString("ko-KR")}주 · ${STATUS[o.status] ?? o.status}${
    o.filled && o.amount ? ` @${Math.round(o.amount / o.filled).toLocaleString("ko-KR")}` : ""
  }`;

// 매매 탭 '오늘': 보유 아래 ETF 한 칸
export function EtfCard({ e, price }: { e: EtfView; price?: number | null }) {
  const l = etfLive(e, price);
  return (
    <InfoGroup>
      <section className="rounded-xl border border-border bg-card px-3 pb-2 pt-2.5 text-sm" aria-label="노는 돈 ETF">
        <div className="mb-1 flex items-center gap-2">
          <h3 className="min-w-0 flex-1 font-semibold">
            노는 돈 ETF <span className="text-xs font-normal text-faint">{e.conf.name}</span>
            <InfoButton label="노는 돈 ETF" />
          </h3>
          <SignalChip e={e} />
        </div>
        <div className="flex items-baseline gap-2">
          <span className="tabular min-w-0 flex-1 text-xs text-muted">
            {e.hold.qty > 0 ? `${e.hold.qty.toLocaleString("ko-KR")}주 · 평가 ${l.value != null ? wonShort(l.value).replace("+", "") : "–"}` : "들고 있지 않음"}
          </span>
          {e.hold.qty > 0 && <span className={`tabular shrink-0 font-semibold ${retClass(l.ret)}`}>{pct(l.ret, 2, true)}</span>}
        </div>
        {e.hold.qty > 0 && (
          <div className="tabular text-[11px] text-faint">
            평균 {won(e.hold.avg)} → 지금 {won(l.price)}
            {l.pnl != null && <span className={retClass(l.pnl)}> · {wonShort(l.pnl)}</span>}
          </div>
        )}
        <div className={`tabular mt-0.5 text-[11px] ${e.signal.on == null && e.conf.enabled ? "text-warning" : "text-muted"}`}>{signalText(e)}</div>
        {e.today.length > 0 && (
          <ul className="tabular mt-1 space-y-0.5 border-t border-border pt-1 text-[11px] text-muted">
            {e.today.map((o) => (
              <li key={o.id} className={o.status === "unknown" ? "text-warning" : undefined}>
                오늘 {orderText(o)} <span className="text-faint">· {o.reason}</span>
              </li>
            ))}
          </ul>
        )}
        {e.realized !== 0 && (
          <div className="tabular mt-0.5 text-[11px] text-faint">
            ETF 실현 손익 누적 <span className={retClass(e.realized)}>{wonShort(e.realized)}</span> (v2b 손익과 따로)
          </div>
        )}
        <Explain label="노는 돈 ETF">
          <p className="mt-1 text-[11px] text-faint">
            v2b 가 안 쓰는 현금을 코스피200 ETF 로 들고 있다가, v2b 매수에 돈이 필요하면 필요한 만큼 팝니다. 코스피가 {ruleText(e.conf)} (어제 종가 기준 · 두 선 사이는
            그대로). ON 이면 15:10 에 남는 현금으로 사고, OFF 로 바뀐 날은 아침에 전부 팝니다. 목표·손절·기간 규칙은 없고, 하루 손실 한도 계산에서도 ETF 손익은 뺍니다.
          </p>
        </Explain>
      </section>
    </InfoGroup>
  );
}

// 홈 보유 목록 한 줄 (모의 종목들과 같은 3줄 모양)
export function EtfHomeRow({ e, price, onClick }: { e: EtfView; price?: number | null; onClick: () => void }) {
  const l = etfLive(e, price);
  return (
    <button type="button" onClick={onClick} className="block w-full py-1.5 text-left">
      <span className="flex items-center gap-2">
        <span className="whitespace-nowrap rounded-md bg-lav-soft px-1.5 py-0.5 text-[11px] font-bold text-on-lav">모의</span>
        <span className="whitespace-nowrap rounded-md border border-border px-1 py-0.5 text-[10px] font-bold text-muted">ETF</span>
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{e.conf.name}</span>
        <span className={`tabular whitespace-nowrap text-base font-extrabold leading-tight ${retClass(l.ret)}`}>{e.hold.qty > 0 ? pct(l.ret, 2, true) : "–"}</span>
      </span>
      <span className="tabular flex items-center gap-1.5 text-[11px] leading-snug text-muted">
        <span className="min-w-0 truncate">
          {e.hold.qty > 0 ? `${e.hold.qty.toLocaleString("ko-KR")}주 · 평가 ${l.value != null ? wonShort(l.value).replace("+", "") : "–"}` : "들고 있지 않음"} · 노는 돈
        </span>
        <SignalChip e={e} />
      </span>
      <span className={`tabular block truncate text-[11px] leading-snug ${e.signal.on == null && e.conf.enabled ? "text-warning" : "text-faint"}`}>{signalText(e)}</span>
    </button>
  );
}

// 설정: 켜기·끄기 · 이동평균 · 종목 · 남길 현금 · 최소 주문 · 아침 매도 방식
export function EtfSettings({ e, busy, onSave }: { e: EtfView; busy: boolean; onSave: (b: object) => void }) {
  const c = e.conf;
  const [ma, setMa] = useState(String(c.entry_ma));
  const [xma, setXma] = useState(String(c.exit_ma));
  const [code, setCode] = useState(c.code);
  const [name, setName] = useState(c.name);
  const [keep, setKeep] = useState(String(c.keep_cash_pct));
  const [minOrder, setMinOrder] = useState(String(c.min_order));
  const [mode, setMode] = useState(c.sell_mode);
  const dirty =
    ma !== String(c.entry_ma) || xma !== String(c.exit_ma) || code !== c.code || name !== c.name || keep !== String(c.keep_cash_pct) || minOrder !== String(c.min_order) || mode !== c.sell_mode;
  const save = (extra: object = {}) =>
    onSave({ etf: { entry_ma: Number(ma), exit_ma: Number(xma), code: code.trim(), name: name.trim(), keep_cash_pct: Number(keep), min_order: Number(minOrder), sell_mode: mode, ...extra } });
  return (
    <InfoGroup>
      <section className="space-y-2.5 rounded-xl border border-border bg-card p-3 text-sm" aria-label="노는 돈 ETF 설정">
        <div className="flex items-center gap-2">
          <h3 className="min-w-0 flex-1 font-semibold">
            노는 돈 → 코스피200 ETF
            <InfoButton label="노는 돈 ETF 원리" />
          </h3>
          <SignalChip e={e} />
        </div>
        <Swap
          label="노는 돈 ETF 원리"
          className="text-xs text-muted"
          short={<p>v2b 가 안 쓰는 현금으로 코스피 {ruleText(c)} · 필요하면 팔아서 v2b 먼저</p>}
        >
          <div className="space-y-1">
            <p>
              v2b 계좌는 평균 86% 가 현금이에요. 남는 현금을 코스피200 ETF 로 들되, 어제 코스피 종가가 {c.entry_ma}일선과 {c.exit_ma}일선 둘 다 위로 오면
              사고, {c.exit_ma}일선 아래로 내려오면 팔아요. 두 선 사이에서는 하던 대로 둡니다 (자주 사고팔지 않게). v2b 신호에
              돈이 필요하면 ETF 를 필요한 만큼 팔아서 먼저 삽니다.
            </p>
            <p className="text-faint">
              백테스트(research32 idle-exit, 규칙 A2): v2b 혼자 연 17.2% · 낙폭 −18.6% → ETF 더하면 연 24.2% · 낙폭 −19.5% · 한 번 들고 판 것 중 최악 −4%.
            </p>
            <p className="text-faint">
              하루 흐름: 08:30 장전 시간외 종가로 모자란 만큼 팜 → 안 되면 08:50 시초가로 팔고 체결 확인 뒤 v2b 매수 · 15:10 남는 현금으로 삼 · OFF 로 바뀐 날은 아침에 전부
              팜 · 지수 데이터가 늦으면 새로 사지 않음.
            </p>
          </div>
        </Swap>
        <button
          type="button"
          disabled={busy}
          onClick={() => save({ enabled: !c.enabled })}
          aria-pressed={c.enabled}
          className={`w-full rounded-xl py-2.5 font-semibold disabled:opacity-50 ${c.enabled ? "border border-critical text-critical" : "bg-accent-fill text-on-accent"}`}
        >
          {c.enabled ? "ETF 끄기 (새 주문 멈춤 · 들고 있는 건 그대로)" : "ETF 켜기 (모의투자)"}
        </button>
        <p className={`tabular text-[11px] ${e.signal.on == null ? "text-warning" : "text-muted"}`}>{signalText(e)}</p>
        {(e.base ?? 0) > 0 && (
          <p className="rounded-lg bg-background px-2 py-1.5 text-xs text-muted">
            이미 들고 있는 {c.name} <b className="tabular text-foreground">{e.base!.toLocaleString("ko-KR")}주</b>는 건드리지 않아요 (앱이 산 것만 사고팜)
          </p>
        )}
        <div className="grid grid-cols-2 gap-2 text-xs">
          <label className="block">
            <span className="text-muted">사는 선 (일, 위로 오면)</span>
            <NumInput value={ma} onChange={setMa} className="mt-1" ariaLabel="사는 이동평균 일수" />
          </label>
          <label className="block">
            <span className="text-muted">파는 선 (일, 아래로 가면)</span>
            <NumInput value={xma} onChange={setXma} className="mt-1" ariaLabel="파는 이동평균 일수" />
          </label>
          <label className="block">
            <span className="text-muted">종목코드</span>
            <input value={code} onChange={(x) => setCode(x.target.value.replace(/\s/g, "").slice(0, 6))} inputMode="numeric" className="tabular mt-1" />
          </label>
          <label className="block">
            <span className="text-muted">이름</span>
            <input value={name} onChange={(x) => setName(x.target.value)} className="mt-1" />
          </label>
          <label className="block">
            <span className="text-muted">남길 현금 (계좌 %)</span>
            <NumInput value={keep} onChange={setKeep} decimal className="mt-1" ariaLabel="남길 현금 퍼센트" />
          </label>
          <label className="block">
            <span className="text-muted">최소 주문 (원)</span>
            <NumInput value={minOrder} onChange={setMinOrder} className="mt-1" ariaLabel="최소 주문 금액" />
          </label>
          <p className="col-span-2 -mt-1 text-[11px] text-faint">남는 현금이 최소 주문보다 작으면 그날은 안 사요 · 파는 선은 사는 선 이하</p>
          <label className="col-span-2 block">
            <span className="text-muted">아침 매도 방식</span>
            <select value={mode} onChange={(x) => setMode(x.target.value as typeof mode)} className="mt-1">
              <option value="pre_close">08:30 장전 종가 → 안 되면 시초가</option>
              <option value="open_then_buy">08:50 시초가 매도 → 체결 뒤 v2b 매수</option>
            </select>
          </label>
        </div>
        <button
          type="button"
          disabled={busy || !dirty}
          onClick={() => save()}
          className="w-full rounded-xl border border-accent py-2 font-semibold text-accent disabled:opacity-50"
        >
          저장
        </button>
        <Explain label="노는 돈 ETF 원리">
          <p className="text-[11px] text-faint">
            ETF 는 v2b 보유와 따로 기록해요 (목표·손절·기간만료 없음 · &apos;앱 규칙 밖 보유&apos; 경고에서 빠짐). 영웅문에서 직접 판 것은 다음 잔고 확인 때 앱 몫부터
            줄이고, 직접 산 것은 개인 보유로 보고 건드리지 않아요. 주문 결과를 모르면 다시 내지 않고, 그날 ETF 주문은 더 내지 않아요. 실전 계좌는 주문이 막혀 있어 모의투자에서만 움직입니다.
          </p>
        </Explain>
      </section>
    </InfoGroup>
  );
}

// 진단 복사용 줄
export function etfDiag(e: EtfView | undefined): string[] {
  if (!e) return [];
  const c = e.conf;
  return [
    `ETF: ${c.enabled ? "켜짐" : "꺼짐"} · ${c.name}(${c.code}) · ${c.entry_ma}일선 위 삼 / ${c.exit_ma}일선 아래 팜 · 남길 현금 ${c.keep_cash_pct}% · 최소 주문 ${c.min_order} · 아침 ${c.sell_mode}`,
    `  신호 ${e.signal.on == null ? "모름" : e.signal.on ? "ON" : "OFF"} · 기준 ${e.signal.basis ?? "-"} · 지수 마지막 ${e.signal.last ?? "-"} · ${signalText(e)}`,
    `  보유(앱 몫) ${e.hold.qty}주 @${e.hold.avg} · 개인 보유(기준값) ${e.base ?? "-"}주 · 지금 ${e.hold.price ?? "-"} · 걸린 주문 ${e.pending} · 실현 ${e.realized}`,
    ...e.today.map((o) => `  오늘 #${o.id} ${o.side} ${o.kind} ${o.filled}/${o.qty}주 ${o.status} 주문 ${o.order_no ?? "-"} · ${o.reason}${o.msg ? ` · ${o.msg}` : ""}`),
  ];
}
