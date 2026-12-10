"""Unit tests for the Telegram GK & Current Affairs Quiz Bot."""

from datetime import date, datetime, timezone
import json
from unittest.mock import MagicMock, patch
import pytest

from src.config import Config
from src.jobs_bot import build_category_keyboard, handle_category_click
from src.jobs_digest import (
    build_jobs_category_index_message,
    format_jobs_messages,
    generate_jobs_digest,
    to_hashtag,
)
from src.news_digest import ExamNewsBrief, format_digest_messages, generate_exam_news_digest
from src.news_fetcher import NewsItem, SeenNewsStore, fetch_recent_headlines
from src.quiz_generator import (
    MAX_EXPLANATION_LEN,
    MAX_OPTION_LEN,
    MAX_QUESTION_LEN,
    QuizQuestion,
    generate_daily_quizzes,
    validate_and_normalize_quizzes,
    verify_quizzes,
)
from src.telegram_client import TelegramClient, publish_daily_quizzes
from src.welcome_bot import handle_join_request


def _sample_config(
    dry_run: bool = False,
    ca_count: int = 1,
    gk_count: int = 1,
) -> Config:
    return Config(
        telegram_bot_token="123:ABC",
        telegram_chat_id="@test_channel",
        gemini_api_key="gem-key",
        openai_api_key=None,
        gemini_model="gemini-3.5-flash-lite",
        openai_model="gpt-4o-mini",
        current_affairs_count=ca_count,
        gk_count=gk_count,
        is_anonymous=True,
        dry_run=dry_run,
        rss_feeds=("https://example.com/rss.xml",),
        news_state_path="data/seen_news.json",
        max_news_age_minutes=90,
        poll_delay_seconds=0.0,
    )


