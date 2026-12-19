import { generatedApiClient } from '../../shared/api/generatedClient';
export interface ClaimedItemResponse {
  orderItemId: number;
  productId: number;
  productName: string;
  quantity: number;
  unitPrice: number;
}

/**
 * @nullable
 */
export type OrderClaimResponseRefundStatus = typeof OrderClaimResponseRefundStatus[keyof typeof OrderClaimResponseRefundStatus] | null;


export const OrderClaimResponseRefundStatus = {
  REQUESTED: 'REQUESTED',
  PROCESSING: 'PROCESSING',
  RETRYABLE: 'RETRYABLE',
  RECONCILIATION_REQUIRED: 'RECONCILIATION_REQUIRED',
  SUCCEEDED: 'SUCCEEDED',
  FAILED: 'FAILED',
} as const;

export type OrderClaimResponseRequestedResolution = typeof OrderClaimResponseRequestedResolution[keyof typeof OrderClaimResponseRequestedResolution];


export const OrderClaimResponseRequestedResolution = {
  REFUND: 'REFUND',
  EXCHANGE: 'EXCHANGE',
} as const;

export type OrderClaimResponseStatus = typeof OrderClaimResponseStatus[keyof typeof OrderClaimResponseStatus];


export const OrderClaimResponseStatus = {
  REQUESTED: 'REQUESTED',
  REFUND_REQUESTED: 'REFUND_REQUESTED',
  EXCHANGE_APPROVED: 'EXCHANGE_APPROVED',
  REJECTED: 'REJECTED',
  COMPLETED: 'COMPLETED',
} as const;

export type OrderClaimResponseType = typeof OrderClaimResponseType[keyof typeof OrderClaimResponseType];


export const OrderClaimResponseType = {
  DAMAGED: 'DAMAGED',
  WRONG_ITEM: 'WRONG_ITEM',
  CHANGE_OF_MIND: 'CHANGE_OF_MIND',
  OTHER: 'OTHER',
} as const;

export interface OrderClaimResponse {
  /** @nullable */
  adminNote: string | null;
  /** @nullable */
  completedAt: string | null;
  customerReason: string;
  id: number;
  items: ClaimedItemResponse[];
  maximumRefundAmount: number;
  orderId: number;
  /** @nullable */
  refundAmount: number | null;
  /** @nullable */
  refundStatus: OrderClaimResponseRefundStatus;
  /** @nullable */
  replacementCarrier: string | null;
  /** @nullable */
  replacementTrackingNumber: string | null;
  requestedAt: string;
  requestedResolution: OrderClaimResponseRequestedResolution;
  /** @nullable */
  resolvedAt: string | null;
  status: OrderClaimResponseStatus;
  type: OrderClaimResponseType;
}

export interface AdminOrderClaimPageResponse {
  content: OrderClaimResponse[];
  hasMore: boolean;
  /** @nullable */
  nextCursor: string | null;
}

export interface CompleteOrderExchangeRequest {
  /**
     * @minLength 1
     * @maxLength 100
     */
  carrier: string;
  /**
     * @minLength 0
     * @maxLength 1000
     */
  note?: string;
  /**
     * @minLength 1
     * @maxLength 100
     */
  trackingNumber: string;
}

export interface ResolveOrderClaimRequest {
  approved: boolean;
  /**
     * @minLength 0
     * @maxLength 1000
     */
  note?: string;
  refundAmount?: number;
  restoreInventory: boolean;
}

export type OrderClaimRequestRequestedResolution = typeof OrderClaimRequestRequestedResolution[keyof typeof OrderClaimRequestRequestedResolution];


export const OrderClaimRequestRequestedResolution = {
  REFUND: 'REFUND',
  EXCHANGE: 'EXCHANGE',
} as const;

export type OrderClaimRequestType = typeof OrderClaimRequestType[keyof typeof OrderClaimRequestType];


export const OrderClaimRequestType = {
  DAMAGED: 'DAMAGED',
  WRONG_ITEM: 'WRONG_ITEM',
  CHANGE_OF_MIND: 'CHANGE_OF_MIND',
  OTHER: 'OTHER',
} as const;

export interface ClaimItemRequest {
  orderItemId: number;
  quantity: number;
}

export interface OrderClaimRequest {
  /**
     * @minItems 1
     * @maxItems 100
     */
  items: ClaimItemRequest[];
  /**
     * @minLength 0
     * @maxLength 1000
     */
  reason: string;
  requestedResolution: OrderClaimRequestRequestedResolution;
  type: OrderClaimRequestType;
}

export type ListAdminOrderClaimsParams = {
  status?: ListAdminOrderClaimsStatus;
  cursor?: string;
  size?: number;
};

export type ListAdminOrderClaimsStatus = typeof ListAdminOrderClaimsStatus[keyof typeof ListAdminOrderClaimsStatus];


export const ListAdminOrderClaimsStatus = {
  REQUESTED: 'REQUESTED',
  REFUND_REQUESTED: 'REFUND_REQUESTED',
  EXCHANGE_APPROVED: 'EXCHANGE_APPROVED',
  REJECTED: 'REJECTED',
  COMPLETED: 'COMPLETED',
} as const;

