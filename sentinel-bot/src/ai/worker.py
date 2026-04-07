"""AI Inference Worker — Ollama gemma4:e2b 감성 분석 워커.

docs/03-AI-INFERENCE.md 전체 명세를 구현한다.
- Redis Stream 'raw:texts'에서 배치 수집 (최대 5건 / 10초)
- 순차 추론 (병렬 금지, agents.md §6)
- JSON 검증 후 'scored:texts'로 발행
- 에러 핸들링: 재시도, 스킵, 모델 재로드 (docs/03 §7)
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import ClassVar

import ollama
import redis.asyncio as aioredis
from loguru import logger
from pydantic import ValidationError

from src.ai.prompts import SENTIMENT_SYSTEM_PROMPT, build_user_prompt
from src.ai.schema import SentimentResult, clamp_confidence, clamp_score

# ---------------------------------------------------------------------------
# 상수 (agents.md §5.1 — 매직 넘버 금지)
# ---------------------------------------------------------------------------
_STREAM_IN: str = "raw:texts"
_STREAM_OUT: str = "scored:texts"
_CONSUMER_GROUP: str = "ai_workers"
_CONSUMER_NAME: str = "ai_worker_0"

# 배치 설정 (docs/03 §6)
_BATCH_MAX_SIZE: int = 5
_BATCH_TIMEOUT_SEC: float = 10.0

# 추론 설정 (docs/03 §6, agents.md §6)
_INFERENCE_TIMEOUT_SEC: int = 10
_INFERENCE_COOLDOWN_SEC: float = 0.2
_JSON_RETRY_COOLDOWN_SEC: float = 0.5

# 에러 핸들링 (docs/03 §7)
_OLLAMA_RECONNECT_MAX: int = 10
_OLLAMA_RECONNECT_DELAY_SEC: float = 5.0
_INFERENCE_MAX_RETRIES: int = 2
_JSON_PARSE_RETRIES: int = 1
_CONSECUTIVE_FAIL_THRESHOLD: int = 5
_MODEL_RELOAD_COOLDOWN_SEC: float = 15.0


class AIWorker:
    """Ollama gemma4:e2b를 사용한 감성 분석 워커.

    Args:
        redis: 공유 Redis 비동기 연결.
        model: Ollama 모델 이름.
        base_url: Ollama 서버 URL.
        timeout_sec: 추론 타임아웃(초).
        max_context_tokens: 최대 컨텍스트 토큰.
        max_output_tokens: 최대 출력 토큰.
        temperature: 샘플링 온도.
    """

    VERSION: ClassVar[str] = "0.2.0"

    def __init__(
        self,
        redis: aioredis.Redis,
        model: str,
        base_url: str,
        timeout_sec: int = _INFERENCE_TIMEOUT_SEC,
        max_context_tokens: int = 1024,
        max_output_tokens: int = 80,
        temperature: float = 0.0,
    ) -> None:
        self._redis = redis
        self._model = model
        self._base_url = base_url
        self._timeout_sec = timeout_sec
        self._max_ctx = max_context_tokens
        self._max_output = max_output_tokens
        self._temperature = temperature
        self._client: ollama.AsyncClient | None = None
        self._running: bool = False
        self._consecutive_failures: int = 0

    # ------------------------------------------------------------------
    # 라이프사이클
    # ------------------------------------------------------------------
    async def run(self) -> None:
        """워커 메인 루프: 배치 수집 → 순차 추론 → 발행.

        절대 크래시하지 않는다 (agents.md §5.3).
        """
        self._running = True
        await self._ensure_consumer_group()
        self._client = ollama.AsyncClient(host=self._base_url)

        logger.info("AI Worker started (model={})", self._model)

        while self._running:
            try:
                batch = await self._collect_batch()
                if not batch:
                    continue
                await self._process_batch(batch)
            except Exception as exc:
                logger.error("AI Worker main loop error: {}", exc)
                await asyncio.sleep(_OLLAMA_RECONNECT_DELAY_SEC)

    def stop(self) -> None:
        """워커를 안전하게 종료시킨다."""
        self._running = False
        logger.info("AI Worker stop requested")

    # ------------------------------------------------------------------
    # Redis Consumer Group 초기화
    # ------------------------------------------------------------------
    async def _ensure_consumer_group(self) -> None:
        """Redis consumer group이 없으면 생성한다."""
        try:
            await self._redis.xgroup_create(
                _STREAM_IN,
                _CONSUMER_GROUP,
                id="0",
                mkstream=True,
            )
            logger.info("Created consumer group '{}'", _CONSUMER_GROUP)
        except aioredis.ResponseError as exc:
            if "BUSYGROUP" in str(exc):
                logger.debug("Consumer group '{}' already exists", _CONSUMER_GROUP)
            else:
                raise

    # ------------------------------------------------------------------
    # 배치 수집 (docs/03 §6)
    # ------------------------------------------------------------------
    async def _collect_batch(
        self,
    ) -> list[tuple[str, dict[str, str]]]:
        """raw:texts에서 최대 5건 또는 10초 경과 시 배치를 반환한다.

        Returns:
            (message_id, fields) 튜플 리스트.
        """
        batch: list[tuple[str, dict[str, str]]] = []
        deadline = time.monotonic() + _BATCH_TIMEOUT_SEC

        while len(batch) < _BATCH_MAX_SIZE and self._running:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            # block 시간은 남은 시간(ms) 또는 최대 1초
            block_ms = int(min(remaining, 1.0) * 1000)

            results = await self._redis.xreadgroup(
                groupname=_CONSUMER_GROUP,
                consumername=_CONSUMER_NAME,
                streams={_STREAM_IN: ">"},
                count=_BATCH_MAX_SIZE - len(batch),
                block=block_ms,
            )

            if not results:
                continue

            for _stream_name, messages in results:
                for msg_id, fields in messages:
                    decoded = {
                        k.decode() if isinstance(k, bytes) else k:
                        v.decode() if isinstance(v, bytes) else v
                        for k, v in fields.items()
                    }
                    batch.append((msg_id, decoded))

        return batch

    # ------------------------------------------------------------------
    # 배치 처리 — 순차 추론 (병렬 금지)
    # ------------------------------------------------------------------
    async def _process_batch(
        self,
        batch: list[tuple[str, dict[str, str]]],
    ) -> None:
        """배치 내 각 항목을 순차적으로 추론·발행한다.

        Args:
            batch: (message_id, fields) 튜플 리스트.
        """
        for msg_id, fields in batch:
            text = fields.get("text", "")
            source = fields.get("source", "unknown")
            author = fields.get("author", "unknown")

            if not text.strip():
                await self._ack(msg_id)
                continue

            result = await self._infer_with_retry(text)
            if result is not None:
                await self._publish_score(result, fields)
                self._consecutive_failures = 0
            else:
                self._consecutive_failures += 1
                logger.warning(
                    "Inference failed for msg={} (consecutive={})",
                    msg_id,
                    self._consecutive_failures,
                )

            await self._ack(msg_id)

            # 연속 실패 시 모델 재로드 (docs/03 §7)
            if self._consecutive_failures >= _CONSECUTIVE_FAIL_THRESHOLD:
                await self._reload_model()
                self._consecutive_failures = 0

            # 건 사이 쿨다운 (docs/03 §6)
            await asyncio.sleep(_INFERENCE_COOLDOWN_SEC)

    # ------------------------------------------------------------------
    # Ollama 추론
    # ------------------------------------------------------------------
    async def _infer_with_retry(self, text: str) -> SentimentResult | None:
        """추론 + JSON 파싱을 재시도 로직과 함께 실행한다.

        Args:
            text: 전처리된 텍스트.

        Returns:
            검증된 SentimentResult 또는 None (실패 시).
        """
        for attempt in range(_INFERENCE_MAX_RETRIES + 1):
            raw_json = await self._call_ollama(text)
            if raw_json is None:
                continue

            result = self._parse_and_validate(raw_json)
            if result is not None:
                return result

            # JSON 파싱 실패 → 재시도 (docs/03 §7)
            if attempt < _JSON_PARSE_RETRIES:
                logger.debug("JSON parse failed, retrying (attempt {})", attempt + 1)
                await asyncio.sleep(_JSON_RETRY_COOLDOWN_SEC)

        return None

    async def _call_ollama(self, text: str) -> str | None:
        """Ollama에 감성 분석 요청을 보낸다.

        Args:
            text: 분석할 텍스트.

        Returns:
            Ollama 응답 텍스트 또는 None (타임아웃/에러).
        """
        if self._client is None:
            return None

        user_prompt = build_user_prompt(text)

        try:
            response = await asyncio.wait_for(
                self._client.chat(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": SENTIMENT_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    format="json",
                    options={
                        "temperature": self._temperature,
                        "num_ctx": self._max_ctx,
                        "num_predict": self._max_output,
                        "top_p": 0.1,
                    },
                ),
                timeout=self._timeout_sec,
            )
            content: str = response.get("message", {}).get("content", "")
            return content if content else None

        except asyncio.TimeoutError:
            logger.warning("Ollama inference timeout ({}s)", self._timeout_sec)
            return None
        except ollama.ResponseError as exc:
            logger.error("Ollama response error: {}", exc)
            return None
        except ConnectionError as exc:
            logger.error("Ollama connection error: {}", exc)
            return None

    # ------------------------------------------------------------------
    # JSON 파싱 & 검증 (docs/03 §5)
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_and_validate(raw: str) -> SentimentResult | None:
        """Ollama 응답을 JSON 파싱 후 Pydantic으로 검증한다.

        값 범위 초과 시 클램핑을 적용한다 (docs/03 §5.2).

        Args:
            raw: Ollama가 반환한 JSON 문자열.

        Returns:
            검증된 SentimentResult 또는 None.
        """
        try:
            data: dict[str, object] = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("JSON parse error: {}", raw[:120])
            return None

        # 값 범위 클램핑
        if "score" in data and isinstance(data["score"], (int, float)):
            data["score"] = clamp_score(float(data["score"]))
        if "confidence" in data and isinstance(data["confidence"], (int, float)):
            data["confidence"] = clamp_confidence(float(data["confidence"]))

        try:
            return SentimentResult(**data)
        except ValidationError as exc:
            logger.warning("Schema validation failed: {}", exc)
            return None

    # ------------------------------------------------------------------
    # Redis 발행 & ACK
    # ------------------------------------------------------------------
    async def _publish_score(
        self,
        result: SentimentResult,
        original_fields: dict[str, str],
    ) -> None:
        """검증된 감성 스코어를 scored:texts에 발행한다.

        Args:
            result: 검증된 SentimentResult.
            original_fields: 원본 크롤링 메시지 필드.
        """
        payload: dict[str, str] = {
            "source": original_fields.get("source", "unknown"),
            "author": original_fields.get("author", "unknown"),
            "text": original_fields.get("text", ""),
            "url": original_fields.get("url", ""),
            "crawled_at": original_fields.get("crawled_at", ""),
            "score": str(result.score),
            "confidence": str(result.confidence),
            "label": result.label,
            "asset": result.asset,
            "reason": result.reason,
        }
        await self._redis.xadd(_STREAM_OUT, payload)
        logger.debug(
            "Published score: asset={} label={} score={}",
            result.asset,
            result.label,
            result.score,
        )

    async def _ack(self, msg_id: str | bytes) -> None:
        """처리 완료된 메시지를 ACK한다.

        Args:
            msg_id: Redis Stream 메시지 ID.
        """
        await self._redis.xack(_STREAM_IN, _CONSUMER_GROUP, msg_id)

    # ------------------------------------------------------------------
    # 모델 재로드 (docs/03 §7.1)
    # ------------------------------------------------------------------
    async def _reload_model(self) -> None:
        """연속 에러 시 모델을 언로드 후 재로드한다."""
        if self._client is None:
            return

        logger.warning("Reloading model '{}' due to consecutive failures", self._model)

        try:
            # 1) 모델 언로드 (VRAM 해제)
            await self._client.generate(
                model=self._model,
                prompt="",
                keep_alive=0,
            )
            await asyncio.sleep(3.0)

            # 2) 모델 재로드 + 워밍업
            await self._client.generate(
                model=self._model,
                prompt="hello",
                keep_alive="24h",
            )
            await asyncio.sleep(1.0)
            logger.info("Model '{}' reloaded successfully", self._model)

        except Exception as exc:
            logger.error("Model reload failed: {}", exc)
            await asyncio.sleep(_MODEL_RELOAD_COOLDOWN_SEC)