def test_fetch_recent_headlines_deduplicates_and_handles_errors():
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Test News</title>
        <item><title>Global Summit Opens</title><description>Leaders meet.</description></item>
        <item><title>Global Summit Opens</title><description>Duplicate title.</description></item>
        <item><title>New Solar Record</title><description>Record output.</description></item>
      </channel>
    </rss>"""

    ok_resp = MagicMock(content=rss_xml)
    ok_resp.raise_for_status.return_value = None

    with patch("src.news_fetcher.requests.get", side_effect=[ok_resp, RuntimeError("timeout")]):
        items = fetch_recent_headlines(
            ("https://ok.example/rss", "https://bad.example/rss"),
            max_per_feed=5,
        )

    assert len(items) == 2
    assert items[0].title == "Global Summit Opens"
    assert items[1].title == "New Solar Record"


def test_validate_and_normalize_quizzes_enforces_telegram_limits():
    raw = [
        {
            "category": "General Knowledge",
            "question": "Q" * 350,
            "options": ["A" * 120, "B", "C", "D"],
            "correct_option_id": 2,
            "explanation": "E" * 250,
        }
    ]
    quizzes = validate_and_normalize_quizzes(raw)
    assert len(quizzes) == 1
    assert len(quizzes[0].question) == MAX_QUESTION_LEN
    assert len(quizzes[0].options[0]) == MAX_OPTION_LEN
    assert len(quizzes[0].explanation) == MAX_EXPLANATION_LEN
    assert quizzes[0].correct_option_id == 2


def test_validate_and_normalize_quizzes_rejects_bad_correct_index():
    raw = [
        {
            "category": "GK",
            "question": "Capital of Japan?",
            "options": ["Tokyo", "Kyoto", "Osaka", "Nagoya"],
            "correct_option_id": 5,
            "explanation": "Tokyo is the capital.",
        }
    ]
    with pytest.raises(ValueError, match="correct_option_id"):
        validate_and_normalize_quizzes(raw)


def test_generate_daily_quizzes_parses_gemini_json():
    payload = [
        {
            "category": "Current Affairs",
            "question": "Which city hosted the Global Summit?",
            "options": ["Geneva", "Paris", "Tokyo", "Nairobi"],
            "correct_option_id": 0,
            "explanation": "Geneva hosted the summit.",
        },
        {
            "category": "General Knowledge",
            "question": "Which planet is known as the Red Planet?",
            "options": ["Venus", "Mars", "Jupiter", "Saturn"],
            "correct_option_id": 1,
            "explanation": "Iron oxide gives Mars its reddish color.",
        },
    ]
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]
    }

    with patch("src.quiz_generator.requests.post", return_value=mock_resp):
        quizzes = generate_daily_quizzes(
            config=_sample_config(),
            headlines=[NewsItem("Global Summit in Geneva", "Summary", "Test News")],
            today=date(2026, 12, 10),
            verify=False,
        )

    assert len(quizzes) == 2
    assert quizzes[0].correct_option_id == 0
    assert quizzes[1].options[1] == "Mars"


def test_verify_quizzes_fixes_wrong_index_and_drops_invalid():
    quizzes = [
        QuizQuestion(
            category="General Knowledge",
            question="Capital of France?",
            options=["London", "Paris", "Berlin", "Madrid"],
            correct_option_id=0,  # Wrong! Should be 1
            explanation="London is capital.",
        ),
        QuizQuestion(
            category="General Knowledge",
            question="Ambiguous question?",
            options=["A", "B", "C", "D"],
            correct_option_id=2,
            explanation="Unclear.",
        ),
    ]
    verdicts = [
        {
            "index": 0,
            "is_valid": True,
            "correct_option_id": 1,
            "explanation": "Paris is the capital of France.",
        },
        {
            "index": 1,
            "is_valid": False,
            "correct_option_id": 2,
            "explanation": "Ambiguous.",
        },
    ]
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(verdicts)}]}}]
    }

    with patch("src.quiz_generator.requests.post", return_value=mock_resp):
        verified = verify_quizzes(
            config=_sample_config(),
            quizzes=quizzes,
            headlines=[],
        )

    assert len(verified) == 1
    assert verified[0].correct_option_id == 1
    assert verified[0].explanation == "👍 Paris is the capital of France."


def test_telegram_client_send_quiz_poll_payload_and_retry():
    rate_limited = MagicMock(status_code=429)
    rate_limited.json.return_value = {"ok": False, "parameters": {"retry_after": 0}}

    success = MagicMock(status_code=200, ok=True)
    success.json.return_value = {"ok": True, "result": {"poll": {"id": "999"}}}

    client = TelegramClient(bot_token="123:ABC", chat_id="@my_channel")
    quiz = QuizQuestion(
        category="General Knowledge",
        question="What is H2O?",
        options=["Water", "Oxygen", "Hydrogen", "Helium"],
        correct_option_id=0,
        explanation="H2O is the chemical formula for water.",
    )

    with (
        patch.object(client.session, "post", side_effect=[rate_limited, success]) as post_mock,
        patch("src.telegram_client.time.sleep"),
    ):
        result = client.send_quiz_poll(quiz=quiz, number=1, is_anonymous=True)

    assert result["ok"] is True
    assert post_mock.call_count == 2
    sent_json = post_mock.call_args.kwargs["json"]
    assert sent_json["type"] == "quiz"
    assert sent_json["correct_option_id"] == 0
    assert sent_json["options"] == [
        {"text": "Water"},
        {"text": "Oxygen"},
        {"text": "Hydrogen"},
        {"text": "Helium"},
    ]
    assert sent_json["explanation"] == "H2O is the chemical formula for water."


def test_publish_daily_quizzes_dry_run_makes_no_http_calls(capsys):
    quizzes = [
        QuizQuestion(
            category="GK",
            question="Largest ocean?",
            options=["Atlantic", "Indian", "Pacific", "Arctic"],
            correct_option_id=2,
            explanation="The Pacific Ocean is the largest.",
        )
    ]
    with patch("src.telegram_client.requests.post") as post_mock:
        publish_daily_quizzes(
            quizzes=quizzes,
            bot_token="",
            chat_id="",
            dry_run=True,
            today=date(2026, 12, 10),
        )

    post_mock.assert_not_called()
    out = capsys.readouterr().out
    assert "Pacific [CORRECT]" in out


def test_seen_news_store_persists_and_deduplicates(tmp_path):
    state_file = tmp_path / "seen.json"
    item = NewsItem(title="RBI Holds Repo Rate", summary="Monetary policy", source="Test")

    store1 = SeenNewsStore(state_file)
    assert not store1.is_seen(item)
    store1.mark_seen([item])
    store1.save()

    store2 = SeenNewsStore(state_file)
    assert store2.is_seen(item)


def test_generate_and_format_exam_news_digest():
    digest_json = [
        {
            "category": "International",
            "headline": "UN Adopts Global AI Governance Pact",
            "exam_facts": [
                "Adopted by UN General Assembly in New York.",
                "Focuses on safe AI standards for developing nations.",
            ],
            "exam_relevance": "Important for UPSC International Organizations",
        }
    ]
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(digest_json)}]}}]
    }

    with patch("src.quiz_generator.requests.post", return_value=mock_resp):
        briefs = generate_exam_news_digest(
            config=_sample_config(),
            headlines=[NewsItem("UN Adopts Global AI Governance Pact", "Details", "UN News")],
            now_ist=datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc),
        )

    assert len(briefs) == 1
    messages = format_digest_messages(briefs)
    assert len(messages) == 1
    assert "Hourly Exam Current Affairs Update" in messages[0]
    assert "UN Adopts Global AI Governance Pact" in messages[0]


def test_generate_50_gk_quizzes_in_batches():
    batch_counter = {"n": 0}

    def fake_post(*args, **kwargs):
        batch_counter["n"] += 1
        b = batch_counter["n"]
        items = [
            {
                "category": "General Knowledge",
                "question": f"Exam GK Question {b}-{i}?",
                "options": ["Option A", "Option B", "Option C", "Option D"],
                "correct_option_id": i % 4,
                "explanation": f"Fact for {b}-{i}.",
            }
            for i in range(10)
        ]
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": json.dumps(items)}]}}]
        }
        return resp

    with patch("src.quiz_generator.requests.post", side_effect=fake_post):
        quizzes = generate_daily_quizzes(
            config=_sample_config(ca_count=0, gk_count=50),
            headlines=[],
            today=date(2026, 12, 10),
            verify=False,
        )

    assert len(quizzes) == 50
    assert batch_counter["n"] == 5


def test_send_daily_header_includes_geodemia_links():
    success = MagicMock(status_code=200, ok=True)
    success.json.return_value = {"ok": True, "result": {"message_id": 1}}
    client = TelegramClient(bot_token="123:ABC", chat_id="@my_channel")

    with patch.object(client.session, "post", return_value=success) as post_mock:
        client.send_daily_header(total_questions=50, today=date(2026, 12, 10))

    sent_text = post_mock.call_args.kwargs["json"]["text"]
    assert "https://t.me/geodemia2024" in sent_text
    assert "https://exams.geodemia.com" in sent_text
    assert "https://books.geodemia.com" in sent_text


def test_handle_join_request_approves_and_dms_new_user_privately():
    client = TelegramClient(bot_token="123:ABC", chat_id="-1005733525899")
    join_req = {
        "chat": {"id": -1005733525899, "title": "Geodemia Exams"},
        "from": {"id": 998877, "first_name": "Aarav"},
        "user_chat_id": 998877,
    }
    with patch.object(client, "_post", return_value={"ok": True}) as post_mock:
        handled = handle_join_request(client, join_req, expected_chat_id="-1005733525899")

    assert handled is True
    assert post_mock.call_count == 2
    dm_method, dm_payload = post_mock.call_args_list[0].args
    assert dm_method == "sendMessage"
    assert dm_payload["chat_id"] == 998877
    assert "Aarav" in dm_payload["text"]
    assert "https://t.me/geodemia2024" in dm_payload["text"]
    assert "https://exams.geodemia.com" in dm_payload["text"]
    assert "https://books.geodemia.com" in dm_payload["text"]
    assert post_mock.call_args_list[1].args == (
        "approveChatJoinRequest",
        {"chat_id": "-1005733525899", "user_id": 998877},
    )


def test_generate_and_format_jobs_digest():
    jobs_json = [
        {
            "category": "Govt",
            "subcategory": "SSC",
            "title": "SSC CGL 2026 Recruitment",
            "organization": "Staff Selection Commission",
            "details": ["Graduate qualification", "Apply online before deadline"],
            "apply_link": "https://ssc.gov.in/",
        },
        {
            "category": "Private",
            "subcategory": "IT & Software",
            "title": "Junior Python Developer",
            "organization": "TechCorp India",
            "details": ["0-2 years experience", "Remote / Bengaluru"],
            "apply_link": "https://example.com/jobs/python",
        },
    ]
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(jobs_json)}]}}]
    }

    with patch("src.quiz_generator.requests.post", return_value=mock_resp):
        postings = generate_jobs_digest(
            config=_sample_config(),
            items=[NewsItem("SSC CGL 2026", "Notification out", "FreeJobAlert", "https://ssc.gov.in/")],
            now_ist=datetime(2026, 12, 10, 16, 0, tzinfo=timezone.utc),
        )

    assert len(postings) == 2
    assert postings[0].subcategory == "SSC"
    messages = format_jobs_messages(postings)
    assert len(messages) == 1
    assert "GOVERNMENT JOBS" in messages[0]
    assert "PRIVATE &amp; CORPORATE JOBS" in messages[0]
    assert "SSC CGL 2026 Recruitment" in messages[0]
    assert "Junior Python Developer" in messages[0]
    assert "https://exams.geodemia.com" in messages[0]
    assert "https://t.me/geodemia2024" in messages[0]
    assert "#Govt" in messages[0]
    assert "#SSC" in messages[0]
    assert "#Private" in messages[0]
    assert "#IT_Software" in messages[0]


def test_jobs_category_index_and_hashtags():
    assert to_hashtag("GIS & Geospatial") == "#GIS"
    assert to_hashtag("IT & Software") == "#IT_Software"
    index_msg = build_jobs_category_index_message()
    assert len(index_msg) <= 4096
    assert "#GIS" in index_msg
    assert "#General_Degree" in index_msg
    assert "https://exams.geodemia.com" in index_msg


def test_handle_category_click_returns_matching_jobs():
    kb = build_category_keyboard()
    assert any(btn["callback_data"] == "cat:GIS & Geospatial" for row in kb["inline_keyboard"] for btn in row)

    client = TelegramClient(bot_token="123:ABC", chat_id="-1005987002201")
    cb = {"id": "cb1", "data": "cat:GIS & Geospatial", "message": {"chat": {"id": -1005987002201}}}

    with (
        patch("src.jobs_bot.find_jobs_for_topic", return_value=["<b>GIS Analyst at NRSC</b>"]),
        patch.object(client, "_post", return_value={"ok": True}) as post_mock,
    ):
        handled = handle_category_click(client, _sample_config(), cb)

    assert handled is True
    assert post_mock.call_count == 2
    assert post_mock.call_args_list[0].args[0] == "answerCallbackQuery"
    assert post_mock.call_args_list[1].args[0] == "sendMessage"
    assert "GIS Analyst at NRSC" in post_mock.call_args_list[1].args[1]["text"]


def test_telegram_client_retries_on_connection_reset():
    import requests as req

    success = MagicMock(status_code=200, ok=True)
    success.json.return_value = {"ok": True, "result": {"message_id": 42}}
    client = TelegramClient(bot_token="123:ABC", chat_id="@my_channel")

    with (
        patch.object(
            client.session,
            "post",
            side_effect=[req.ConnectionError("Connection reset by peer"), success],
        ) as post_mock,
        patch("src.telegram_client.time.sleep"),
    ):
        res = client.send_html_message("Hello")

    assert res["ok"] is True
    assert post_mock.call_count == 2
