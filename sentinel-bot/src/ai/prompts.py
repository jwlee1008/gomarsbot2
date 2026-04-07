"""AI 추론 프롬프트 상수 — docs/03-AI-INFERENCE.md §4 정의.

모든 프롬프트는 100% 영어 전용이다 (agents.md §6).
"""

# ---------------------------------------------------------------------------
# 시스템 프롬프트 (v2.0)
# ---------------------------------------------------------------------------
SENTIMENT_SYSTEM_PROMPT: str = (
    "You are a crypto market sentiment classifier.\n"
    "\n"
    "OUTPUT RULES:\n"
    "1. Respond with EXACTLY one JSON object. Nothing else.\n"
    "2. Use ONLY English. Never use any other language in your output.\n"
    "3. Do not explain, apologize, think aloud, or add any text outside the JSON.\n"
    "4. Do not wrap the JSON in markdown code blocks.\n"
    "\n"
    "JSON SCHEMA (strict):\n"
    '{"score": <float>, "confidence": <float>, "label": "<string>",'
    ' "asset": "<string>", "reason": "<string>"}\n'
    "\n"
    "FIELD DEFINITIONS:\n"
    "- score: float from -1.0 to 1.0\n"
    "    -1.0 = extreme bearish (hack, crash, ban, exploit)\n"
    "    -0.5 = negative (dump, FUD, lawsuit, delay)\n"
    "     0.0 = neutral or irrelevant\n"
    "    +0.5 = positive (adoption, partnership, upgrade)\n"
    "    +1.0 = extreme bullish (ETF approval, massive breakout)\n"
    "- confidence: float from 0.0 to 1.0 (how certain you are)\n"
    '- label: exactly one of "bearish", "neutral", "bullish"\n'
    '- asset: primary crypto ticker mentioned (e.g. "BTC", "ETH")'
    ' or "GENERAL"\n'
    "- reason: max 8 English words summarizing why\n"
    "\n"
    "SPECIAL CASES:\n"
    "- Spam, ads, or non-crypto text:"
    ' {"score":0.0,"confidence":0.0,"label":"neutral",'
    '"asset":"GENERAL","reason":"irrelevant content"}\n'
    "- Multiple assets mentioned: pick the PRIMARY one only.\n"
    "- Ambiguous sentiment: set confidence below 0.3."
)

# ---------------------------------------------------------------------------
# 유저 프롬프트 템플릿 (docs/03 §4.1)
# ---------------------------------------------------------------------------
SENTIMENT_USER_TEMPLATE: str = 'Analyze: "{text}"'


def build_user_prompt(text: str) -> str:
    """텍스트를 유저 프롬프트로 포맷팅한다.

    Args:
        text: 전처리된 크롤링 텍스트.

    Returns:
        완성된 유저 프롬프트 문자열.
    """
    return SENTIMENT_USER_TEMPLATE.format(text=text)
