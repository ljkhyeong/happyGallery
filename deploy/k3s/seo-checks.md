# SEO 검사 운영

전체 CI의 `Frontend Build` 잡에서 `SEO Contract Checks` 단계가 실패하면 CI Gate가 차단된다. 같은 잡의 production SSR 빌드를 재사용하고 고정된 공개 API 응답으로 첫 HTML을 확인한다. Java·DB·Chromium 설치와 운영 사이트 접속은 필요 없다. 일반 브라우저 smoke는 `@seo`를 제외해 같은 검사를 반복하지 않는다.

```bash
cd frontend
npm ci
npm run build
npm run test:seo
```

- `tests/seo/*.test.mjs`: 메타·JSON-LD·사이트맵 builder, 정책 버전, IndexNow 키 노출 조건
- `ssr-root-document.spec.ts`: 홈 본문·canonical·CSP nonce
- `seo-contract.spec.ts`: 상품 첫 HTML·title·description·JSON-LD, 목록 canonical, robots·sitemap, 상세/없는 경로 404, 개인 화면 noindex, API 장애 시 noindex

`playwright.seo.config.ts`는 production 서버와 fixture API를 독립 실행한다. 3000·3001이 사용 중이면 `PLAYWRIGHT_FRONTEND_PORT`·`PLAYWRIGHT_SSR_UPSTREAM_PORT`를 지정한다. 실패 진단은 CI artifact `seo-contract-diagnostics`에서 확인한다.

운영 배포 후 `verify.sh`의 HTTPS·SSR·robots·sitemap·404 검사는 계속 유지한다. PR 검사는 배포된 설정·DNS·인증서의 실제 동작을 대신하지 않는다.

`SEO Quality Report`는 매주 월요일 04:40 KST와 수동 실행 시 운영 홈·상품 목록·수업 목록을 각각 세 번 측정한다. Lighthouse SEO·접근성·성능·Best Practices 보고서를 GitHub artifact `seo-quality-report`로 14일 보관한다. 공개 페이지 GET 요청만 수행하며 외부 공개 보고서 저장소로 업로드하지 않는다.

품질 점수 기준은 경고부터 시작한다. 네트워크·서버 상태에 따른 성능 점수 변동으로 긴급 보안 PR의 병합을 막지 않는다. 측정 도구 자체의 실행 실패는 workflow 실패로 표시한다. Lighthouse 점수가 검색 순위나 실제 색인을 보장하지 않으므로 검색 유입·색인은 Search Console 등에서 별도로 확인한다.
