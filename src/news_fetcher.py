"""Fetch, filter, and deduplicate recent world news headlines from RSS feeds."""

import calendar
from dataclasses import dataclass
import hashlib
import json
import logging
from pathlib import Path
import time
import feedparser
import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NewsItem:
    title: str
    summary: str
    source: str
    link: str = ""
    published_ts: float | None = None

    @property
    def fingerprint(self) -> str:
        key = self.title.strip().lower()
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


class SeenNewsStore:
    """Persists fingerprints of already-posted news items to avoid hourly duplicates."""

    def __init__(self, path: str | Path, retention_days: int = 7) -> None:
        self.path = Path(path)
        self.retention_seconds = retention_days * 86400
        self._seen: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._seen = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                now = time.time()
                self._seen = {
                    str(k): float(v)
                    for k, v in data.items()
                    if (now - float(v)) <= self.retention_seconds
                }
        except Exception as exc:
            logger.warning("Could not load seen-news state %s: %s", self.path, exc)
            self._seen = {}

    def is_seen(self, item: NewsItem) -> bool:
        return item.fingerprint in self._seen

    def mark_seen(self, items: list[NewsItem]) -> None:
        now = time.time()
        for item in items:
            self._seen[item.fingerprint] = now

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._seen, indent=2), encoding="utf-8")


def _extract_published_ts(entry: object) -> float | None:
    parsed_time = getattr(entry, "published_parsed", None) or getattr(
        entry, "updated_parsed", None
    )
    if parsed_time is None:
        return None
    try:
        return float(calendar.timegm(parsed_time))
    except Exception:
        return None


def fetch_recent_headlines(
    feed_urls: tuple[str, ...],
    max_per_feed: int = 10,
    timeout: int = 12,
    max_age_minutes: int | None = None,
    now_ts: float | None = None,
) -> list[NewsItem]:
    """Fetch and deduplicate recent headlines across configured RSS feeds."""
    items_by_feed: list[list[NewsItem]] = []
    seen_titles: set[str] = set()
    current_ts = now_ts if now_ts is not None else time.time()
    max_age_sec = max_age_minutes * 60 if max_age_minutes is not None else None

    headers = {"User-Agent": "TelegramGKQuizBot/1.0"}

    for url in feed_urls:
        try:
            response = requests.get(url, headers=headers, timeout=timeout)
            response.raise_for_status()
            parsed = feedparser.parse(response.content)
        except Exception as exc:
            logger.warning("Failed to fetch RSS feed %s: %s", url, exc)
            continue

        source_title = getattr(parsed.feed, "title", url)
        feed_items: list[NewsItem] = []
        for entry in parsed.entries:
            title = (getattr(entry, "title", "") or "").strip()
            if not title:
                continue

            pub_ts = _extract_published_ts(entry)
            if max_age_sec is not None and pub_ts is not None:
                if (current_ts - pub_ts) > max_age_sec:
                    continue

            normalized = title.lower()
            if normalized in seen_titles:
                continue
            seen_titles.add(normalized)

            summary = (getattr(entry, "summary", "") or "").strip()
            if len(summary) > 450:
                summary = summary[:447].rstrip() + "..."

            link = (getattr(entry, "link", "") or "").strip()
            feed_items.append(
                NewsItem(
                    title=title,
                    summary=summary,
                    source=source_title,
                    link=link,
                    published_ts=pub_ts,
                )
            )
            if len(feed_items) >= max_per_feed:
                break

        if feed_items:
            items_by_feed.append(feed_items)

    # Interleave across feeds so all topics (World, Sports, Sci-Tech, Economy) are represented
    items: list[NewsItem] = []
    max_len = max((len(f) for f in items_by_feed), default=0)
    for idx in range(max_len):
        for feed_items in items_by_feed:
            if idx < len(feed_items):
                items.append(feed_items[idx])

    return items
