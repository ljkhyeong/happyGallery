import { generatedApiClient } from '../../shared/api/generatedClient';
export interface CsrfToken {
  headerName?: string;
  parameterName?: string;
  token?: string;
}

export interface CsrfTokenResponse {
  cookieName?: string;
  headerName?: string;
}

export interface CustomerLoginRequest {
  /** @minLength 1 */
  email: string;
  /** @minLength 1 */
  password: string;
}

export interface CustomerUserResponse {
  /** @nullable */
  email: string | null;
  id: number;
  localPasswordEnabled: boolean;
  name: string;
  /** @nullable */
  phone: string | null;
  phoneVerified: boolean;
}

export interface ResetPasswordRequest {
  /** @minLength 1 */
  email: string;
  /**
     * @minLength 8
     * @maxLength 72
     */
  newPassword: string;
  /** @minLength 1 */
  phone: string;
  /**
     * @minLength 1
     * @pattern ^[0-9]{6}$
     */
  verificationCode: string;
}

export interface PolicyAcceptanceRequest {
  privacyAccepted: boolean;
  /** @minLength 1 */
  privacyVersion: string;
  termsAccepted: boolean;
  /** @minLength 1 */
  termsVersion: string;
}

export interface SignupRequest {
  /** @minLength 1 */
  email: string;
  /** @minLength 1 */
  name: string;
  /**
     * @minLength 8
     * @maxLength 72
     */
  password: string;
  /** @minLength 1 */
  phone: string;
  policyAcceptance: PolicyAcceptanceRequest;
  /**
     * @minLength 1
     * @pattern ^[0-9]{6}$
     */
  verificationCode: string;
}

export interface BotProtectionResponse {
  /**
     * Turnstile 공개 키. 자동 입력 방지가 꺼져 있으면 null
     * @nullable
     */
  siteKey: string | null;
}

export interface RegisterEmailRequest {
  /**
     * @minLength 0
     * @maxLength 254
     */
  email: string;
  /**
     * @minLength 1
     * @pattern ^[0-9]{6}$
     */
  verificationCode: string;
}

export interface SendEmailVerificationRequest {
  /**
     * @minLength 0
     * @maxLength 254
     */
  email: string;
}

export interface ChangePasswordRequest {
  /**
     * @minLength 8
     * @maxLength 72
     */
  currentPassword: string;
  /**
     * @minLength 8
     * @maxLength 72
     */
  newPassword: string;
}

export interface UpdateMemberPhoneRequest {
  /** @minLength 1 */
  phone: string;
  /**
     * @minLength 1
     * @pattern ^[0-9]{6}$
     */
  verificationCode: string;
}

export interface PasswordReauthenticationRequest {
  /**
     * @minLength 1
     * @maxLength 72
     */
  currentPassword: string;
}

export type CsrfParams = {
  csrfToken: CsrfToken;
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

export const getCsrfUrl = (params: CsrfParams,) => {
  const normalizedParams = new URLSearchParams();
  const formObjectParameters = new Map<string, string>([["csrfToken","flatten"]]);

  Object.entries(params || {}).forEach(([key, value]) => {
    if (typeof value === 'object' && value !== null && !Array.isArray(value) && !(value instanceof Date) && formObjectParameters.has(key)) {
      const commaParts: string[] = [];
      Object.entries(value).forEach(([subKey, subValue]) => {
        const items = (Array.isArray(subValue) ? subValue : [subValue])
          .filter((v) => v !== undefined)
          .map((v: unknown) => v === null ? 'null' : v instanceof Date ? v.toISOString() : typeof v === 'object' ? JSON.stringify(v) : String(v));
        if (formObjectParameters.get(key) === 'flatten') {
          items.forEach((item) => normalizedParams.append(subKey, item));
        } else if (items.length > 0) {
          commaParts.push(subKey, ...items);
        }
      });
      if (commaParts.length > 0) {
        normalizedParams.append(key, commaParts.join(','));
      }
      return;
    }

    if (value !== undefined) {
      normalizedParams.append(key, value === null ? 'null' : String(value))
    }
  });

  const stringifiedParams = normalizedParams.toString();

  return stringifiedParams.length > 0 ? `/api/v1/auth/csrf?${stringifiedParams}` : `/api/v1/auth/csrf`
}

export const csrf = async (params: CsrfParams, options?: Parameters<typeof generatedApiClient>[1]): Promise<CsrfTokenResponse> => {

  return generatedApiClient<CsrfTokenResponse>(getCsrfUrl(params),
  {
    ...options,
    method: 'GET'


  }
);}



export const getLoginCustomerUrl = () => {




  return `/api/v1/auth/login`
}

export const loginCustomer = async (customerLoginRequest: CustomerLoginRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<CustomerUserResponse> => {

  return generatedApiClient<CustomerUserResponse>(getLoginCustomerUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', customerLoginRequest, options?.headers)
  }
);}



export const getLogoutCustomerUrl = () => {




  return `/api/v1/auth/logout`
}

export const logoutCustomer = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getLogoutCustomerUrl(),
  {
    ...options,
    method: 'POST'


  }
);}



