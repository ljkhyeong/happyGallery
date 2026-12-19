import { generatedApiClient } from '../../shared/api/generatedClient';
export interface PolicyAcceptanceRequest {
  privacyAccepted: boolean;
  /** @minLength 1 */
  privacyVersion: string;
  termsAccepted: boolean;
  /** @minLength 1 */
  termsVersion: string;
}

export interface SocialSignupCompletionRequest {
  /**
     * @minLength 0
     * @maxLength 36
     */
  attemptId: string;
  policyAcceptance: PolicyAcceptanceRequest;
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

export interface SocialSignupAuthorizationResponse {
  authorizationUrl: string;
}

export type SocialAccountsResponseLinkedProvidersItem = typeof SocialAccountsResponseLinkedProvidersItem[keyof typeof SocialAccountsResponseLinkedProvidersItem];


export const SocialAccountsResponseLinkedProvidersItem = {
  GOOGLE: 'GOOGLE',
  NAVER: 'NAVER',
  KAKAO: 'KAKAO',
} as const;

export interface SocialAccountsResponse {
  linkedProviders: SocialAccountsResponseLinkedProvidersItem[];
}

export interface SocialAccountAuthorizationResponse {
  authorizationUrl: string;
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

export const getCompleteSocialSignupUrl = () => {




  return `/api/v1/auth/social/signup-completion`
}

export const completeSocialSignup = async (socialSignupCompletionRequest: SocialSignupCompletionRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<CustomerUserResponse> => {

  return generatedApiClient<CustomerUserResponse>(getCompleteSocialSignupUrl(),
  {
    ...options,
    ...jsonRequestOptions('POST', socialSignupCompletionRequest, options?.headers)
  }
);}



export const getStartSocialSignupUrl = (provider: 'google' | 'naver' | 'kakao',) => {




  return `/api/v1/auth/social/signup-intents/${provider}`
}

export const startSocialSignup = async (provider: 'google' | 'naver' | 'kakao',
    policyAcceptanceRequest: PolicyAcceptanceRequest, options?: Parameters<typeof generatedApiClient>[1]): Promise<SocialSignupAuthorizationResponse> => {

  return generatedApiClient<SocialSignupAuthorizationResponse>(getStartSocialSignupUrl(provider),
  {
    ...options,
    ...jsonRequestOptions('POST', policyAcceptanceRequest, options?.headers)
  }
);}



export const getGetMySocialAccountsUrl = () => {




  return `/api/v1/me/social-accounts`
}

export const getMySocialAccounts = async ( options?: Parameters<typeof generatedApiClient>[1]): Promise<SocialAccountsResponse> => {

  return generatedApiClient<SocialAccountsResponse>(getGetMySocialAccountsUrl(),
  {
    ...options,
    method: 'GET'


  }
);}



export const getUnlinkMySocialAccountUrl = (provider: 'google' | 'naver' | 'kakao',) => {




  return `/api/v1/me/social-accounts/${provider}`
}

export const unlinkMySocialAccount = async (provider: 'google' | 'naver' | 'kakao', options?: Parameters<typeof generatedApiClient>[1]): Promise<void> => {

  return generatedApiClient<void>(getUnlinkMySocialAccountUrl(provider),
  {
    ...options,
    method: 'DELETE'


  }
);}



export const getStartMySocialAccountLinkUrl = (provider: 'google' | 'naver' | 'kakao',) => {




  return `/api/v1/me/social-accounts/${provider}/authorization`
}

export const startMySocialAccountLink = async (provider: 'google' | 'naver' | 'kakao', options?: Parameters<typeof generatedApiClient>[1]): Promise<SocialAccountAuthorizationResponse> => {

  return generatedApiClient<SocialAccountAuthorizationResponse>(getStartMySocialAccountLinkUrl(provider),
  {
    ...options,
    method: 'POST'


  }
);}



export const getStartMySocialReauthenticationUrl = (provider: 'google' | 'naver' | 'kakao',) => {




  return `/api/v1/me/social-accounts/${provider}/reauthentication`
}

export const startMySocialReauthentication = async (provider: 'google' | 'naver' | 'kakao', options?: Parameters<typeof generatedApiClient>[1]): Promise<SocialAccountAuthorizationResponse> => {

  return generatedApiClient<SocialAccountAuthorizationResponse>(getStartMySocialReauthenticationUrl(provider),
  {
    ...options,
    method: 'POST'


  }
);}
