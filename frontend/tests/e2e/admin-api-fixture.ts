import type { Route } from "@playwright/test";
import { fulfillJson } from "./mock-support";
import type {
  getAdminBookingCalendar,
  listAdminStockLevels,
  listAll as listAdminProducts,
  listSmartStoreInspectionProducts,
  listSmartStoreProductNotices,
} from "../../src/generated/api/adminCatalog";
import type { listBookings, listPendingBookingCancellationTasks } from "../../src/generated/api/adminBooking";
import type { listAdminNotices } from "../../src/generated/api/adminNotice";
import type {
  getSmartStoreAccountingReport,
  listAdminGroupInquiries,
  listAdminGroupInquiryFollowUps,
  listAdminInquiries,
  listFailed as listFailedRefunds,
  listFailedNotifications,
  listPaymentSettlementIssues,
  listRequired as listPaymentReconciliationRequired,
  listSmartStoreSettlementIssues,
  searchAdminPasses,
} from "../../src/generated/api/adminOperations";
import type {
  listOrders,
  listSmartStoreChannelOrders,
  listUnresolvedSmartStoreOrderActions,
} from "../../src/generated/api/adminOrder";
import type { listAdminOrderClaims } from "../../src/generated/api/orderClaim";
import type {
  getSmartStoreInquiryAnswerTemplate,
  listAdminProductQnaPage,
  listSmartStoreCustomerInquiriesPage,
  listSmartStoreInquiriesPage,
  listUnansweredAdminProductQna,
} from "../../src/generated/api/productQna";

type ResponseOf<T extends (...args: never[]) => Promise<unknown>> = Awaited<ReturnType<T>>;

const EMPTY_CURSOR_PAGE = { content: [], hasMore: false, nextCursor: null };
const EMPTY_OFFSET_PAGE = { content: [], page: 0, size: 20, totalCount: 0, totalPages: 0 };

// 관리자 화면이 함께 조회하지만 시나리오와 무관한 조회 API의 빈 응답이다.
// 배열과 page 객체를 생성 클라이언트 반환 타입으로 고정해 계약이 바뀌면 타입 검사에서 먼저 드러나게 한다.
const EMPTY_ADMIN_RESPONSES = new Map<string, unknown>([
  ["/api/v1/admin/bookings", [] satisfies ResponseOf<typeof listBookings>],
  ["/api/v1/admin/bookings/cancellation-tasks",
    [] satisfies ResponseOf<typeof listPendingBookingCancellationTasks>],
  ["/api/v1/admin/group-inquiries", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listAdminGroupInquiries>],
  ["/api/v1/admin/group-inquiries/follow-ups",
    EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listAdminGroupInquiryFollowUps>],
  ["/api/v1/admin/inquiries", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listAdminInquiries>],
  ["/api/v1/admin/notices", [] satisfies ResponseOf<typeof listAdminNotices>],
  ["/api/v1/admin/notifications/failed", [] satisfies ResponseOf<typeof listFailedNotifications>],
  ["/api/v1/admin/order-claims", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listAdminOrderClaims>],
  ["/api/v1/admin/orders", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listOrders>],
  ["/api/v1/admin/passes/search", EMPTY_OFFSET_PAGE satisfies ResponseOf<typeof searchAdminPasses>],
  ["/api/v1/admin/payment-attempts/reconciliation-required",
    [] satisfies ResponseOf<typeof listPaymentReconciliationRequired>],
  ["/api/v1/admin/payment-settlements/issues", [] satisfies ResponseOf<typeof listPaymentSettlementIssues>],
  ["/api/v1/admin/products", [] satisfies ResponseOf<typeof listAdminProducts>],
  ["/api/v1/admin/products/smartstore-inspections", {
    products: [], page: 1, size: 100, totalElements: 0, totalPages: 0,
  } satisfies ResponseOf<typeof listSmartStoreInspectionProducts>],
  ["/api/v1/admin/qna/page", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listAdminProductQnaPage>],
  ["/api/v1/admin/qna/unanswered", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listUnansweredAdminProductQna>],
  ["/api/v1/admin/refunds/failed", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listFailedRefunds>],
  ["/api/v1/admin/slots/calendar", {
    settings: { openTime: "10:00", closeTime: "19:00", slotIntervalMin: 30, blockPublicHolidays: true, version: 1 },
    days: [],
  } satisfies ResponseOf<typeof getAdminBookingCalendar>],
  ["/api/v1/admin/smartstore-inquiries/customers/page",
    EMPTY_OFFSET_PAGE satisfies ResponseOf<typeof listSmartStoreCustomerInquiriesPage>],
  ["/api/v1/admin/smartstore-inquiries/page", EMPTY_OFFSET_PAGE satisfies ResponseOf<typeof listSmartStoreInquiriesPage>],
  ["/api/v1/admin/smartstore-inquiries/template", {
    content: "", questionType: "", subject: "",
  } satisfies ResponseOf<typeof getSmartStoreInquiryAnswerTemplate>],
  ["/api/v1/admin/smartstore-notices", {
    notices: [], page: 1, size: 100, totalElements: 0, totalPages: 0,
  } satisfies ResponseOf<typeof listSmartStoreProductNotices>],
  ["/api/v1/admin/smartstore-orders", EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listSmartStoreChannelOrders>],
  ["/api/v1/admin/smartstore-orders/actions/unresolved",
    EMPTY_CURSOR_PAGE satisfies ResponseOf<typeof listUnresolvedSmartStoreOrderActions>],
  ["/api/v1/admin/smartstore-settlements/issues", [] satisfies ResponseOf<typeof listSmartStoreSettlementIssues>],
  ["/api/v1/admin/stock-levels", [] satisfies ResponseOf<typeof listAdminStockLevels>],
]);

/** 등록된 관리자 조회 API는 계약 형태의 빈 응답으로, 그 밖의 요청은 경로를 담은 오류로 처리한다. */
export async function fulfillEmptyAdminResponse(route: Route) {
  const request = route.request();
  const { pathname, searchParams } = new URL(request.url());
  if (request.method() === "GET" && pathname === "/api/v1/admin/smartstore-settlements/accounting") {
    await fulfillJson(route, {
      from: searchParams.get("from")!,
      to: searchParams.get("to")!,
      vatAvailableThrough: "2026-07-31",
      dailySettlements: [], commissionDetails: [], dailyVat: [],
    } satisfies ResponseOf<typeof getSmartStoreAccountingReport>);
    return;
  }
  if (request.method() === "GET" && EMPTY_ADMIN_RESPONSES.has(pathname)) {
    await fulfillJson(route, EMPTY_ADMIN_RESPONSES.get(pathname));
    return;
  }
  throw new Error(`정의하지 않은 관리자 테스트 요청: ${request.method()} ${pathname}`);
}
