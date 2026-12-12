import { useEffect, useState } from "react";
import { Button } from "react-bootstrap";
import { resolveSafeReturnTo } from "@/features/customer-auth/navigation";
import { writeSessionValue } from "@/shared/storage/browserSessionStorage";
import { SESSION_KEYS } from "@/shared/storage/sessionKeys";
import {
  SOCIAL_PROVIDER_DETAILS,
  SOCIAL_PROVIDERS,
  type SocialProvider,
} from "@/features/customer-auth/socialAuth";
import { ErrorAlert } from "@/shared/ui";

interface SocialLoginButtonsProps {
  action: "로그인" | "회원가입";
  returnTo: string;
}

export function SocialLoginButtons({
  action,
  returnTo,
}: SocialLoginButtonsProps) {
  const [startingProvider, setStartingProvider] = useState<SocialProvider | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    // 뒤로가기 캐시에서 복원되면 이동 직전의 연결 중 상태도 함께 복원된다.
    const handlePageShow = () => setStartingProvider(null);
    window.addEventListener("pageshow", handlePageShow);
    return () => window.removeEventListener("pageshow", handlePageShow);
  }, []);

  async function startSocialLogin(provider: SocialProvider) {
    setError(null);
    setStartingProvider(provider);
    try {
      const authorizationUrl = `/api/v1/auth/social/authorization/${provider}`;
      writeSessionValue(
        SESSION_KEYS.socialLoginReturnTo,
        resolveSafeReturnTo(returnTo),
      );
      window.location.assign(authorizationUrl);
    } catch (requestError) {
      setError(requestError);
      setStartingProvider(null);
    }
  }

  return (
    <div className="d-grid gap-2">
      <ErrorAlert error={error} />
      {SOCIAL_PROVIDERS.map((provider) => {
        const details = SOCIAL_PROVIDER_DETAILS[provider];
        const isStarting = startingProvider === provider;

        return (
          <Button
            key={provider}
            type="button"
            variant="outline-dark"
            className={`social-login-button ${details.buttonClassName ?? ""}`}
            disabled={startingProvider !== null}
            onClick={() => void startSocialLogin(provider)}
          >
            <span className="social-login-button-content">
              {details.iconSrc && (
                <img className="social-login-button-icon" src={details.iconSrc} alt="" aria-hidden="true" />
              )}
              <span>{isStarting ? `${details.label} 연결 중...` : `${details.label}로 ${action}`}</span>
            </span>
          </Button>
        );
      })}
    </div>
  );
}
