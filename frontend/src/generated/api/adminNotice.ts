import { generatedApiClient } from '../../shared/api/generatedClient';
export interface NoticeListResponse {
  createdAt: string;
  id: number;
  pinned: boolean;
  title: string;
  version: number;
  viewCount: number;
}

export interface CreateNoticeRequest {
  /**
     * @minLength 1
     * @maxLength 16000
     */
  content: string;
  pinned: boolean;
  /**
     * @minLength 1
     * @maxLength 200
     */
  title: string;
}

export interface NoticeDetailResponse {
  content: string;
  createdAt: string;
  id: number;
  pinned: boolean;
  title: string;
  version: number;
  viewCount: number;
}

export interface UpdateNoticeRequest {
  /**
     * @minLength 1
     * @maxLength 16000
     */
  content: string;
  expectedVersion: number;
  pinned: boolean;
  /**
     * @minLength 1
     * @maxLength 200
     */
  title: string;
}

export type DeleteAdminNoticeParams = {
  /** @minimum 0 */
  expectedVersion: number;
};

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

export const getListAdminNoticesUrl = () => {




  return `/api/v1/admin/notices`
}

export const listAdminNotices = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<NoticeListResponse[]> => {

  return generatedApiClient<NoticeListResponse[]>(getListAdminNoticesUrl(),
  {
    ...options,
    method: 'GET'


  }
);}



export const getCreateAdminNoticeUrl = () => {




  return `/api/v1/admin/notices`
}

export const createAdminNotice = async (createNoticeRequest: CreateNoticeRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<NoticeDetailResponse> => {

  return generatedApiClient<NoticeDetailResponse>(getCreateAdminNoticeUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', createNoticeRequest, options?.headers)
  }
);}



export const getDeleteAdminNoticeUrl = (id: number,
    params: DeleteAdminNoticeParams,) => {
  const normalizedParams = new URLSearchParams();

  Object.entries(params || {}).forEach(([key, value]) => {

    if (value !== undefined) {
      normalizedParams.append(key, value === null ? 'null' : String(value))
    }
  });

  const stringifiedParams = normalizedParams.toString();

  return stringifiedParams.length > 0 ? `/api/v1/admin/notices/${id}?${stringifiedParams}` : `/api/v1/admin/notices/${id}`
}

export const deleteAdminNotice = async (id: number,
    params: DeleteAdminNoticeParams, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getDeleteAdminNoticeUrl(id,params),
  {
    ...options,
    method: 'DELETE'


  }
);}



export const getGetAdminNoticeUrl = (id: number,) => {




  return `/api/v1/admin/notices/${id}`
}

export const getAdminNotice = async (id: number, options?: Parameters<typeof generatedApiClient>[1]): Promise<NoticeDetailResponse> => {

  return generatedApiClient<NoticeDetailResponse>(getGetAdminNoticeUrl(id),
  {
    ...options,
    method: 'GET'


  }
);}



export const getUpdateAdminNoticeUrl = (id: number,) => {




  return `/api/v1/admin/notices/${id}`
}

export const updateAdminNotice = async (id: number,
    updateNoticeRequest: UpdateNoticeRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<NoticeDetailResponse> => {

  return generatedApiClient<NoticeDetailResponse>(getUpdateAdminNoticeUrl(id),
  {
    ...options,
    ...jsonRequestOptions('PUT', updateNoticeRequest, options?.headers)
  }
);}