const getHeaders = (...sources: (RequestInit['headers'] | Record<string, string | number | boolean | bigint | readonly string[] | undefined>)[]) => {
  const seen = new Set<string>();
  const layers: [string, string | readonly string[]][][] = [];
  for (const source of sources.reverse()) {
    if (!source) continue;
    const entries = source instanceof Headers
      ? source.entries()
      : Symbol.iterator in source
        ? Array.from(source as Iterable<Iterable<string>>, (entry) => Array.from(entry) as [string, string])
        : Object.entries<string | number | boolean | bigint | readonly string[] | undefined>(source);
    const layer: [string, string | readonly string[]][] = [];
    for (const [name, value] of entries) {
      if (value !== undefined && !seen.has(name.toLowerCase())) layer.push([name, typeof value === 'object' ? value : String(value)]);
    }
    for (const [name] of layer) seen.add(name.toLowerCase());
    layers.push(layer);
  }
  return Object.fromEntries(layers.reverse().flat()) as Extract<RequestInit['headers'], Record<string, unknown>>;
};

const jsonRequestOptions = <Method extends string>(method: Method, body: unknown, headers: globalThis.Parameters<typeof getHeaders>[number]) => ({
  method,
  headers: getHeaders({ 'Content-Type': 'application/json' }, headers),
  body: JSON.stringify(body),
});

export const getListAdminOrderClaimsUrl = (params?: ListAdminOrderClaimsParams,) => {
  const normalizedParams = new URLSearchParams();

  Object.entries(params || {}).forEach(([key, value]) => {

    if (value !== undefined) {
      normalizedParams.append(key, value === null ? 'null' : String(value))
    }
  });

  const stringifiedParams = normalizedParams.toString();

  return stringifiedParams.length > 0 ? `/api/v1/admin/order-claims?${stringifiedParams}` : `/api/v1/admin/order-claims`
}

export const listAdminOrderClaims = async (params?: ListAdminOrderClaimsParams, options?: Parameters<typeof generatedApiClient>[1]): Promise<AdminOrderClaimPageResponse> => {

  return generatedApiClient<AdminOrderClaimPageResponse>(getListAdminOrderClaimsUrl(params),
  {
    ...options,
    method: 'GET'


  }
);}



export const getCompleteOrderClaimExchangeUrl = (claimId: number,) => {




  return `/api/v1/admin/order-claims/${claimId}/complete-exchange`
}

export const completeOrderClaimExchange = async (claimId: number,
    completeOrderExchangeRequest: CompleteOrderExchangeRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<OrderClaimResponse> => {

  return generatedApiClient<OrderClaimResponse>(getCompleteOrderClaimExchangeUrl(claimId),
  {
    ...options,
    ...jsonRequestOptions('POST', completeOrderExchangeRequest, options?.headers)
  }
);}



export const getResolveOrderClaimUrl = (claimId: number,) => {




  return `/api/v1/admin/order-claims/${claimId}/resolve`
}

export const resolveOrderClaim = async (claimId: number,
    resolveOrderClaimRequest: ResolveOrderClaimRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<OrderClaimResponse> => {

  return generatedApiClient<OrderClaimResponse>(getResolveOrderClaimUrl(claimId),
  {
    ...options,
    ...jsonRequestOptions('POST', resolveOrderClaimRequest, options?.headers)
  }
);}



export const getListMyOrderClaimsUrl = (orderId: number,) => {




  return `/api/v1/me/orders/${orderId}/claims`
}

export const listMyOrderClaims = async (orderId: number, options?: Parameters<typeof generatedApiClient>[1]): Promise<OrderClaimResponse[]> => {

  return generatedApiClient<OrderClaimResponse[]>(getListMyOrderClaimsUrl(orderId),
  {
    ...options,
    method: 'GET'


  }
);}



export const getRequestMyOrderClaimUrl = (orderId: number,) => {




  return `/api/v1/me/orders/${orderId}/claims`
}

export const requestMyOrderClaim = async (orderId: number,
    orderClaimRequest: OrderClaimRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<OrderClaimResponse> => {

  return generatedApiClient<OrderClaimResponse>(getRequestMyOrderClaimUrl(orderId),
  {
    ...options,
    ...jsonRequestOptions('POST', orderClaimRequest, options?.headers)
  }
);}



export const getListGuestOrderClaimsUrl = (orderId: number,) => {




  return `/api/v1/orders/${orderId}/claims`
}

export const listGuestOrderClaims = async (orderId: number, options?: Parameters<typeof generatedApiClient>[1]): Promise<OrderClaimResponse[]> => {

  return generatedApiClient<OrderClaimResponse[]>(getListGuestOrderClaimsUrl(orderId),
  {
    ...options,
    method: 'GET'


  }
);}



export const getRequestGuestOrderClaimUrl = (orderId: number,) => {




  return `/api/v1/orders/${orderId}/claims`
}

export const requestGuestOrderClaim = async (orderId: number,
    orderClaimRequest: OrderClaimRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<OrderClaimResponse> => {

  return generatedApiClient<OrderClaimResponse>(getRequestGuestOrderClaimUrl(orderId),
  {
    ...options,
    ...jsonRequestOptions('POST', orderClaimRequest, options?.headers)
  }
);}
