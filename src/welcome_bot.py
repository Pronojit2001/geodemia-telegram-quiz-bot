"""Private DM welcome & auto-approve listener for Telegram Join Requests."""

import html
import logging
import time
import requests

from src.telegram_client import TelegramClient

logger = logging.getLogger(__name__)


def build_welcome_message(first_name: str | None = None) -> str:
    """Build the private welcome message sent to new joiners via DM."""
    greeting = f"Hi <b>{html.escape(first_name)}</b>, welcome" if first_name else "Welcome"
    return (
        f"<b>🎓 {greeting} to Geodemia Exams — Automated GK &amp; Current Affairs!</b>\n\n"
        "Here is what you will get automatically in the group:\n\n"
        "<b>🌍 1. Hourly World Current Affairs (24/7)</b>\n"
        "• Every <b>1 hour</b>, get the latest exam-relevant national &amp; international updates "
        "(Polity, Economy, Science &amp; Tech, Defence, Summits, Awards &amp; Sports) with crisp exam facts.\n\n"
        "<b>📚 2. Twice-Daily GK Quiz Practice (50+ Questions)</b>\n"
        "• <b>Morning:</b> 8:00 AM IST | <b>Evening:</b> 6:00 PM IST\n"
        "• <b>50+ anonymous GK quiz polls</b> per session covering History, Geography, Polity, Economy, Science &amp; Static GK.\n\n"
        "<b>✅ 3. Instant Answer Check</b>\n"
        "• Tap any option anonymously — get a <b>👍</b> and explanation if correct, or immediately see the "
        "<b>correct answer</b> and explanation if wrong.\n\n"
        "📢 <b>Follow our channel:</b> https://t.me/geodemia2024\n"
        "📝 <b>Mock Tests:</b> https://exams.geodemia.com\n"
        "📖 <b>Books:</b> https://books.geodemia.com"
    )


def handle_join_request(
    client: TelegramClient,
    join_request: dict,
    expected_chat_id: str,
) -> bool:
    """DM a new joiner privately while the join request is open, then auto-approve them."""
    chat = join_request.get("chat") or {}
    user = join_request.get("from") or {}
    chat_id = str(chat.get("id", ""))
    user_id = user.get("id")
    dm_chat_id = join_request.get("user_chat_id") or user_id

    if not user_id or chat_id != str(expected_chat_id):
        return False

    # Send DM BEFORE approving: Telegram grants temporary DM permission while the join request is pending.
    try:
        client._post(
            "sendMessage",
            {
                "chat_id": dm_chat_id,
                "text": build_welcome_message(user.get("first_name")),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
        logger.info("Sent private welcome DM to user %s (dm_chat_id=%s)", user_id, dm_chat_id)
    except Exception as exc:
        logger.error("Failed to DM user %s (dm_chat_id=%s): %s", user_id, dm_chat_id, exc)

    client._post(
        "approveChatJoinRequest",
        {"chat_id": chat_id, "user_id": user_id},
    )
    logger.info("Approved join request for user %s in chat %s", user_id, chat_id)
    return True


def run_welcome_listener(bot_token: str, chat_id: str, poll_timeout: int = 30) -> None:
    """Continuously poll Telegram updates for join requests and /start DMs."""
    client = TelegramClient(bot_token=bot_token, chat_id=chat_id, timeout=poll_timeout + 10)
    offset = 0
    logger.info("Listening for join requests on chat %s...", chat_id)

    while True:
        try:
            resp = requests.get(
                f"{client.base_url}/getUpdates",
                params={
                    "offset": offset,
                    "timeout": poll_timeout,
                    "allowed_updates": '["chat_join_request","message"]',
                },
                timeout=poll_timeout + 10,
            )
            resp.raise_for_status()
            data = resp.json()
            for update in data.get("result", []):
                offset = update["update_id"] + 1
                if "chat_join_request" in update:
                    handle_join_request(client, update["chat_join_request"], chat_id)
                elif "message" in update:
                    msg = update["message"]
                    if (
                        msg.get("chat", {}).get("type") == "private"
                        and str(msg.get("text", "")).startswith("/start")
                    ):
                        user = msg.get("from") or {}
                        client._post(
                            "sendMessage",
                            {
                                "chat_id": msg["chat"]["id"],
                                "text": build_welcome_message(user.get("first_name")),
                                "parse_mode": "HTML",
                                "disable_web_page_preview": True,
                            },
                        )
        except Exception as exc:
            logger.warning("Welcome listener error: %s", exc)
            time.sleep(5)
