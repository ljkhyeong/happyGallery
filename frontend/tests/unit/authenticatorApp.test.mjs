import assert from "node:assert/strict";
import test from "node:test";
import { openAuthenticatorApp } from "../../src/features/admin-auth/authenticatorApp.ts";

const PROVISIONING_URI = "otpauth://totp/happyGallery:test?secret=JBSWY3DPEHPK3PXP";

function browser(t, assign = () => {}) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const originalWindow = globalThis.window;
  const originalDocument = globalThis.document;
  const window = Object.assign(new EventTarget(), {
    location: { assign },
    setTimeout: globalThis.setTimeout,
    clearTimeout: globalThis.clearTimeout,
  });
  const document = Object.assign(new EventTarget(), { hidden: false });
  globalThis.window = window;
  globalThis.document = document;
  t.after(() => {
    if (originalWindow === undefined) delete globalThis.window;
    else globalThis.window = originalWindow;
    if (originalDocument === undefined) delete globalThis.document;
    else globalThis.document = originalDocument;
  });
  return { window, document };
}

test("인증 앱으로 전환되지 않으면 지연 후 연결 실패 안내를 한 번 호출한다", (t) => {
  const destinations = [];
  browser(t, (uri) => destinations.push(uri));
  let alerts = 0;
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  assert.deepEqual(destinations, [PROVISIONING_URI]);
  t.mock.timers.tick(2499);
  assert.equal(alerts, 0);
  t.mock.timers.tick(1);
  assert.equal(alerts, 1);
  t.mock.timers.tick(5000);
  assert.equal(alerts, 1);
});

test("인증 앱으로 창 포커스가 이동하면 연결 실패 안내를 취소한다", (t) => {
  const { window } = browser(t);
  let alerts = 0;
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  window.dispatchEvent(new Event("blur"));
  t.mock.timers.tick(3000);
  assert.equal(alerts, 0);
});

test("페이지가 숨겨지면 돌아온 뒤에도 잘못된 연결 실패 안내를 띄우지 않는다", (t) => {
  const { document } = browser(t);
  let alerts = 0;
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  document.hidden = true;
  document.dispatchEvent(new Event("visibilitychange"));
  document.hidden = false;
  document.dispatchEvent(new Event("visibilitychange"));
  t.mock.timers.tick(3000);
  assert.equal(alerts, 0);
});

test("다른 페이지로 이동하면 연결 실패 안내를 취소한다", (t) => {
  const { window } = browser(t);
  let alerts = 0;
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  window.dispatchEvent(new Event("pagehide"));
  t.mock.timers.tick(3000);
  assert.equal(alerts, 0);
});

test("등록 완료나 화면 해제로 대기가 정리되면 연결 실패 안내를 취소한다", (t) => {
  browser(t);
  let alerts = 0;
  const cancel = openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  cancel();
  cancel();
  t.mock.timers.tick(3000);
  assert.equal(alerts, 0);
});

test("앱 연결을 다시 시도하면 이전 대기에서 중복 안내하지 않는다", (t) => {
  browser(t);
  let alerts = 0;
  const cancel = openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  t.mock.timers.tick(1000);
  cancel();
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  t.mock.timers.tick(2500);
  assert.equal(alerts, 1);
});

test("브라우저가 앱 연결을 즉시 거절하면 지연 없이 안내한다", (t) => {
  browser(t, () => { throw new DOMException("차단됨", "SecurityError"); });
  let alerts = 0;
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  assert.equal(alerts, 1);
  t.mock.timers.tick(3000);
  assert.equal(alerts, 1);
});

test("숨김 이벤트가 누락돼도 숨겨진 페이지에서는 연결 실패 안내를 띄우지 않는다", (t) => {
  const { document } = browser(t);
  let alerts = 0;
  openAuthenticatorApp(PROVISIONING_URI, () => alerts++);
  document.hidden = true;
  t.mock.timers.tick(3000);
  assert.equal(alerts, 0);
});
