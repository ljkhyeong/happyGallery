const GUEST_CART_LOCK_NAME = "hg_guest_cart";

type GuestCartOperation<T> = () => T | PromiseLike<T>;

export class GuestCartLockUnavailableError extends Error {
  constructor() {
    super("이 브라우저에서는 로그인 전에 담은 작품을 안전하게 불러올 수 없습니다.");
    this.name = "GuestCartLockUnavailableError";
  }
}

export async function editGuestCartExclusive<T>(
  operation: GuestCartOperation<T>,
): Promise<T> {
  if (!navigator.locks) {
    return Promise.resolve().then(operation);
  }
  return await navigator.locks.request(GUEST_CART_LOCK_NAME, operation);
}

export async function mergeGuestCartExclusive<T>(
  operation: GuestCartOperation<T>,
): Promise<T> {
  if (!navigator.locks) {
    return Promise.reject(new GuestCartLockUnavailableError());
  }
  return await navigator.locks.request(GUEST_CART_LOCK_NAME, operation);
}
