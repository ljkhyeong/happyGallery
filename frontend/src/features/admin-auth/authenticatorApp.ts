const APP_OPEN_TIMEOUT_MS = 2500;

// 브라우저는 앱 설치 여부를 제공하지 않아 창 전환 여부로 연결 실패를 추정한다.
export function openAuthenticatorApp(
  provisioningUri: string,
  onUnavailable: () => void,
): () => void {
  function cleanup() {
    window.clearTimeout(timeoutId);
    window.removeEventListener("blur", cleanup);
    window.removeEventListener("pagehide", cleanup);
    document.removeEventListener("visibilitychange", onVisibilityChange);
  }

  function onVisibilityChange() {
    if (document.hidden) cleanup();
  }

  window.addEventListener("blur", cleanup, { once: true });
  window.addEventListener("pagehide", cleanup, { once: true });
  document.addEventListener("visibilitychange", onVisibilityChange);
  const timeoutId = window.setTimeout(() => {
    cleanup();
    if (!document.hidden) onUnavailable();
  }, APP_OPEN_TIMEOUT_MS);

  try {
    window.location.assign(provisioningUri);
  } catch {
    cleanup();
    onUnavailable();
  }

  return cleanup;
}
