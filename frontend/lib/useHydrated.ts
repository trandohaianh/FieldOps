import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

/**
 * true sau khi client đã hydrate (false khi render trên server và ở lượt hydrate đầu tiên).
 * Thay cho mẫu `useEffect(() => setMounted(true), [])` mà React 19 cảnh báo (set-state-in-effect).
 */
export function useHydrated(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
}
