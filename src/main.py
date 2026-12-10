"""Entry point for the Telegram Exam GK Quiz & Hourly Current Affairs Bot."""

import argparse
import logging
import sys

from src.config import load_config
from src.jobs_bot import run_jobs_bot_listener
from src.jobs_digest import format_jobs_messages, generate_jobs_digest
from src.news_digest import format_digest_messages, generate_exam_news_digest
from src.news_fetcher import SeenNewsStore, fetch_recent_headlines
from src.quiz_generator import generate_daily_quizzes
from src.telegram_client import publish_daily_quizzes, publish_news_digest
from src.welcome_bot import run_welcome_listener


def run_gk_mode() -> int:
    logger = logging.getLogger(__name__)
    config = load_config()

    headlines = []
    if config.current_affairs_count > 0:
        logger.info("Fetching recent headlines from %d RSS feeds...", len(config.rss_feeds))
        headlines = fetch_recent_headlines(config.rss_feeds)
        logger.info("Fetched %d unique headlines.", len(headlines))

    logger.info(
        "Generating %d quizzes (%d Current Affairs, %d GK) using %s...",
        config.total_quiz_count,
        config.current_affairs_count,
        config.gk_count,
        config.ai_provider,
    )
    quizzes = generate_daily_quizzes(config=config, headlines=headlines)
    logger.info("Generated and verified %d quiz polls.", len(quizzes))

    publish_daily_quizzes(
        quizzes=quizzes,
        bot_token=config.telegram_bot_token,
        chat_id=config.telegram_chat_id,
        is_anonymous=config.is_anonymous,
        dry_run=config.dry_run,
        delay_seconds=config.poll_delay_seconds,
    )
    logger.info("GK Quiz run complete!")
    return 0


def run_news_mode() -> int:
    logger = logging.getLogger(__name__)
    config = load_config()
    store = SeenNewsStore(config.news_state_path)

    logger.info("Fetching world news from %d RSS feeds...", len(config.rss_feeds))
    recent = fetch_recent_headlines(
        config.rss_feeds,
        max_age_minutes=config.max_news_age_minutes,
    )
    unseen = [item for item in recent if not store.is_seen(item)]
    logger.info(
        "Found %d recent headlines (%d unseen).",
        len(recent),
        len(unseen),
    )

    if not unseen:
        logger.info("No unseen news headlines this hour.")
        return 0

    briefs = generate_exam_news_digest(config=config, headlines=unseen)
    messages = format_digest_messages(briefs)
    publish_news_digest(
        messages=messages,
        bot_token=config.telegram_bot_token,
        chat_id=config.telegram_chat_id,
        dry_run=config.dry_run,
    )

    if not config.dry_run:
        store.mark_seen(unseen)
        store.save()
    logger.info("Hourly news run complete (%d briefs posted).", len(briefs))
    return 0


def run_jobs_mode() -> int:
    logger = logging.getLogger(__name__)
    config = load_config()
    store = SeenNewsStore(config.jobs_state_path)

    logger.info("Fetching job alerts from %d feeds...", len(config.job_feeds))
    recent = fetch_recent_headlines(
        config.job_feeds,
        max_per_feed=25,
        max_age_minutes=config.max_jobs_age_minutes,
    )
    unseen = [item for item in recent if not store.is_seen(item)]
    logger.info("Found %d recent job items (%d unseen).", len(recent), len(unseen))

    if not unseen:
        logger.info("No unseen job alerts this cycle.")
        return 0

    postings = generate_jobs_digest(config=config, items=unseen)
    messages = format_jobs_messages(postings)
    publish_news_digest(
        messages=messages,
        bot_token=config.telegram_bot_token,
        chat_id=config.jobs_chat_id,
        dry_run=config.dry_run,
    )

    if not config.dry_run:
        store.mark_seen(unseen)
        store.save()
    logger.info("Jobs run complete (%d job alerts posted).", len(postings))
    return 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Telegram GK & Current Affairs Bot")
    parser.add_argument(
        "--mode",
        choices=["gk", "news", "jobs", "jobs_bot", "welcome"],
        default="gk",
        help="gk: 50+ GK polls; news: hourly news; jobs: 2h job alerts; jobs_bot: interactive category buttons; welcome: DM new joiners",
    )
    args = parser.parse_args()

    if args.mode == "news":
        return run_news_mode()
    if args.mode == "jobs":
        return run_jobs_mode()
    if args.mode == "jobs_bot":
        run_jobs_bot_listener(load_config())
        return 0
    if args.mode == "welcome":
        config = load_config()
        run_welcome_listener(config.telegram_bot_token, config.telegram_chat_id)
        return 0
    return run_gk_mode()


if __name__ == "__main__":
    sys.exit(main())
