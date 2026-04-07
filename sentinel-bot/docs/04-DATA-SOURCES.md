# 04. 데이터 소스 & API 명세 (Data Sources)

> **최종 수정일:** 2026-04-05

---

## 1. X (Twitter) API v2

- **인증**: OAuth 2.0 Bearer Token (Basic Plan $100/mo)
- **엔드포인트**: Filtered Stream (`/2/tweets/search/stream`)
- **Rate Limit**: 450 req/15min (Basic)
- **폴백**: Nitter RSS (무료, 불안정)

### 팔로우 시드 리스트
```
@whale_alert, @lookonchain, @EmberCN, @ali_charts,
@CryptoQuant_App, @WatcherGuru
```

---

## 2. Telegram (Telethon)

- **인증**: 사용자 계정 API (api_id, api_hash)
- **모니터링 채널**: <!-- TODO: 채널 목록 -->
- **세션 관리**: SQLite 세션 파일, 재인증 자동화

---

## 3. Reddit (PRAW)

- **인증**: OAuth2 Script App
- **서브레딧**: r/CryptoCurrency, r/Bitcoin, r/ethereum
- **필터**: Hot 상위 25 + New 스트림
- **Rate Limit**: 60 req/min

---

## 4. CryptoPanic API

- **인증**: API Key (무료 티어)
- **엔드포인트**: `/api/v1/posts/`
- **필터**: `kind=news`, `currencies=BTC,ETH`
- **갱신 주기**: 1분

---

## 5. Whale Alert API

- **인증**: API Key
- **최소 거래 임계값**: $500,000+
- **Rate Limit**: 10 req/min (무료)

---

## 6. Fear & Greed Index

- **소스**: alternative.me API
- **갱신 주기**: 10분
- **용도**: 보조 확인 지표 (매매 방아쇠 아님)

---

## 7. 텍스트 전처리 파이프라인

```
원본 텍스트
  → URL 제거
  → 이모지 → 텍스트 변환 (🚀→"rocket", 📉→"chart_down")
  → 비영어 텍스트 스킵 (옵션 A)
  → 500자 트렁케이션
  → Redis 발행
```

---

## 8. Rate Limit 대응 전략

| 소스 | 전략 |
|------|------|
| X API | 429 시 Retry-After 헤더 존중 → 폴백 RSS |
| Reddit | 60초당 버킷 관리 |
| CryptoPanic | 요청 간 1초 sleep |
| Whale Alert | 요청 간 6초 sleep |
