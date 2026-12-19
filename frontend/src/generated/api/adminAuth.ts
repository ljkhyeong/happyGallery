import { generatedApiClient } from '../../shared/api/generatedClient';
export interface LoginRequest {
  /**
     * @minLength 1
     * @maxLength 72
     */
  password: string;
  /**
     * @minLength 3
     * @maxLength 50
     * @pattern ^[A-Za-z0-9._-]+$
     */
  username: string;
}

export type LoginResponseStatus = typeof LoginResponseStatus[keyof typeof LoginResponseStatus];


export const LoginResponseStatus = {
  AUTHENTICATED: 'AUTHENTICATED',
  MFA_REQUIRED: 'MFA_REQUIRED',
} as const;

export interface LoginResponse {
  /** @nullable */
  challengeToken: string | null;
  status: LoginResponseStatus;
  /** @nullable */
  token: string | null;
}

export interface AdminMfaDisableRequest {
  /**
     * @minLength 0
     * @maxLength 32
     */
  code: string;
  /**
     * @minLength 1
     * @maxLength 72
     */
  currentPassword: string;
}

export interface AdminMfaStatusResponse {
  enabled: boolean;
  enrollmentPending: boolean;
  /** @minimum 0 */
  recoveryCodesRemaining: number;
  recoveryResetAvailable: boolean;
}

export interface AdminMfaEnrollmentResponse {
  provisioningUri: string;
  secret: string;
}

export interface AdminMfaCodeRequest {
  /**
     * @minLength 0
     * @maxLength 32
     */
  code: string;
}

export interface AdminMfaRecoveryCodesResponse {
  recoveryCodes: string[];
}

export interface AdminMfaRecoveryRequest {
  /**
     * @minLength 1
     * @maxLength 72
     */
  currentPassword: string;
}

export interface AdminMfaVerificationRequest {
  /**
     * @minLength 0
     * @maxLength 100
     */
  challengeToken: string;
  /**
     * @minLength 0
     * @maxLength 32
     */
  code: string;
}

export interface AdminPasswordChangeRequest {
  /**
     * @minLength 1
     * @maxLength 72
     */
  currentPassword: string;
  /**
     * @minLength 10
     * @maxLength 72
     */
  newPassword: string;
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

const jsonRequestOptions = <Method extends string>(method: Method, body: unknown, headers: globalThis.Parameters<typeof getHeaders>[number]) => ({
  method,
  headers: getHeaders({ 'Content-Type': 'application/json' }, headers),
  body: JSON.stringify(body),
});

export const getAdminLoginUrl = () => {




  return `/api/v1/admin/auth/login`
}

export const adminLogin = async (loginRequest: LoginRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<LoginResponse> => {

  return generatedApiClient<LoginResponse>(getAdminLoginUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', loginRequest, options?.headers)
  }
);}



export const getAdminLogoutUrl = () => {




  return `/api/v1/admin/auth/logout`
}

export const adminLogout = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getAdminLogoutUrl(),
  {
    ...options,
    method: 'POST'


  }
);}



export const getDisableAdminMfaUrl = () => {




  return `/api/v1/admin/auth/mfa`
}

export const disableAdminMfa = async (adminMfaDisableRequest: AdminMfaDisableRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getDisableAdminMfaUrl(),
  {
    ...options,
    ...jsonRequestOptions('DELETE', adminMfaDisableRequest, options?.headers)
  }
);}



export const getGetAdminMfaStatusUrl = () => {




  return `/api/v1/admin/auth/mfa`
}

export const getAdminMfaStatus = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<AdminMfaStatusResponse> => {

  return generatedApiClient<AdminMfaStatusResponse>(getGetAdminMfaStatusUrl(),
  {
    ...options,
    method: 'GET'


  }
);}



export const getBeginAdminMfaEnrollmentUrl = () => {




  return `/api/v1/admin/auth/mfa/enrollment`
}

export const beginAdminMfaEnrollment = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<AdminMfaEnrollmentResponse> => {

  return generatedApiClient<AdminMfaEnrollmentResponse>(getBeginAdminMfaEnrollmentUrl(),
  {
    ...options,
    method: 'POST'


  }
);}



export const getConfirmAdminMfaEnrollmentUrl = () => {




  return `/api/v1/admin/auth/mfa/enrollment/confirm`
}

export const confirmAdminMfaEnrollment = async (adminMfaCodeRequest: AdminMfaCodeRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<AdminMfaRecoveryCodesResponse> => {

  return generatedApiClient<AdminMfaRecoveryCodesResponse>(getConfirmAdminMfaEnrollmentUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', adminMfaCodeRequest, options?.headers)
  }
);}



export const getRecoverAdminMfaUrl = () => {




  return `/api/v1/admin/auth/mfa/recovery`
}

export const recoverAdminMfa = async (adminMfaRecoveryRequest: AdminMfaRecoveryRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getRecoverAdminMfaUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', adminMfaRecoveryRequest, options?.headers)
  }
);}



export const getVerifyAdminMfaUrl = () => {




  return `/api/v1/admin/auth/mfa/verify`
}

export const verifyAdminMfa = async (adminMfaVerificationRequest: AdminMfaVerificationRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<LoginResponse> => {

  return generatedApiClient<LoginResponse>(getVerifyAdminMfaUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', adminMfaVerificationRequest, options?.headers)
  }
);}



export const getChangeAdminPasswordUrl = () => {




  return `/api/v1/admin/auth/password`
}

export const changeAdminPassword = async (adminPasswordChangeRequest: AdminPasswordChangeRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getChangeAdminPasswordUrl(),
  {
    ...options,
    ...jsonRequestOptions('PATCH', adminPasswordChangeRequest, options?.headers)
  }
);}
