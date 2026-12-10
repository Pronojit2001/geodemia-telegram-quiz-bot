"""Telegram Bot API client for posting daily Quiz Polls."""

from datetime import date
import logging
import time
import requests

from src.quiz_generator import MAX_QUESTION_LEN, QuizQuestion, _truncate

logger = logging.getLogger(__name__)


class TelegramClient:
    """Posts daily intro messages and native Quiz Polls to a Telegram chat or channel."""

    def __init__(self, bot_token: str, chat_id: str, timeout: int = 20) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout = timeout
        self.base_url = f"https://api.telegram.org/bot{bot_token}"
        self.session = requests.Session()

    def _post(self, method: str, payload: dict, max_retries: int = 5) -> dict:
        url = f"{self.base_url}/{method}"
        last_exc: Exception | None = None
        for attempt in range(1, max_retries + 1):
            try:
                resp = self.session.post(url, json=payload, timeout=self.timeout)
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < max_retries:
                    delay = min(2**attempt, 16)
                    logger.warning(
                        "Telegram connection error on %s (%s); retrying in %ds (attempt %d/%d)",
                        method,
                        exc,
                        delay,
                        attempt,
                        max_retries,
                    )
                    time.sleep(delay)
                    continue
                raise

            if resp.status_code == 429:
                retry_after = 5
                try:
                    retry_after = int(resp.json().get("parameters", {}).get("retry_after", 5))
                except Exception:
                    pass
                logger.warning("Telegram rate limit hit; sleeping %ss (attempt %s)", retry_after, attempt)
                time.sleep(retry_after + 1)
                continue

            if resp.status_code in {500, 502, 503, 504} and attempt < max_retries:
                delay = min(2**attempt, 16)
                logger.warning(
                    "Telegram returned HTTP %d on %s; retrying in %ds (attempt %d/%d)",
                    resp.status_code,
                    method,
                    delay,
                    attempt,
                    max_retries,
                )
                time.sleep(delay)
                continue

            data = resp.json()
            if not resp.ok or not data.get("ok"):
                raise RuntimeError(
                    f"Telegram API error on {method} (HTTP {resp.status_code}): {data}"
                )
            return data

        raise RuntimeError(f"Telegram API {method} failed after {max_retries} retries: {last_exc}")

    def send_html_message(self, text: str) -> dict:
        """Send an HTML-formatted message to the Telegram chat."""
        return self._post(
            "sendMessage",
            {
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )

    def pin_message(self, message_id: int, disable_notification: bool = True) -> dict:
        """Pin a message in the Telegram chat."""
        return self._post(
            "pinChatMessage",
            {
                "chat_id": self.chat_id,
                "message_id": message_id,
                "disable_notification": disable_notification,
            },
        )

    def send_daily_header(self, total_questions: int, today: date | None = None) -> dict:
        """Send a daily header message before the quiz polls."""
        today_str = (today or date.today()).strftime("%d %B %Y")
        text = (
            f"<b>📚 GK Exam Practice Quiz — {today_str}</b>\n\n"
            f"Today's set: <b>{total_questions} anonymous quiz questions</b>.\n"
            "Tap an option to get instant feedback (👍 if right, or see the correct answer if wrong).\n\n"
            "📢 <b>Follow our channel:</b> https://t.me/geodemia2024\n"
            "📝 <b>Mock Tests:</b> https://exams.geodemia.com\n"
            "📖 <b>Books:</b> https://books.geodemia.com"
        )
        return self.send_html_message(text)

    def send_quiz_poll(
        self,
        quiz: QuizQuestion,
        number: int,
        is_anonymous: bool = True,
    ) -> dict:
        """Send a single Telegram native Quiz Poll."""
        question_text = _truncate(
            f"Q{number}. [{quiz.category}] {quiz.question}",
            MAX_QUESTION_LEN,
        )
        payload: dict = {
            "chat_id": self.chat_id,
            "question": question_text,
            "options": [{"text": opt} for opt in quiz.options],
            "type": "quiz",
            "correct_option_id": quiz.correct_option_id,
            "is_anonymous": is_anonymous,
        }
        if quiz.explanation:
            payload["explanation"] = quiz.explanation
        return self._post("sendPoll", payload)


def publish_daily_quizzes(
    quizzes: list[QuizQuestion],
    bot_token: str,
    chat_id: str,
    is_anonymous: bool = True,
    dry_run: bool = False,
    delay_seconds: float = 1.0,
    today: date | None = None,
) -> None:
    """Publish all daily quizzes to Telegram (or print them in dry-run mode)."""
    if dry_run:
        today_str = (today or date.today()).strftime("%d %B %Y")
        print(f"[DRY RUN] Daily GK & Current Affairs Quiz — {today_str} ({len(quizzes)} questions)")
        for idx, quiz in enumerate(quizzes, start=1):
            print(f"\nQ{idx}. [{quiz.category}] {quiz.question}")
            for opt_idx, opt in enumerate(quiz.options):
                marker = " [CORRECT]" if opt_idx == quiz.correct_option_id else ""
                print(f"  {chr(65 + opt_idx)}) {opt}{marker}")
            if quiz.explanation:
                print(f"  Explanation: {quiz.explanation}")
        return

    client = TelegramClient(bot_token=bot_token, chat_id=chat_id)
    client.send_daily_header(total_questions=len(quizzes), today=today)
    time.sleep(delay_seconds)

    for idx, quiz in enumerate(quizzes, start=1):
        client.send_quiz_poll(quiz=quiz, number=idx, is_anonymous=is_anonymous)
        logger.info("Posted Q%d/%d (%s)", idx, len(quizzes), quiz.category)
        if idx < len(quizzes):
            time.sleep(delay_seconds)


def publish_news_digest(
    messages: list[str],
    bot_token: str,
    chat_id: str,
    dry_run: bool = False,
    delay_seconds: float = 1.0,
) -> None:
    """Publish hourly exam-oriented news digest messages to Telegram."""
    if not messages:
        logger.info("No new exam-relevant news to post this hour.")
        return

    if dry_run:
        for idx, msg in enumerate(messages, start=1):
            print(f"\n[DRY RUN NEWS MESSAGE {idx}/{len(messages)}]\n{msg}")
        return

    client = TelegramClient(bot_token=bot_token, chat_id=chat_id)
    for idx, msg in enumerate(messages, start=1):
        client.send_html_message(msg)
        logger.info("Posted hourly news digest message %d/%d", idx, len(messages))
        if idx < len(messages):
            time.sleep(delay_seconds)
