package com.personal.happygallery.adapter.out.external.oauth;

import com.personal.happygallery.application.policy.PolicyAcceptance;
import com.personal.happygallery.application.policy.PolicyConsentProperties;
import java.util.List;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.security.oauth2.client.userinfo.OAuth2UserRequest;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/** 제공자 토큰이 유효한 UserInfo 처리 중에만 약관 동의를 조회한다. 토큰과 원문 응답은 저장하지 않는다. */
final class SocialServiceTermsClient {
    private static final Logger log = LoggerFactory.getLogger(SocialServiceTermsClient.class);
    private final SocialServiceTermsProperties properties;
    private final PolicyConsentProperties policy;
    private final RestClient naver;
    private final RestClient kakao;

    SocialServiceTermsClient(SocialServiceTermsProperties properties, PolicyConsentProperties policy,
                             RestClient naver, RestClient kakao) {
        this.properties = properties;
        this.policy = policy;
        this.naver = naver;
        this.kakao = kakao;
    }

    PolicyAcceptance resolve(OAuth2UserRequest request, Object profileId) {
        String provider = request.getClientRegistration().getRegistrationId();
        String token = request.getAccessToken().getTokenValue();
        try {
            boolean accepted = switch (provider) {
                case "naver" -> properties.naverEnabled() && naverAccepted(
                        token, request.getClientRegistration().getClientId());
                case "kakao" -> properties.kakaoEnabled() && kakaoAccepted(token, profileId);
                default -> false;
            };
            return accepted ? new PolicyAcceptance(
                    policy.termsVersion(), true, policy.privacyVersion(), true) : null;
        } catch (RestClientException exception) {
            // 응답 본문에 토큰·개인정보가 있을 수 있어 예외 메시지와 원문은 기록하지 않는다.
            log.warn("소셜 서비스 약관 조회 실패: provider={}. 자체 동의 절차로 진행합니다.", provider);
            return null;
        }
    }

    private boolean kakaoAccepted(String token, Object profileId) {
        KakaoTerms response = kakao.get().uri("https://kapi.kakao.com/v2/user/service_terms")
                .headers(headers -> headers.setBearerAuth(token)).retrieve().body(KakaoTerms.class);
        if (response == null || profileId == null || !String.valueOf(profileId).equals(response.id())
                || response.service_terms() == null) return false;
        List<String> tags = response.service_terms().stream()
                .filter(term -> term != null && Boolean.TRUE.equals(term.agreed()))
                .map(KakaoTerm::tag).toList();
        return containsCurrentPolicies(tags);
    }

    private boolean naverAccepted(String token, String clientId) {
        NaverTerms response = naver.get().uri("https://openapi.naver.com/v1/nid/agreement")
                .headers(headers -> headers.setBearerAuth(token)).retrieve().body(NaverTerms.class);
        if (response == null || !"success".equals(response.result()) || response.agreementInfos() == null) {
            return false;
        }
        List<String> tags = response.agreementInfos().stream()
                .filter(term -> term != null && clientId.equals(term.clientId())
                        && term.agreeDate() != null && !term.agreeDate().isBlank())
                .map(NaverTerm::termCode).toList();
        return containsCurrentPolicies(tags);
    }

    private boolean containsCurrentPolicies(List<String> tags) {
        // 약관 버전이 바뀌면 태그도 달라져, 과거 약관 동의를 현재 동의로 간주하지 않는다.
        return tags.contains("terms_" + policy.termsVersion().replace('-', '_'))
                && tags.contains("privacy_" + policy.privacyVersion().replace('-', '_'));
    }

    record KakaoTerms(String id, List<KakaoTerm> service_terms) {}
    record KakaoTerm(String tag, Boolean agreed) {}
    record NaverTerms(String result, List<NaverTerm> agreementInfos) {}
    record NaverTerm(String termCode, String clientId, String agreeDate) {}
}
