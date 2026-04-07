# 06. 윈도우 배포 가이드 (Deployment)

> **최종 수정일:** 2026-04-05

---

## 1. Python venv 세팅

```powershell
cd C:\Users\%USERNAME%\sentinel-bot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## 2. WSL2 Ubuntu Redis 설치

```bash
# WSL2 Ubuntu 터미널에서:
sudo apt update && sudo apt install -y redis-server
sudo sed -i 's/^bind .*/bind 0.0.0.0/' /etc/redis/redis.conf
sudo sed -i 's/^protected-mode yes/protected-mode no/' /etc/redis/redis.conf
sudo systemctl enable redis-server
sudo systemctl start redis-server
```

Windows에서 연결 확인: `redis-cli -h localhost -p 6379 ping`

---

## 3. Ollama 설치 및 모델 다운로드

```powershell
# https://ollama.com/download/windows 에서 설치
ollama pull gemma4:e2b
# 환경 변수 세팅은 docs/03-AI-INFERENCE.md 참조
```

---

## 4. TA-Lib Windows 빌드

```powershell
# 사전 빌드 바이너리 사용 권장:
# https://github.com/cgohlke/talib-build/releases
pip install TA_Lib-<version>-cp311-cp311-win_amd64.whl
```

---

## 5. NSSM 서비스 등록

<!-- TODO: install_services.bat 작성 후 여기에 문서화 -->

---

## 6. .env 설정 가이드

```env
# .env.example
BINANCE_API_KEY=your_key
BINANCE_API_SECRET=your_secret
TWITTER_BEARER_TOKEN=your_token
TELEGRAM_API_ID=your_id
TELEGRAM_API_HASH=your_hash
REDDIT_CLIENT_ID=your_id
REDDIT_CLIENT_SECRET=your_secret
CRYPTOPANIC_API_KEY=your_key
REDIS_URL=redis://localhost:6379/0
OLLAMA_BASE_URL=http://localhost:11434
```

---

## 7. Git 동기화 워크플로우 (맥 → 윈도우)

```
[맥북: 코드 작성] → git push origin main
[윈도우: 코드 실행] → git pull origin main → .\.venv\Scripts\python main.py
```

---

## 8. 첫 실행 체크리스트

- [ ] Python 3.11+ 설치 확인
- [ ] venv 생성 및 의존성 설치
- [ ] WSL2 Redis 기동 확인 (`redis-cli ping`)
- [ ] Ollama 기동 및 gemma4:e2b 로드 확인
- [ ] .env 파일 작성 (API 키 입력)
- [ ] TA-Lib 설치 확인
- [ ] `python src/main.py` 실행 → 각 워커 기동 로그 확인
- [ ] 대시보드 접속 확인 (`http://localhost:8000`)
