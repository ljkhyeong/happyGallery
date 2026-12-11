package com.personal.happygallery.adapter.out.external.oauth;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "app.social-service-terms")
public record SocialServiceTermsProperties(boolean naverEnabled, boolean kakaoEnabled) {}