export const getResetCustomerPasswordUrl = () => {




  return `/api/v1/auth/password/reset`
}

export const resetCustomerPassword = async (resetPasswordRequest: ResetPasswordRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getResetCustomerPasswordUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', resetPasswordRequest, options?.headers)
  }
);}



export const getSignupCustomerUrl = () => {




  return `/api/v1/auth/signup`
}

export const signupCustomer = async (signupRequest: SignupRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<CustomerUserResponse> => {

  return generatedApiClient<CustomerUserResponse>(getSignupCustomerUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', signupRequest, options?.headers)
  }
);}



export const getGetBotProtectionUrl = () => {




  return `/api/v1/bot-protection`
}

export const getBotProtection = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<BotProtectionResponse> => {

  return generatedApiClient<BotProtectionResponse>(getGetBotProtectionUrl(),
  {
    ...options,
    method: 'GET'


  }
);}



export const getWithdrawMyAccountUrl = () => {




  return `/api/v1/me`
}

export const withdrawMyAccount = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getWithdrawMyAccountUrl(),
  {
    ...options,
    method: 'DELETE'


  }
);}



export const getGetCurrentCustomerUrl = () => {




  return `/api/v1/me`
}

export const getCurrentCustomer = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<CustomerUserResponse> => {

  return generatedApiClient<CustomerUserResponse>(getGetCurrentCustomerUrl(),
  {
    ...options,
    method: 'GET'


  }
);}



export const getRegisterMyVerifiedEmailUrl = () => {




  return `/api/v1/me/email`
}

export const registerMyVerifiedEmail = async (registerEmailRequest: RegisterEmailRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getRegisterMyVerifiedEmailUrl(),
  {
    ...options,
    ...jsonRequestOptions('PATCH', registerEmailRequest, options?.headers)
  }
);}



export const getSendMyEmailVerificationUrl = () => {




  return `/api/v1/me/email-verifications`
}

export const sendMyEmailVerification = async (sendEmailVerificationRequest: SendEmailVerificationRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getSendMyEmailVerificationUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', sendEmailVerificationRequest, options?.headers)
  }
);}



export const getChangeMyPasswordUrl = () => {




  return `/api/v1/me/password`
}

export const changeMyPassword = async (changePasswordRequest: ChangePasswordRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getChangeMyPasswordUrl(),
  {
    ...options,
    ...jsonRequestOptions('PATCH', changePasswordRequest, options?.headers)
  }
);}



export const getUpdateMyPhoneUrl = () => {




  return `/api/v1/me/phone`
}

export const updateMyPhone = async (updateMemberPhoneRequest: UpdateMemberPhoneRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<CustomerUserResponse> => {

  return generatedApiClient<CustomerUserResponse>(getUpdateMyPhoneUrl(),
  {
    ...options,
    ...jsonRequestOptions('PATCH', updateMemberPhoneRequest, options?.headers)
  }
);}



export const getReauthenticateMyPasswordUrl = () => {




  return `/api/v1/me/reauthentication/password`
}

export const reauthenticateMyPassword = async (passwordReauthenticationRequest: PasswordReauthenticationRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getReauthenticateMyPasswordUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', passwordReauthenticationRequest, options?.headers)
  }
);}
