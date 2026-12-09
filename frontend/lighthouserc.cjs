// 운영 공개 페이지의 측정 결과다. PR의 결정적 SSR 계약 검사는 별도 CI에서 수행한다.
module.exports = {
  ci: {
    collect: {
      url: [
        "https://happy-gallery.com/",
        "https://happy-gallery.com/products",
        "https://happy-gallery.com/classes",
      ],
      numberOfRuns: 3,
      settings: {
        chromeFlags: ["--no-sandbox", "--disable-dev-shm-usage"],
        onlyCategories: ["performance", "accessibility", "best-practices", "seo"],
      },
    },
    assert: {
      assertions: {
        "categories:seo": ["warn", { minScore: 0.95 }],
        "categories:accessibility": ["warn", { minScore: 0.9 }],
        "categories:performance": ["warn", { minScore: 0.8 }],
      },
    },
    upload: { target: "filesystem", outputDir: "frontend/lighthouse-report" },
  },
};
