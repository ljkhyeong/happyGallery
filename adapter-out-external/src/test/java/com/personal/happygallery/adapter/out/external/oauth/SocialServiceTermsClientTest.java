package com.personal.happygallery.adapter.out.external.oauth;

import com.personal.happygallery.application.policy.PolicyConsentProperties;
import java.time.Instant;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.security.oauth2.client.registration.ClientRegistration;
import org.springframework.security.oauth2.client.userinfo.OAuth2UserRequest;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.security.oauth2.core.OAuth2AccessToken;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.header;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withServerError;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class SocialServiceTermsClientTest {
    private final RestClient.Builder builder = RestClient.builder();
    private final MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
    private final RestClient restClient = builder.build();
    private final SocialServiceTermsClient client = client(true, true);

    @Test
    @DisplayName("카카오의 동일 회원이 현재 두 약관에 동의한 경우에만 가입 동의로 변환한다")
    void acceptsCurrentKakaoTerms() {
        expect("kakao", """
                {"id":123,"service_terms":[
                  {"tag":"terms_2026_09_11_v1","agreed":true,"required":true},
                  {"tag":"privacy_2026_09_12_v1","agreed":true,"required":true}]}
                """);
        var result = client.resolve(request("kakao"), 123L);
        assertThat(result).isNotNull();
        assertThat(result.termsVersion()).isEqualTo("2026-09-11-v1");
        assertThat(result.privacyVersion()).isEqualTo("2026-09-12-v1");
        assertThat(result.termsAccepted() && result.privacyAccepted()).isTrue();
        server.verify();
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{\"id\":999,\"service_terms\":[{\"tag\":\"terms_2026_09_11_v1\",\"agreed\":true},{\"tag\":\"privacy_2026_09_12_v1\",\"agreed\":true}]}",
            "{\"id\":123,\"service_terms\":[{\"tag\":\"terms_2026_09_11_v1\",\"agreed\":false},{\"tag\":\"privacy_2026_09_12_v1\",\"agreed\":true}]}",
            "{\"id\":123,\"service_terms\":[{\"tag\":\"terms_old\",\"agreed\":true},{\"tag\":\"privacy_2026_09_12_v1\",\"agreed\":true}]}",
            "{\"id\":123}", "{}", "not-json"
    })
    @DisplayName("카카오 동의 누락·철회·과거 버전·회원 불일치·비정상 응답은 자체 동의로 넘긴다")
    void rejectsInvalidKakaoTerms(String body) {
        expect("kakao", body);
        assertThat(client.resolve(request("kakao"), 123L)).isNull();
        server.verify();
    }

    @Test
    @DisplayName("네이버는 성공 응답의 현재 앱 약관 코드와 동의 일자를 확인한다")
    void acceptsCurrentNaverTerms() {
        expect("naver", naverResponse("success", "client", "terms_2026_09_11_v1", "date"));
        assertThat(client.resolve(request("naver"), "naver-user")).isNotNull();
        server.verify();
    }

    @ParameterizedTest
    @ValueSource(strings = {"failure", "wrong-client", "old-version", "missing-date", "missing-list"})
    @DisplayName("네이버 실패·다른 앱·과거 버전·동의 일자 누락은 가입 동의로 수락하지 않는다")
    void rejectsInvalidNaverTerms(String scenario) {
        String body = scenario.equals("missing-list") ? "{\"result\":\"success\"}"
                : naverResponse(scenario.equals("failure") ? "failure" : "success",
                        scenario.equals("wrong-client") ? "another-client" : "client",
                        scenario.equals("old-version") ? "terms_old" : "terms_2026_09_11_v1",
                        scenario.equals("missing-date") ? "" : "date");
        expect("naver", body);
        assertThat(client.resolve(request("naver"), "naver-user")).isNull();
        server.verify();
    }

    @Test
    @DisplayName("제공자 약관 API 장애는 인증을 실패시키지 않고 자체 동의로 넘긴다")
    void fallsBackOnProviderFailure() {
        server.expect(requestTo("https://openapi.naver.com/v1/nid/agreement")).andRespond(withServerError());
        assertThat(client.resolve(request("naver"), "naver-user")).isNull();
        server.verify();
    }

    @Test
    @DisplayName("구글과 콘솔 설정 전 제공자는 약관 API를 호출하지 않는다")
    void skipsDisabledProvidersAndGoogle() {
        assertThat(client(false, false).resolve(request("naver"), "naver-user")).isNull();
        assertThat(client(false, false).resolve(request("kakao"), 123L)).isNull();
        assertThat(client.resolve(request("google"), "google-user")).isNull();
        server.verify();
    }

    private SocialServiceTermsClient client(boolean naver, boolean kakao) {
        return new SocialServiceTermsClient(new SocialServiceTermsProperties(naver, kakao),
                new PolicyConsentProperties("2026-09-11-v1", "2026-09-12-v1"), restClient, restClient);
    }

    private void expect(String provider, String body) {
        server.expect(requestTo(provider.equals("kakao") ? "https://kapi.kakao.com/v2/user/service_terms"
                        : "https://openapi.naver.com/v1/nid/agreement"))
                .andExpect(header(HttpHeaders.AUTHORIZATION, "Bearer test-token"))
                .andRespond(withSuccess(body, MediaType.APPLICATION_JSON));
    }

    private String naverResponse(String result, String clientId, String terms, String date) {
        return """
                {"result":"%s","accessToken":"ignored","agreementInfos":[
                  {"termCode":"%s","clientId":"%s","agreeDate":"%s"},
                  {"termCode":"privacy_2026_09_12_v1","clientId":"%s","agreeDate":"%s"}]}
                """.formatted(result, terms, clientId, date, clientId, date);
    }

    static OAuth2UserRequest request(String provider) {
        var registration = ClientRegistration.withRegistrationId(provider).clientId("client")
                .authorizationGrantType(AuthorizationGrantType.AUTHORIZATION_CODE)
                .redirectUri("https://example.com/callback").authorizationUri("https://example.com/authorize")
                .tokenUri("https://example.com/token").userInfoUri("https://example.com/user")
                .userNameAttributeName("id").build();
        return new OAuth2UserRequest(registration, new OAuth2AccessToken(OAuth2AccessToken.TokenType.BEARER,
                "test-token", Instant.EPOCH, Instant.EPOCH.plusSeconds(300)));
    }
}
