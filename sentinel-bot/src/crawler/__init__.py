"""크롤러 워커 모듈 — 모든 데이터 소스 크롤러를 re-export한다."""

from src.crawler.base import BaseCrawler, CrawledText, preprocess_text
from src.crawler.cryptopanic import CryptoPanicCrawler
from src.crawler.reddit import RedditCrawler
from src.crawler.telegram import TelegramCrawler
from src.crawler.twitter import TwitterCrawler
from src.crawler.whale_alert import WhaleAlertCrawler

__all__: list[str] = [
    "BaseCrawler",
    "CrawledText",
    "preprocess_text",
    "CryptoPanicCrawler",
    "RedditCrawler",
    "TelegramCrawler",
    "TwitterCrawler",
    "WhaleAlertCrawler",
]
