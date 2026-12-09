package com.personal.happygallery.adapter.in.web.customer;

import com.personal.happygallery.adapter.in.web.booking.dto.SendVerificationRequest;
import com.personal.happygallery.adapter.in.web.customer.dto.CustomerLoginRequest;
import com.personal.happygallery.adapter.in.web.customer.dto.SignupRequest;
import com.personal.happygallery.adapter.in.web.policy.dto.PolicyAcceptanceRequest;
import com.personal.happygallery.adapter.in.web.security.customer.CustomerAuthenticationFilter;
import com.personal.happygallery.adapter.in.web.security.customer.SocialLoginAuthenticationHandler;
import com.personal.happygallery.adapter.in.web.security.customer.SocialSignupIntentStore;
import com.personal.happygallery.adapter.out.persistence.policy.PolicyConsentRepository;
import com.personal.happygallery.application.policy.PolicyAcceptance;
import com.personal.happygallery.application.customer.port.out.PhoneVerificationReaderPort;
import com.personal.happygallery.application.customer.port.out.UserReaderPort;
import com.personal.happygallery.domain.user.KoreanPhoneNumber;
import com.personal.happygallery.domain.booking.PhoneVerificationPurpose;
import com.personal.happygallery.domain.policy.PolicyConsentPurpose;
import com.personal.happygallery.domain.policy.PolicyConsentType;
import com.personal.happygallery.domain.user.SocialProvider;
import com.personal.happygallery.support.TestCleanupSupport;
import com.personal.happygallery.support.UseCaseIT;
import jakarta.servlet.Filter;
import jakarta.servlet.http.Cookie;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.client.authentication.OAuth2AuthenticationToken;
import org.springframework.security.oauth2.core.user.DefaultOAuth2User;
import org.springframework.security.oauth2.core.oidc.OidcIdToken;
import org.springframework.security.oauth2.core.oidc.user.DefaultOidcUser;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.WebApplicationContext;
import tools.jackson.databind.ObjectMapper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.SoftAssertions.assertSoftly;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
import static org.hamcrest.Matchers.startsWith;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf;
import static org.springframework.security.test.web.servlet.setup.SecurityMockMvcConfigurers.springSecurity;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.cookie;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@UseCaseIT
class CustomerAuthUseCaseIT {

    @Autowired WebApplicationContext context;
    @Autowired @Qualifier("springSessionRepositoryFilter") Filter springSessionRepositoryFilter;
    @Autowired ObjectMapper objectMapper;
    @Autowired TestCleanupSupport cleanupSupport;
    @Autowired PhoneVerificationReaderPort phoneVerificationReader;
    @Autowired UserReaderPort userReader;
    @Autowired SocialLoginAuthenticationHandler socialLoginAuthenticationHandler;
    @Autowired SocialSignupIntentStore socialSignupIntentStore;
    @Autowired PolicyConsentRepository policyConsentRepository;

    MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        mockMvc = MockMvcBuilders.webAppContextSetup(context)
                .addFilters(springSessionRepositoryFilter)
                .apply(springSecurity())
                .build();
    }

    @AfterEach
    void tearDown() {
        cleanupSupport.clearUsers();
    }

    @DisplayName("회원가입 후 사용자 정보와 세션 쿠키를 받는다")
    @Test
    void signup_success() throws Exception {
        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(verifiedSignupRequest(
                                "test@example.com", "테스트", "010-1234-5678"))))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.id").isNumber())
                .andExpect(jsonPath("$.email").value("test@example.com"))
                .andExpect(jsonPath("$.name").value("테스트"))
                .andExpect(jsonPath("$.phone").value("01012345678"))
                .andExpect(jsonPath("$.phoneVerified").value(true))
                .andExpect(jsonPath("$.provider").doesNotExist())
                .andExpect(cookie().exists("HG_SESSION"))
                .andExpect(cookie().httpOnly("HG_SESSION", true))
                .andExpect(cookie().secure("HG_SESSION", true))
                .andExpect(cookie().sameSite("HG_SESSION", "lax"));

        Long userId = userReader.findByEmail("test@example.com").orElseThrow().getId();
        assertThat(policyConsentRepository.findByUserIdOrderById(userId))
                .satisfiesExactly(
                        consent -> assertSoftly(softly -> {
                            softly.assertThat(consent.getType())
                                    .isEqualTo(PolicyConsentType.TERMS_OF_SERVICE);
                            softly.assertThat(consent.getPurpose())
                                    .isEqualTo(PolicyConsentPurpose.MEMBER_SIGNUP);
                            softly.assertThat(consent.getPolicyVersion()).isEqualTo("2026-09-11-v1");
                            softly.assertThat(consent.getAcceptedAt()).isNotNull();
                        }),
                        consent -> assertSoftly(softly -> {
                            softly.assertThat(consent.getType())
                                    .isEqualTo(PolicyConsentType.PRIVACY_POLICY);
                            softly.assertThat(consent.getPurpose())
                                    .isEqualTo(PolicyConsentPurpose.MEMBER_SIGNUP);
                            softly.assertThat(consent.getPolicyVersion()).isEqualTo("2026-09-12-v1");
                            softly.assertThat(consent.getAcceptedAt()).isNotNull();
                        }));
    }

    @DisplayName("중복 이메일로 회원가입하면 409를 반환한다")
    @Test
    void signup_duplicateEmail_conflict() throws Exception {
        SignupRequest request = verifiedSignupRequest(
                "dup@example.com", "테스트", "010-0000-0000");
        SignupRequest duplicateRequest = verifiedSignupRequest(
                "DUP@EXAMPLE.COM", "테스트", "010-0000-0001");

        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(request)))
                .andExpect(status().isCreated());

        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(duplicateRequest)))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("EMAIL_ALREADY_EXISTS"));

        SignupRequest retryRequest = new SignupRequest(
                "retry@example.com",
                duplicateRequest.password(),
                duplicateRequest.name(),
                duplicateRequest.phone(),
                duplicateRequest.verificationCode(),
                duplicateRequest.policyAcceptance());
        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(retryRequest)))
                .andExpect(status().isCreated());
    }

    @DisplayName("인증되지 않은 회원가입은 이메일 존재 여부와 무관하게 같은 오류를 반환한다")
    @Test
    void signup_unverifiedRequestDoesNotRevealEmailExistence() throws Exception {
        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(verifiedSignupRequest(
                                "existing@example.com", "기존 회원", "010-0000-0010"))))
                .andExpect(status().isCreated());

        SignupRequest existingEmail = new SignupRequest(
                "existing@example.com",
                "password123",
                "공격자",
                "01000000011",
                "000000",
                acceptedPolicies());
        SignupRequest unknownEmail = new SignupRequest(
                "unknown@example.com",
                "password123",
                "공격자",
                "01000000012",
                "000000",
                acceptedPolicies());

        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(existingEmail)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("PHONE_VERIFICATION_FAILED"))
                .andExpect(jsonPath("$.message").value(
                        "휴대폰 인증에 실패했습니다. 코드를 확인하거나 재발송하세요."));

        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(unknownEmail)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("PHONE_VERIFICATION_FAILED"))
                .andExpect(jsonPath("$.message").value(
                        "휴대폰 인증에 실패했습니다. 코드를 확인하거나 재발송하세요."));
    }

    @DisplayName("인증 코드가 유효하지 않으면 회원가입을 거절한다")
    @Test
    void signup_rejectsInvalidPhoneVerification() throws Exception {
        String issuedCode = issueVerificationCode("01012345678");
        String invalidCode = issuedCode.equals("000000") ? "000001" : "000000";

        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(new SignupRequest(
                                "invalid-code@example.com",
                                "password123",
                                "테스트",
                                "01012345678",
                                invalidCode,
                                acceptedPolicies()))))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("PHONE_VERIFICATION_FAILED"));
    }

    @DisplayName("로그인 성공 시 사용자 정보와 세션 쿠키를 받는다")
    @Test
    void login_success() throws Exception {
        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(verifiedSignupRequest(
                                "login@example.com", "로그인", "010-1111-2222"))))
                .andExpect(status().isCreated());

        mockMvc.perform(post("/api/v1/auth/login")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(
                                new CustomerLoginRequest("LOGIN@EXAMPLE.COM", "password123"))))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.email").value("login@example.com"))
                .andExpect(cookie().exists("HG_SESSION"));
    }

    @DisplayName("잘못된 비밀번호로 로그인하면 401을 반환한다")
    @Test
    void login_wrongPassword_unauthorized() throws Exception {
        mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(verifiedSignupRequest(
                                "wrong@example.com", "테스트", "010-3333-4444"))))
                .andExpect(status().isCreated());

        mockMvc.perform(post("/api/v1/auth/login")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(
                                new CustomerLoginRequest("wrong@example.com", "wrongpassword"))))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("INVALID_CREDENTIALS"));
    }

    @DisplayName("로그아웃 후 세션 쿠키가 삭제된다")
    @Test
    void logout_clearsCookie() throws Exception {
        var signupResult = mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(verifiedSignupRequest(
                                "logout@example.com", "로그아웃", "010-9999-0000"))))
                .andExpect(status().isCreated())
                .andReturn();

        var sessionCookie = signupResult.getResponse().getCookie("HG_SESSION");

        mockMvc.perform(post("/api/v1/auth/logout")
                        .with(csrf())
                        .cookie(sessionCookie))
                .andExpect(status().isNoContent())
                .andExpect(cookie().maxAge("HG_SESSION", 0));
    }

    @DisplayName("소셜 로그인 시작은 서버가 만든 state와 고정 callback으로 제공자에 이동한다")
    @Test
    void socialLogin_redirectsToProviderWithServerAuthorizationRequest() throws Exception {
        mockMvc.perform(get("/api/v1/auth/social/authorization/google"))
                .andExpect(status().is3xxRedirection())
                .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
                .andExpect(header().string(HttpHeaders.LOCATION,
                        startsWith("https://accounts.google.com/o/oauth2/v2/auth")))
                .andExpect(header().string(HttpHeaders.LOCATION,
                        containsString("state=")))
                .andExpect(header().string(HttpHeaders.LOCATION,
                        containsString("redirect_uri=")))
                .andExpect(cookie().exists("HG_SESSION"))
                .andReturn();
    }

    @DisplayName("소셜 로그인 callback의 state가 세션과 다르면 외부 토큰 교환 전에 실패한다")
    @Test
    void socialLogin_rejectsMismatchedState() throws Exception {
        var authorizationResult = mockMvc.perform(get("/api/v1/auth/social/authorization/naver"))
                .andExpect(status().is3xxRedirection())
                .andReturn();

        mockMvc.perform(get("/api/v1/auth/social/callback/naver")
                        .cookie(authorizationResult.getResponse().getCookie("HG_SESSION"))
                        .param("code", "unused-code")
                        .param("state", "wrong-state"))
                .andExpect(status().is3xxRedirection())
                .andExpect(header().string(HttpHeaders.LOCATION,
                        "/auth/callback?error=SOCIAL_LOGIN_FAILED"));
    }

    @DisplayName("소셜 회원가입 intent 생성은 CSRF를 요구하고 동의 값을 OAuth URL에 노출하지 않는다")
    @Test
    void socialSignupIntent_requiresCsrfAndReturnsOpaqueAuthorizationUrl() throws Exception {
        mockMvc.perform(post("/api/v1/auth/social/signup-intents/google")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(acceptedPolicies())))
                .andExpect(status().isForbidden());

        mockMvc.perform(post("/api/v1/auth/social/signup-intents/google")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(acceptedPolicies())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.authorizationUrl",
                        startsWith("/api/v1/auth/social/authorization/google?signupAttempt=")))
                .andExpect(jsonPath("$.authorizationUrl", not(containsString("termsVersion"))))
                .andExpect(cookie().exists("HG_SESSION"));
    }

    @DisplayName("검증된 Google 로그인은 회원 세션 하나로 전환된다")
    @Test
    void socialLogin_bindsCustomerSessionAfterVerifiedGoogleLogin() throws Exception {
        Instant now = Instant.now();
        OidcIdToken idToken = new OidcIdToken(
                "google-id-token",
                now,
                now.plusSeconds(300),
                Map.of(
                        "sub", "google-account-id",
                        "email", "google@example.com",
                        "email_verified", true,
                        "name", "구글 사용자"));
        DefaultOidcUser principal = new DefaultOidcUser(List.of(), idToken, "sub");
        OAuth2AuthenticationToken authentication = new OAuth2AuthenticationToken(
                principal, principal.getAuthorities(), "google");
        MockHttpServletRequest request = socialCallbackRequest(SocialProvider.GOOGLE);
        MockHttpSession session = (MockHttpSession) request.getSession(false);
        String anonymousSessionId = session.getId();
        MockHttpServletResponse response = new MockHttpServletResponse();

        socialLoginAuthenticationHandler.onAuthenticationSuccess(request, response, authentication);

        assertThat(session.getAttribute(CustomerAuthenticationFilter.CUSTOMER_USER_ID_SESSION_ATTRIBUTE))
                .isInstanceOf(Long.class);
        assertThat(session.getId()).isNotEqualTo(anonymousSessionId);
        assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=true");
    }

    @DisplayName("네이버 제공자 약관 동의가 있으면 자체 가입 의도 없이 회원과 동의 이력을 생성한다")
    @Test
    void socialLogin_acceptsProviderTermsWithoutSignupIntent() throws Exception {
        var acceptance = acceptedPolicies();
        Map<String, Object> attributes = Map.of(
                "id", "naver-provider-consent", "name", "간편가입 회원", "mobile", "01081234569",
                PolicyAcceptance.class.getName(), new PolicyAcceptance(
                        acceptance.termsVersion(), true, acceptance.privacyVersion(), true));
        var principal = new DefaultOAuth2User(
                List.of(new SimpleGrantedAuthority("ROLE_USER")), attributes, "id");
        var authentication = new OAuth2AuthenticationToken(principal, principal.getAuthorities(), "naver");
        var request = new MockHttpServletRequest();
        var response = new MockHttpServletResponse();

        socialLoginAuthenticationHandler.onAuthenticationSuccess(request, response, authentication);

        assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=true");
        Long userId = (Long) request.getSession().getAttribute(
                CustomerAuthenticationFilter.CUSTOMER_USER_ID_SESSION_ATTRIBUTE);
        assertThat(userReader.findById(userId)).isPresent();
        assertThat(policyConsentRepository.findAll()).hasSize(2)
                .allMatch(consent -> consent.getUserId().equals(userId)
                        && consent.getPurpose() == PolicyConsentPurpose.SOCIAL_SIGNUP);
    }

    @DisplayName("네이버 로그인은 미검증 프로필 이메일을 회원 이메일로 저장하지 않는다")
    @Test
    void socialLogin_doesNotPersistNaverProfileEmail() throws Exception {
        Map<String, Object> attributes = Map.of(
                "id", "naver-account-id",
                "email", "unverified@naver.com",
                "name", "네이버 사용자",
                "mobile", "010-8123-4567");
        DefaultOAuth2User principal = new DefaultOAuth2User(
                List.of(new SimpleGrantedAuthority("ROLE_USER")), attributes, "id");
        OAuth2AuthenticationToken authentication = new OAuth2AuthenticationToken(
                principal, principal.getAuthorities(), "naver");
        MockHttpServletRequest request = socialCallbackRequest(SocialProvider.NAVER);
        MockHttpSession session = (MockHttpSession) request.getSession(false);
        MockHttpServletResponse response = new MockHttpServletResponse();

        socialLoginAuthenticationHandler.onAuthenticationSuccess(request, response, authentication);

        Long userId = (Long) session.getAttribute(
                CustomerAuthenticationFilter.CUSTOMER_USER_ID_SESSION_ATTRIBUTE);
        var user = userReader.findById(userId).orElseThrow();
        assertSoftly(softly -> {
            softly.assertThat(user.getEmail()).isNull();
            softly.assertThat(user.getEmailEnc()).isNull();
            softly.assertThat(user.getEmailHmac()).isNull();
            softly.assertThat(user.getName()).isEqualTo("네이버 사용자");
            softly.assertThat(user.getPhone()).isEqualTo("01081234567");
            softly.assertThat(user.isPhoneVerified()).isFalse();
            softly.assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=true");
        });
    }

    @DisplayName("검증된 카카오 로그인은 숫자 제공자 ID와 이메일로 회원을 만든다")
    @Test
    void socialLogin_createsCustomerFromVerifiedKakaoProfile() throws Exception {
        Map<String, Object> attributes = Map.of(
                "id", 123456789L,
                "email", "kakao@example.com",
                "is_email_valid", true,
                "is_email_verified", true,
                "nickname", "카카오 사용자",
                "phone_number", "+82 10-8123-4568",
                "phone_number_needs_agreement", false);
        DefaultOAuth2User principal = new DefaultOAuth2User(
                List.of(new SimpleGrantedAuthority("ROLE_USER")), attributes, "id");
        OAuth2AuthenticationToken authentication = new OAuth2AuthenticationToken(
                principal, principal.getAuthorities(), "kakao");
        MockHttpServletRequest request = socialCallbackRequest(SocialProvider.KAKAO);
        MockHttpSession session = (MockHttpSession) request.getSession(false);
        MockHttpServletResponse response = new MockHttpServletResponse();

        socialLoginAuthenticationHandler.onAuthenticationSuccess(request, response, authentication);

        Long userId = (Long) session.getAttribute(
                CustomerAuthenticationFilter.CUSTOMER_USER_ID_SESSION_ATTRIBUTE);
        var user = userReader.findById(userId).orElseThrow();
        assertSoftly(softly -> {
            softly.assertThat(user.getEmail()).isEqualTo("kakao@example.com");
            softly.assertThat(user.getName()).isEqualTo("카카오 사용자");
            softly.assertThat(user.getPhone()).isEqualTo("01081234568");
            softly.assertThat(user.isPhoneVerified()).isFalse();
            softly.assertThat(response.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=true");
        });
    }

    @DisplayName("유효하거나 검증된 이메일이 아닌 카카오 프로필은 로그인을 거절한다")
    @Test
    void socialLogin_rejectsUnverifiedKakaoEmail() throws Exception {
        Map<String, Object> attributes = Map.of(
                "id", 987654321L,
                "email", "unverified-kakao@example.com",
                "is_email_valid", true,
                "is_email_verified", false,
                "nickname", "미검증 카카오 사용자");
        DefaultOAuth2User principal = new DefaultOAuth2User(
                List.of(new SimpleGrantedAuthority("ROLE_USER")), attributes, "id");
        OAuth2AuthenticationToken authentication = new OAuth2AuthenticationToken(
                principal, principal.getAuthorities(), "kakao");
        MockHttpServletRequest request = socialCallbackRequest(SocialProvider.KAKAO);
        MockHttpServletResponse response = new MockHttpServletResponse();

        socialLoginAuthenticationHandler.onAuthenticationSuccess(request, response, authentication);

        assertSoftly(softly -> {
            softly.assertThat(response.getRedirectedUrl())
                    .isEqualTo("/auth/callback?error=SOCIAL_LOGIN_FAILED");
            softly.assertThat(userReader.findByEmail("unverified-kakao@example.com")).isEmpty();
        });
    }

    @DisplayName("OAuth 시작 GET의 약관 query만으로는 신규 소셜 회원을 만들지 않는다")
    @Test
    void socialLogin_doesNotTrustLegacyPolicyQueryParameters() throws Exception {
        Instant now = Instant.now();
        OidcIdToken idToken = new OidcIdToken(
                "legacy-query-token",
                now,
                now.plusSeconds(300),
                Map.of(
                        "sub", "legacy-query-account",
                        "email", "legacy-query@example.com",
                        "email_verified", true,
                        "name", "과거 Query 사용자"));
        DefaultOidcUser principal = new DefaultOidcUser(List.of(), idToken, "sub");
        OAuth2AuthenticationToken authentication = new OAuth2AuthenticationToken(
                principal, principal.getAuthorities(), "google");
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setSession(new MockHttpSession());
        request.addParameter("termsVersion", "2026-09-11-v1");
        request.addParameter("termsAccepted", "true");
        request.addParameter("privacyVersion", "2026-08-08-v1");
        request.addParameter("privacyAccepted", "true");
        request.addParameter("state", "unbound-state");
        MockHttpServletResponse response = new MockHttpServletResponse();

        socialLoginAuthenticationHandler.onAuthenticationSuccess(request, response, authentication);

        assertSoftly(softly -> {
            softly.assertThat(response.getRedirectedUrl())
                    .startsWith("/auth/callback?signupAttempt=");
            softly.assertThat(userReader.findByEmail("legacy-query@example.com")).isEmpty();
        });
        String attemptId = response.getRedirectedUrl().split("signupAttempt=")[1];
        MockHttpSession session = (MockHttpSession) request.getSession();
        MockMvc completionMvc = MockMvcBuilders.webAppContextSetup(context).apply(springSecurity()).build();
        String completionBody = objectMapper.writeValueAsString(Map.of(
                "attemptId", attemptId, "policyAcceptance", acceptedPolicies()));
        completionMvc.perform(post("/api/v1/auth/social/signup-completion")
                        .session(session).contentType(MediaType.APPLICATION_JSON).content(completionBody))
                .andExpect(status().isForbidden());
        completionMvc.perform(post("/api/v1/auth/social/signup-completion")
                        .session(session).with(csrf()).contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(Map.of("attemptId", attemptId,
                                "policyAcceptance", new PolicyAcceptanceRequest("old", true, "old", true)))))
                .andExpect(status().isUnprocessableEntity());
        assertThat(userReader.findByEmail("legacy-query@example.com")).isEmpty();
        String oldSessionId = session.getId();
        completionMvc.perform(post("/api/v1/auth/social/signup-completion")
                        .session(session).with(csrf()).contentType(MediaType.APPLICATION_JSON).content(completionBody))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.email").value("legacy-query@example.com"));
        var created = userReader.findByEmail("legacy-query@example.com").orElseThrow();
        assertThat(session.getAttribute(CustomerAuthenticationFilter.CUSTOMER_USER_ID_SESSION_ATTRIBUTE))
                .isEqualTo(created.getId());
        assertThat(policyConsentRepository.findAll()).hasSize(2);
        assertThat(session.getId()).isNotEqualTo(oldSessionId);
        completionMvc.perform(post("/api/v1/auth/social/signup-completion")
                        .session(session).with(csrf()).contentType(MediaType.APPLICATION_JSON).content(completionBody))
                .andExpect(status().isUnauthorized());

        var existingLoginRequest = new MockHttpServletRequest();
        var existingLoginResponse = new MockHttpServletResponse();
        socialLoginAuthenticationHandler.onAuthenticationSuccess(
                existingLoginRequest, existingLoginResponse, authentication);
        assertThat(existingLoginResponse.getRedirectedUrl()).isEqualTo("/auth/callback?newUser=false");
        assertThat(existingLoginRequest.getSession().getAttribute("pendingSocialSignup")).isNull();
        assertThat(policyConsentRepository.findAll()).hasSize(2);
    }

    @DisplayName("기존 세션으로 로그인하면 세션 ID가 교체된다")
    @Test
    void login_rotatesExistingSessionId() throws Exception {
        var signupResult = mockMvc.perform(post("/api/v1/auth/signup")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(verifiedSignupRequest(
                                "rotate@example.com", "세션교체", "010-7777-8888"))))
                .andExpect(status().isCreated())
                .andReturn();
        var existingSession = signupResult.getResponse().getCookie("HG_SESSION");

        var loginResult = mockMvc.perform(post("/api/v1/auth/login")
                        .with(csrf())
                        .cookie(existingSession)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(
                                new CustomerLoginRequest("rotate@example.com", "password123"))))
                .andExpect(status().isOk())
                .andReturn();

        assertThat(loginResult.getResponse().getCookie("HG_SESSION"))
                .isNotNull()
                .extracting(Cookie::getValue)
                .isNotEqualTo(existingSession.getValue());
    }

    private SignupRequest verifiedSignupRequest(String email, String name, String phone) throws Exception {
        return new SignupRequest(
                email,
                "password123",
                name,
                phone,
                issueVerificationCode(phone),
                acceptedPolicies());
    }

    private MockHttpServletRequest socialCallbackRequest(SocialProvider provider) {
        MockHttpServletRequest request = new MockHttpServletRequest();
        MockHttpSession session = new MockHttpSession();
        session.setNew(false);
        request.setSession(session);
        request.addParameter("state", "social-policy-state");
        String attemptId = socialSignupIntentStore.start(
                request, provider, acceptedPolicies().toCommand());
        assertThat(socialSignupIntentStore.bindOauthState(
                request, attemptId, provider, "social-policy-state")).isTrue();
        return request;
    }

    private PolicyAcceptanceRequest acceptedPolicies() {
        return new PolicyAcceptanceRequest(
                "2026-09-11-v1", true, "2026-09-12-v1", true);
    }

    private String issueVerificationCode(String phone) throws Exception {
        String normalizedPhone = KoreanPhoneNumber.required(phone);
        mockMvc.perform(post("/api/v1/bookings/phone-verifications")
                        .with(csrf())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(objectMapper.writeValueAsString(new SendVerificationRequest(
                                normalizedPhone, PhoneVerificationPurpose.SIGNUP))))
                .andExpect(status().isOk());
        return phoneVerificationReader.findLatestUnverifiedCode(
                        normalizedPhone, PhoneVerificationPurpose.SIGNUP)
                .orElseThrow(() -> new AssertionError("No verification code found"))
                .getCode();
    }
}
