"""Interactive category-button & subject-search listener for Geodemia Jobs."""

import logging
import time
import requests

from src.config import Config
from src.jobs_digest import format_jobs_messages, generate_jobs_digest
from src.news_fetcher import fetch_recent_headlines
from src.telegram_client import TelegramClient

logger = logging.getLogger(__name__)

CATEGORY_BUTTONS: list[list[tuple[str, str]]] = [
    [("🗺️ GIS & Geospatial", "cat:GIS & Geospatial"), ("📖 Subject-Specific", "cat:Subject-Specific")],
    [("🎓 General Degree", "cat:General Degree"), ("📜 10th/12th/Diploma", "cat:10th/12th/ITI/Diploma")],
    [("📋 SSC", "cat:SSC"), ("🎖️ UPSC", "cat:UPSC"), ("🏦 Banking", "cat:Banking & Insurance")],
    [("🚆 Railway", "cat:Railway (RRB)"), ("🛡️ Defence", "cat:Defence & Police"), ("⚙️ PSU", "cat:PSU & Engineering")],
    [("👩‍🏫 Teaching/NET", "cat:Teaching & Research"), ("🏢 State PSC", "cat:State PSC"), ("🩺 Medical", "cat:Medical & Nursing")],
    [("💻 IT & Software", "cat:IT & Software"), ("🤖 Data & AI", "cat:Data Science & AI"), ("🏗️ Core Engg", "cat:Engineering & Core")],
    [("📊 Finance", "cat:Finance & Accounting"), ("🌱 Freshers", "cat:Freshers & Internships"), ("🏠 Remote", "cat:Remote / WFH")],
]


def build_category_keyboard() -> dict:
    """Build Telegram InlineKeyboardMarkup for all job categories."""
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row]
            for row in CATEGORY_BUTTONS
        ]
    }


def send_category_menu(bot_token: str, chat_id: str) -> dict:
    """Post the interactive clickable Category Menu message to Geodemia Jobs."""
    client = TelegramClient(bot_token=bot_token, chat_id=chat_id)
    text = (
        "<b>📌 Geodemia Jobs — Click Any Category to Find Openings!</b>\n\n"
        "Tap any button below (like <b>GIS &amp; Geospatial</b>, <b>Subject-Specific</b>, "
        "<b>General Degree</b>, <b>SSC</b>, <b>IT &amp; Software</b>) and the bot will fetch "
        "the latest <b>Govt &amp; Private</b> openings for that field.\n\n"
        "💡 <i>You can also type</i> <code>/jobs Geography</code> <i>or any subject!</i>\n\n"
        "📝 <b>Mock Tests:</b> https://exams.geodemia.com\n"
        "📖 <b>Books:</b> https://books.geodemia.com | 📢 <b>Channel:</b> https://t.me/geodemia2024"
    )
    return client._post(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": build_category_keyboard(),
        },
    )


def find_jobs_for_topic(config: Config, topic: str) -> list[str]:
    """Fetch live job feeds and return formatted HTML messages filtered to topic."""
    items = fetch_recent_headlines(config.job_feeds, max_per_feed=25)
    keywords = [w.strip().lower() for w in topic.replace("&", " ").replace("/", " ").split() if len(w.strip()) >= 2]
    matched = [
        item
        for item in items
        if any(kw in f"{item.title} {item.summary}".lower() for kw in keywords)
    ]
    source_items = matched if matched else items[:25]
    postings = generate_jobs_digest(config=config, items=source_items, max_per_category=15)
    filtered = [
        p
        for p in postings
        if topic.lower() in p.subcategory.lower()
        or any(kw in f"{p.title} {p.subcategory} {' '.join(p.details)}".lower() for kw in keywords)
    ]
    return format_jobs_messages(filtered or postings[:5])


def handle_category_click(
    client: TelegramClient,
    config: Config,
    callback_query: dict,
) -> bool:
    """Handle an inline category button click and send matching jobs."""
    data = str(callback_query.get("data", ""))
    if not data.startswith("cat:"):
        return False

    topic = data[4:].strip()
    cb_id = callback_query.get("id")
    if cb_id:
        try:
            client._post(
                "answerCallbackQuery",
                {"callback_query_id": cb_id, "text": f"🔍 Finding {topic} jobs..."},
            )
        except Exception as exc:
            logger.warning("answerCallbackQuery failed: %s", exc)

    messages = find_jobs_for_topic(config, topic)
    if not messages:
        messages = [f"No new <b>{topic}</b> openings found right now. Check back soon!"]

    msg_chat_id = (callback_query.get("message") or {}).get("chat", {}).get("id") or config.jobs_chat_id
    for msg in messages:
        client._post(
            "sendMessage",
            {
                "chat_id": msg_chat_id,
                "text": msg,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
    return True


def run_jobs_bot_listener(config: Config, poll_timeout: int = 30) -> None:
    """Continuously listen for category button clicks and /jobs <subject> queries."""
    client = TelegramClient(
        bot_token=config.telegram_bot_token,
        chat_id=config.jobs_chat_id,
        timeout=poll_timeout + 10,
    )
    offset = 0
    logger.info("Listening for Geodemia Jobs category clicks & /jobs queries...")

    while True:
        try:
            resp = requests.get(
                f"{client.base_url}/getUpdates",
                params={
                    "offset": offset,
                    "timeout": poll_timeout,
                    "allowed_updates": '["callback_query","message"]',
                },
                timeout=poll_timeout + 10,
            )
            resp.raise_for_status()
            for update in resp.json().get("result", []):
                offset = update["update_id"] + 1
                if "callback_query" in update:
                    handle_category_click(client, config, update["callback_query"])
                elif "message" in update:
                    msg = update["message"]
                    text = str(msg.get("text", "")).strip()
                    if text.lower().startswith("/jobs "):
                        topic = text[6:].strip()
                        if topic:
                            results = find_jobs_for_topic(config, topic)
                            for m in (results or [f"No openings found for <b>{topic}</b> right now."]):
                                client._post(
                                    "sendMessage",
                                    {
                                        "chat_id": msg["chat"]["id"],
                                        "text": m,
                                        "parse_mode": "HTML",
                                        "disable_web_page_preview": True,
                                    },
                                )
        except Exception as exc:
            logger.warning("Jobs bot listener error: %s", exc)
            time.sleep(5)
