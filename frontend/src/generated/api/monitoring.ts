import { generatedApiClient } from '../../shared/api/generatedClient';
export type CaptureClientEventRequestEvent = typeof CaptureClientEventRequestEvent[keyof typeof CaptureClientEventRequestEvent];


export const CaptureClientEventRequestEvent = {
  GUEST_LOOKUP_HUB_VIEWED: 'GUEST_LOOKUP_HUB_VIEWED',
  GUEST_ORDER_DIRECT_ENTRY_CONTINUED: 'GUEST_ORDER_DIRECT_ENTRY_CONTINUED',
  GUEST_MEMBER_CTA_CLICKED: 'GUEST_MEMBER_CTA_CLICKED',
  GUEST_CLAIM_MODAL_OPENED: 'GUEST_CLAIM_MODAL_OPENED',
} as const;

export interface CaptureClientEventRequest {
  event: CaptureClientEventRequestEvent;
}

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

export const getCaptureClientEventUrl = () => {




  return `/api/v1/monitoring/client-events`
}

export const captureClientEvent = async (captureClientEventRequest: CaptureClientEventRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getCaptureClientEventUrl(),
  {
    ...options,
    method: 'POST',
    headers: getHeaders({ 'Content-Type': 'application/json' }, options?.headers),
    body: JSON.stringify(captureClientEventRequest)
  }
);}
