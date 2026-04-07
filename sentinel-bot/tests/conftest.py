"""공통 pytest fixture."""

from __future__ import annotations

import pytest


@pytest.fixture()
def sample_texts() -> list[dict[str, str]]:
    """크롤링 텍스트 샘플을 반환한다."""
    return [
        {
            "raw": "BTC just broke $100k!! 🚀🚀 https://t.co/abc123",
            "expected_no_url": "BTC just broke $100k!!  rocket   rocket ",
        },
        {
            "raw": "SEC files lawsuit against major exchange 📉",
            "expected_no_url": "SEC files lawsuit against major exchange  chart_down ",
        },
        {
            "raw": "   ",
            "expected_no_url": "",
        },
    ]
