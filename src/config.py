"""Configuration loader for Telegram GK & Current Affairs Quiz Bot."""

from dataclasses import dataclass
import os
from dotenv import load_dotenv


DEFAULT_RSS_FEEDS = [
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://www.aljazeera.com/xml/rss/all.xml",
    "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
    "https://www.thehindu.com/news/national/feeder/default.rss",
    "https://www.thehindu.com/news/international/feeder/default.rss",
    "https://www.thehindu.com/business/Economy/feeder/default.rss",
    "https://www.thehindu.com/sci-tech/science/feeder/default.rss",
    "https://www.thehindu.com/sport/feeder/default.rss",
]

DEFAULT_JOB_FEEDS = [
    "https://www.freejobalert.com/feed/",
    "https://news.google.com/rss/search?q=SSC+OR+UPSC+OR+IBPS+OR+SBI+OR+RBI+recruitment+2026&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=Railway+RRB+OR+Defence+OR+PSU+OR+ISRO+OR+DRDO+recruitment+2026&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=State+PSC+OR+Teaching+OR+Police+OR+Medical+govt+jobs+India+2026&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=India+hiring+software+OR+IT+OR+fresher+OR+engineering+jobs+careers&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=India+hiring+finance+OR+marketing+OR+healthcare+OR+operations+jobs&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=GIS+OR+%22Geographic+Information+System%22+OR+Geospatial+OR+%22Remote+Sensing%22+jobs+India&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=(site:in.linkedin.com/jobs+OR+site:naukri.com+OR+site:in.indeed.com)+(%22GIS%22+OR+%22Geospatial%22+OR+%22Remote+Sensing%22+OR+%22Geographic+Information+System%22)&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=(GIS+Analyst+OR+GIS+Engineer+OR+GIS+Developer+OR+Geospatial+OR+QGIS+OR+ArcGIS)+hiring+India&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=India+jobs+graduate+OR+12th+pass+OR+diploma+OR+research+fellow+recruitment+2026&hl=en-IN&gl=IN&ceid=IN:en",
    "https://news.google.com/rss/search?q=(site:in.linkedin.com/jobs+OR+site:naukri.com+OR+site:in.indeed.com)+(%22BPO%22+OR+%22Customer+Support%22+OR+%22Sales%22+OR+%22Business+Development%22+OR+%22Telecaller%22+OR+%22Back+Office%22)&hl=en-IN&gl=IN&ceid=IN:en",
]


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    telegram_bot_token: str
    telegram_chat_id: str
    gemini_api_key: str | None
    openai_api_key: str | None
    gemini_model: str
    openai_model: str
    current_affairs_count: int
    gk_count: int
    is_anonymous: bool
    dry_run: bool
    rss_feeds: tuple[str, ...]
    news_state_path: str
    max_news_age_minutes: int
    poll_delay_seconds: float
    jobs_chat_id: str = ""
    jobs_state_path: str = "data/seen_jobs.json"
    max_jobs_age_minutes: int = 240
    job_feeds: tuple[str, ...] = tuple(DEFAULT_JOB_FEEDS)

    @property
    def total_quiz_count(self) -> int:
        return self.current_affairs_count + self.gk_count

    @property
    def ai_provider(self) -> str:
        if self.gemini_api_key:
            return "gemini"
        if self.openai_api_key:
            return "openai"
        raise ValueError("Missing AI API key: set GEMINI_API_KEY or OPENAI_API_KEY.")


def load_config() -> Config:
    """Load and validate configuration from environment variables."""
    load_dotenv()

    dry_run = _parse_bool(os.getenv("DRY_RUN"), default=False)
    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not dry_run and (not telegram_bot_token or not telegram_chat_id):
        raise ValueError(
            "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required when DRY_RUN is false."
        )

    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip() or None
    openai_api_key = os.getenv("OPENAI_API_KEY", "").strip() or None

    if not gemini_api_key and not openai_api_key:
        raise ValueError("Set at least one AI key: GEMINI_API_KEY or OPENAI_API_KEY.")

    ca_count = int(os.getenv("CURRENT_AFFAIRS_COUNT", "0"))
    gk_count = int(os.getenv("GK_COUNT", "50"))
    if ca_count < 0 or gk_count < 0 or (ca_count + gk_count) == 0:
        raise ValueError("CURRENT_AFFAIRS_COUNT + GK_COUNT must be at least 1.")

    custom_feeds = os.getenv("RSS_FEEDS", "").strip()
    feeds = (
        tuple(f.strip() for f in custom_feeds.split(",") if f.strip())
        if custom_feeds
        else tuple(DEFAULT_RSS_FEEDS)
    )

    return Config(
        telegram_bot_token=telegram_bot_token,
        telegram_chat_id=telegram_chat_id,
        gemini_api_key=gemini_api_key,
        openai_api_key=openai_api_key,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
        current_affairs_count=ca_count,
        gk_count=gk_count,
        is_anonymous=_parse_bool(os.getenv("IS_ANONYMOUS"), default=True),
        dry_run=dry_run,
        rss_feeds=feeds,
        news_state_path=os.getenv("NEWS_STATE_PATH", "data/seen_news.json").strip(),
        max_news_age_minutes=int(os.getenv("MAX_NEWS_AGE_MINUTES", "90")),
        poll_delay_seconds=float(os.getenv("POLL_DELAY_SECONDS", "3.2")),
        jobs_chat_id=os.getenv("TELEGRAM_JOBS_CHAT_ID", "").strip() or telegram_chat_id,
        jobs_state_path=os.getenv("JOBS_STATE_PATH", "data/seen_jobs.json").strip(),
        max_jobs_age_minutes=int(os.getenv("MAX_JOBS_AGE_MINUTES", "240")),
        job_feeds=tuple(DEFAULT_JOB_FEEDS),
    )
