import type { QueryClient } from "@tanstack/react-query";

// 공방 소개·약관 같은 정적 데이터는 유지하고, 사용 중인 업무 화면만 즉시 다시 읽는다.
const mutableRoots = new Set([
  "classes", "upcoming-slots", "reschedule-slots", "products", "orders", "guest", "me", "admin",
]);

export function watchPageRestore(client: QueryClient): () => void {
  const restore = (event: PageTransitionEvent) => {
    if (!event.persisted) return;
    void client.invalidateQueries({
      predicate: ({ queryKey: [root] }) => typeof root === "string" && mutableRoots.has(root),
      refetchType: "active",
    });
  };
  window.addEventListener("pageshow", restore);
  return () => window.removeEventListener("pageshow", restore);
}
