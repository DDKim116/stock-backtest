"use client";

import { type Dispatch, type SetStateAction, useCallback, useState } from "react";

// 탭을 옮겼다 돌아와도 마지막에 받은 값을 바로 보여 주기 위한 메모리 캐시 (새로고침하면 비워짐).
// 화면은 먼저 지난 값으로 그리고, 새 값이 오면 바꾼다 → 탭이 '늦게 뜨는' 느낌을 줄인다.
const memo = new Map<string, unknown>();

export function useCachedState<T>(key: string, init: T): [T, Dispatch<SetStateAction<T>>] {
  const [v, setV] = useState<T>(() => (memo.has(key) ? (memo.get(key) as T) : init));
  const set = useCallback<Dispatch<SetStateAction<T>>>(
    (next) =>
      setV((prev) => {
        const val = typeof next === "function" ? (next as (p: T) => T)(prev) : next;
        memo.set(key, val);
        return val;
      }),
    [key],
  );
  return [v, set];
}
