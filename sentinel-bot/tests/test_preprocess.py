"""텍스트 전처리 단위 테스트 — src/crawler/base.py preprocess_text."""

from __future__ import annotations

from src.crawler.base import preprocess_text


class TestPreprocessText:
    """preprocess_text 함수 테스트."""

    def test_url_removal(self) -> None:
        """URL이 제거되는지 확인한다."""
        raw = "Check this out https://example.com and http://foo.bar"
        result = preprocess_text(raw)
        assert "https://" not in result
        assert "http://" not in result

    def test_emoji_conversion(self) -> None:
        """이모지가 텍스트로 변환되는지 확인한다."""
        raw = "BTC to the moon \U0001f680"
        result = preprocess_text(raw)
        assert "rocket" in result
        assert "\U0001f680" not in result

    def test_chart_down_emoji(self) -> None:
        """📉 이모지가 chart_down으로 변환되는지 확인한다."""
        raw = "Market crash \U0001f4c9"
        result = preprocess_text(raw)
        assert "chart_down" in result

    def test_truncation_at_500(self) -> None:
        """500자 초과 시 트렁케이션되는지 확인한다."""
        raw = "A" * 600
        result = preprocess_text(raw)
        assert len(result) == 500

    def test_whitespace_normalization(self) -> None:
        """연속 공백이 하나로 합쳐지는지 확인한다."""
        raw = "hello    world   foo"
        result = preprocess_text(raw)
        assert result == "hello world foo"

    def test_empty_input(self) -> None:
        """빈 문자열 입력 시 빈 문자열을 반환하는지 확인한다."""
        assert preprocess_text("") == ""
        assert preprocess_text("   ") == ""

    def test_url_only_input(self) -> None:
        """URL만 있는 입력 시 빈 결과를 반환하는지 확인한다."""
        raw = "https://example.com"
        result = preprocess_text(raw)
        assert result.strip() == ""

    def test_combined_pipeline(self) -> None:
        """URL 제거 + 이모지 변환이 동시에 동작하는지 확인한다."""
        raw = "BTC 🚀 breaking out https://t.co/abc 📈"
        result = preprocess_text(raw)
        assert "rocket" in result
        assert "chart_up" in result
        assert "https://" not in result
