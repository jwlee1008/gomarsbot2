# 08. 장애 대응 런북 (Troubleshooting)

> **최종 수정일:** 2026-04-05

---

## 1. Ollama VRAM 부족 에러

**증상**: `out of memory` 에러, 추론 실패 급증
**대응**:
1. `nvidia-smi`로 VRAM 사용량 확인
2. 다른 GPU 프로세스 종료 (브라우저 하드웨어 가속 등)
3. `OLLAMA_NUM_CTX`를 512로 하향 테스트
4. 모델 재로드: `ollama stop gemma4:e2b && ollama run gemma4:e2b "test"`

---

## 2. Redis 연결 거부

**증상**: `ConnectionRefusedError: localhost:6379`
**대응**:
1. WSL2 상태 확인: `wsl --list --running`
2. Redis 상태 확인: `wsl -e redis-cli ping`
3. Redis 재시작: `wsl -e sudo systemctl restart redis-server`
4. 방화벽 확인: WSL2 네트워크 인터페이스 허용 여부

---

## 3. 거래소 API Rate Limit

**증상**: HTTP 429, `RateLimitExceeded`
**대응**: 자동 지수 백오프 적용 (코드 내장). 빈발 시 API 티어 업그레이드 검토.

---

## 4. GPU 과열 경고

**증상**: 온도 85°C 이상, 성능 저하
**대응**: 자동 쓰로틀링 활성화 (docs/03-AI-INFERENCE.md §8 참조). 노트북 쿨링 패드 사용 권장.

---

## 5. 봇 무한 루프 감지

**증상**: CPU 100%, 로그 폭주
**대응**: watchdog 타이머 (300초 내 정상 heartbeat 없으면 프로세스 재시작)

---

## 6. 시그널 스파이크 이상 감지

**증상**: |Signal| > 0.9 급변, 비정상 매매 연속
**대응**: 리스크 오버라이드 자동 개입. 로그에서 해당 시각 raw:texts 역추적.

---

## 7. Windows 업데이트 후 서비스 깨짐

**증상**: NSSM 서비스 중지됨, 경로 변경
**대응**: `nssm status SentinelBot` 확인 → `nssm edit SentinelBot`으로 경로 수정

---

## 8. 로그 파일 비대화

**증상**: 디스크 사용량 급증
**대응**: loguru 로테이션 설정 (10MB 단위, 7일 보관)
```python
logger.add("logs/sentinel_{time}.log", rotation="10 MB", retention="7 days")
```
