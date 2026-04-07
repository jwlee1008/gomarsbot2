# 01. 시스템 아키텍처 상세 (System Architecture)

> **최종 수정일:** 2026-04-05

---

## 1. 시스템 개요 및 설계 철학

- 24시간 무중단 운용을 위한 프로세스 격리 설계
- 단일 장애점(SPOF) 제거: 각 워커 독립 실행, Redis 기반 느슨한 결합
- Windows 네이티브 최적화 (winloop + NSSM 데몬화)

---

## 2. 프로세스 분리 맵 (4-Worker 모델)

| 프로세스 | 역할 | CPU Affinity | 이벤트 루프 |
|----------|------|-------------|-------------|
| Crawler Workers | 데이터 수집, 전처리, Redis 발행 | 2코어 | winloop |
| AI Inference Worker | Ollama 호출, JSON 파싱, 스코어 발행 | 2코어 | asyncio |
| Trading Core | 시그널 계산, 주문 실행, 리스크 관리 | 2코어 | winloop |
| Monitor Dashboard | 헬스체크, 로깅, 웹 대시보드 | 1코어 | uvicorn |

---

## 3. Redis Streams 통신 프로토콜

<!-- TODO: 메시지 포맷 JSON 스키마, consumer group 설정 -->

---

## 4. 데이터 흐름도

```
크롤링 → 전처리 → Redis(raw:texts) → AI 추론 → Redis(scored:texts)
→ 시그널 계산 → 리스크 검증 → 주문 실행 → Redis(signals:trade) → 로깅
```

---

## 5. SQLite 스키마

<!-- TODO: trades, signals, sentiment_log, health_log 테이블 DDL -->

---

## 6. NSSM 서비스 등록 절차

<!-- TODO: install_services.bat 내용 -->

---

## 7. 장애 복구 시나리오

| 장애 | 자동 복구 방법 |
|------|---------------|
| Redis 다운 | 5초 간격 재연결, 최대 10회 |
| Ollama 크래시 | NSSM 자동 재시작 → 모델 워밍업 |
| 거래소 점검 | ccxt 에러 감지 → 트레이딩 일시정지 |
