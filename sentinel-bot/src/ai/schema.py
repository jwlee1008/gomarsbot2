"""감성 분석 결과 스키마 — docs/03-AI-INFERENCE.md §5 정의.

Ollama JSON 출력을 Pydantic 모델로 검증한다.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# 유효 레이블 집합
# ---------------------------------------------------------------------------
_VALID_LABELS: frozenset[str] = frozenset({"bearish", "neutral", "bullish"})
_REASON_MAX_WORDS: int = 8
_REASON_HARD_LIMIT: int = 12  # 8 + 여유 4


class SentimentResult(BaseModel):
    """Ollama 감성 분석 JSON 출력 스키마.

    Attributes:
        score: -1.0(극단 약세) ~ +1.0(극단 강세).
        confidence: 0.0 ~ 1.0 확신도.
        label: "bearish", "neutral", "bullish" 중 하나.
        asset: 주요 티커 (예: "BTC") 또는 "GENERAL".
        reason: 8단어 이내 영어 요약.
    """

    score: float = Field(ge=-1.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    label: str
    asset: str
    reason: str

    @field_validator("label")
    @classmethod
    def validate_label(cls, v: str) -> str:
        """label이 허용된 값인지 검증한다."""
        if v not in _VALID_LABELS:
            raise ValueError(f"Invalid label: {v}")
        return v

    @field_validator("reason")
    @classmethod
    def validate_reason_length(cls, v: str) -> str:
        """reason을 최대 8단어로 트렁케이션한다."""
        words = v.split()
        if len(words) > _REASON_HARD_LIMIT:
            return " ".join(words[:_REASON_MAX_WORDS])
        return v


def clamp_score(score: float) -> float:
    """score 값을 [-1.0, 1.0] 범위로 클램핑한다.

    Args:
        score: 원본 스코어.

    Returns:
        클램핑된 스코어.
    """
    return max(-1.0, min(1.0, score))


def clamp_confidence(confidence: float) -> float:
    """confidence 값을 [0.0, 1.0] 범위로 클램핑한다.

    Args:
        confidence: 원본 확신도.

    Returns:
        클램핑된 확신도.
    """
    return max(0.0, min(1.0, confidence))
