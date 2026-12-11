package com.personal.happygallery.adapter.in.web.security.customer;

import com.personal.happygallery.adapter.in.web.customer.CustomerSessionBinder;
import com.personal.happygallery.application.customer.port.in.SocialAuthUseCase;
import com.personal.happygallery.application.customer.port.in.SocialAuthUseCase.SocialLoginResult;
import com.personal.happygallery.application.policy.PolicyAcceptance;
import com.personal.happygallery.domain.error.ErrorCode;
import com.personal.happygallery.domain.error.HappyGalleryException;
import com.personal.happygallery.domain.user.User;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.client.authentication.OAuth2AuthenticationToken;
import org.springframework.security.oauth2.core.user.DefaultOAuth2User;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class SocialLoginAuthenticationHandlerTest {
    private final SocialAuthUseCase socialAuth = mock();
    private final CustomerSessionBinder binder = mock();
    private final PendingSocialSignupStore pending = mock();
    private final SocialLoginAuthenticationHandler handler = new SocialLoginAuthenticationHandler(
            socialAuth, new SocialOAuth2ProfileResolver(), mock(), mock(), binder, pending, mock());
    private final MockHttpServletRequest request = new MockHttpServletRequest();
    private final MockHttpServletResponse response = new MockHttpServletResponse();
    private final User user = User.fromSocialProfile(null, "회원");
    private final PolicyAcceptance acceptance = new PolicyAcceptance("terms-v1", true, "privacy-v1", true);

    @ParameterizedTest
    @ValueSource(strings = {"naver", "kakao"})
    @DisplayName("사전 가입 의도가 없어도 제공자가 확인한 동의로 가입하고 회원 세션을 연결한다")
    void signsUpWithProviderAcceptance(String provider) throws Exception {
        when(socialAuth.socialLogin(any())).thenReturn(new SocialLoginResult(user, true));

        handler.onAuthenticationSuccess(request, response, authentication(provider, true));

        verify(socialAuth).socialLogin(argThat(command -> acceptance.equals(command.policyAcceptance())));
        verify(binder).bind(request, response, user);
        verify(pending, never()).save(any(), any());
        assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=true");
    }

    @Test
    @DisplayName("제공자 동의가 없는 신규 계정은 세션을 연결하지 않고 자체 동의로 보낸다")
    void requestsLocalConsentWhenMissing() throws Exception {
        when(socialAuth.socialLogin(any())).thenThrow(new HappyGalleryException(ErrorCode.POLICY_CONSENT_REQUIRED));
        when(pending.save(eq(request), any())).thenReturn("pending-attempt");

        handler.onAuthenticationSuccess(request, response, authentication("naver", false));

        verify(socialAuth).socialLogin(argThat(command -> command.policyAcceptance() == null));
        verify(binder, never()).bind(any(), any(), any());
        assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?signupAttempt=pending-attempt");
    }

    @Test
    @DisplayName("기존 회원은 제공자 동의 조회 결과가 없어도 그대로 로그인한다")
    void logsInExistingMemberWithoutNewConsent() throws Exception {
        when(socialAuth.socialLogin(any())).thenReturn(new SocialLoginResult(user, false));

        handler.onAuthenticationSuccess(request, response, authentication("naver", false));

        verify(binder).bind(request, response, user);
        assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=false");
    }

    private OAuth2AuthenticationToken authentication(String provider, boolean accepted) {
        Map<String, Object> attributes = new HashMap<>(Map.of(
                "id", "123", "name", "회원", "mobile", "01081234567",
                "nickname", "회원", "email", "kakao@example.com",
                "is_email_valid", true, "is_email_verified", true));
        if (accepted) attributes.put(PolicyAcceptance.class.getName(), acceptance);
        var principal = new DefaultOAuth2User(List.of(new SimpleGrantedAuthority("ROLE_USER")), attributes, "id");
        return new OAuth2AuthenticationToken(principal, principal.getAuthorities(), provider);
    }
}
