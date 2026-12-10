"""Generate and validate Telegram-ready GK and Current Affairs quiz questions."""

from dataclasses import dataclass
from datetime import date
import json
import logging
import re
import time
import requests

from src.config import Config
from src.news_fetcher import NewsItem

logger = logging.getLogger(__name__)

# Telegram Bot API limits for Quiz Polls
MAX_QUESTION_LEN = 300
MAX_OPTION_LEN = 100
MAX_EXPLANATION_LEN = 200
BATCH_SIZE = 10

GK_TOPICS = (
    "Indian & World History (Ancient, Medieval, Modern)",
    "Geography, Rivers, Mountains & Environment",
    "Polity, Constitution & Governance",
    "Economy, Banking & International Organizations",
    "Science, Space, Biology & Technology",
    "Static GK, Books, Awards, Art & Sports",
)


@dataclass(frozen=True)
class QuizQuestion:
    category: str  # "Current Affairs" or "General Knowledge"
    question: str
    options: list[str]
    correct_option_id: int
    explanation: str


def _truncate(text: str, limit: int) -> str:
    cleaned = " ".join(text.split()).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _format_explanation(text: str, correct_option: str) -> str:
    cleaned = " ".join(text.split()).strip()
    if not cleaned:
        cleaned = f"Correct answer: {correct_option}."
    if not cleaned.startswith("👍"):
        cleaned = f"👍 {cleaned}"
    return _truncate(cleaned, MAX_EXPLANATION_LEN)


def _build_prompt(
    headlines: list[NewsItem],
    ca_count: int,
    gk_count: int,
    today_str: str,
    topic_focus: str | None = None,
    avoid_questions: list[str] | None = None,
) -> str:
    headlines_text = "\n".join(
        f"- [{item.source}] {item.title}" + (f" ({item.summary})" if item.summary else "")
        for item in headlines[:20]
    )
    if not headlines_text:
        headlines_text = "(No live RSS headlines available; use recent major global/national events.)"

    topic_line = f"\nFocus GK questions specifically on: {topic_focus}." if topic_focus else ""
    avoid_block = ""
    if avoid_questions:
        sample = "\n".join(f"- {q}" for q in avoid_questions[-25:])
        avoid_block = f"\nDo NOT repeat or rephrase any of these already-generated questions:\n{sample}\n"

    total = ca_count + gk_count
    return f"""Today is {today_str}.
Generate exactly {total} exam-level multiple-choice quiz questions for a competitive exam preparation Telegram group:
- {ca_count} "Current Affairs" questions based strictly on the recent news headlines below, prioritizing these topics: Sports, Index & Ranking, Innovation, New Appointment, Geopolitics, and Science & Tech.
- {gk_count} "General Knowledge" questions (UPSC/SSC/Banking/State PSC standard).{topic_line}
{avoid_block}
Recent News Headlines:
{headlines_text}

Strict formatting rules (for Telegram Quiz Polls):
1. Return ONLY a valid JSON array of objects — no markdown fences, no commentary.
2. Each object must have:
   - "category": "Current Affairs" or "General Knowledge"
   - "question": clear question text (max 275 characters)
   - "options": array of exactly 4 distinct, concise answer choices (each max 95 characters)
   - "correct_option_id": integer index 0, 1, 2, or 3 pointing to the right option
   - "explanation": brief factual explanation stating the right answer (max 185 characters)
3. Vary "correct_option_id" across questions so it isn't always 0.
4. Make distractors plausible and unambiguous, with only one clearly correct answer.
"""


def _extract_json_array(raw_text: str) -> list[dict]:
    text = raw_text.strip()
    # Strip optional markdown code fences
    fence_match = re.search(r"```(?:json)?\s*(\[.*\])\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    else:
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]

    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("AI response JSON is not a list.")
    return data


def validate_and_normalize_quizzes(raw_items: list[dict]) -> list[QuizQuestion]:
    """Validate AI-generated quiz dicts and enforce Telegram Quiz Poll limits."""
    quizzes: list[QuizQuestion] = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            raise ValueError(f"Quiz item {idx} is not an object.")

        question = _truncate(str(item.get("question", "")), MAX_QUESTION_LEN)
        if not question:
            raise ValueError(f"Quiz item {idx} has an empty question.")

        raw_options = item.get("options")
        if not isinstance(raw_options, list) or len(raw_options) < 2:
            raise ValueError(f"Quiz item {idx} must have at least 2 options.")

        options = [_truncate(str(opt), MAX_OPTION_LEN) for opt in raw_options[:10]]
        if any(not opt for opt in options):
            raise ValueError(f"Quiz item {idx} contains an empty option.")

        correct_id = item.get("correct_option_id")
        if not isinstance(correct_id, int) or not (0 <= correct_id < len(options)):
            raise ValueError(
                f"Quiz item {idx} has invalid correct_option_id: {correct_id}"
            )

        category = str(item.get("category", "General Knowledge")).strip() or "General Knowledge"
        explanation = _truncate(str(item.get("explanation", "")), MAX_EXPLANATION_LEN)

        quizzes.append(
            QuizQuestion(
                category=category,
                question=question,
                options=options,
                correct_option_id=correct_id,
                explanation=explanation,
            )
        )
    return quizzes


TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


def _post_with_retry(
    url: str,
    payload: dict,
    headers: dict | None = None,
    timeout: int = 45,
    max_attempts: int = 4,
) -> requests.Response:
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in TRANSIENT_STATUS_CODES and attempt < max_attempts:
                delay = 2**attempt
                logger.warning(
                    "AI API returned HTTP %d; retrying in %ds (attempt %d/%d)",
                    resp.status_code,
                    delay,
                    attempt,
                    max_attempts,
                )
                time.sleep(delay)
                continue
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < max_attempts:
                delay = 2**attempt
                logger.warning(
                    "AI API request error (%s); retrying in %ds (attempt %d/%d)",
                    exc,
                    delay,
                    attempt,
                    max_attempts,
                )
                time.sleep(delay)
                continue
            raise
    raise RuntimeError(f"AI API request failed after {max_attempts} attempts: {last_exc}")


def _call_gemini(
    prompt: str,
    api_key: str,
    model: str,
    timeout: int = 45,
    temperature: float = 0.4,
) -> str:
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
        },
    }
    models_to_try = [model]
    for fallback in ("gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"):
        if fallback not in models_to_try:
            models_to_try.append(fallback)

    last_exc: Exception | None = None
    for idx, m in enumerate(models_to_try):
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{m}"
            f":generateContent?key={api_key}"
        )
        try:
            resp = _post_with_retry(url, payload=payload, timeout=timeout)
            data = resp.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (requests.HTTPError, requests.RequestException) as exc:
            last_exc = exc
            if idx < len(models_to_try) - 1:
                logger.warning("Model %s failed (%s); falling back to %s", m, exc, models_to_try[idx + 1])
                continue
            raise
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected Gemini response format: {data}") from exc

    raise RuntimeError(f"Gemini call failed: {last_exc}")


def _call_openai(
    prompt: str,
    api_key: str,
    model: str,
    timeout: int = 45,
    temperature: float = 0.4,
) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": "You output only valid JSON arrays."},
            {"role": "user", "content": prompt},
        ],
    }
    resp = _post_with_retry(url, payload=payload, headers=headers, timeout=timeout)
    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Unexpected OpenAI response format: {data}") from exc


def _call_ai(config: Config, prompt: str, temperature: float = 0.4) -> str:
    if config.ai_provider == "gemini":
        return _call_gemini(
            prompt, config.gemini_api_key, config.gemini_model, temperature=temperature
        )
    return _call_openai(
        prompt, config.openai_api_key, config.openai_model, temperature=temperature
    )


def _build_verification_prompt(
    quizzes: list[QuizQuestion],
    headlines: list[NewsItem],
) -> str:
    headlines_text = "\n".join(
        f"- [{item.source}] {item.title}" + (f" ({item.summary})" if item.summary else "")
        for item in headlines[:20]
    )
    quiz_payload = [
        {
            "index": idx,
            "category": q.category,
            "question": q.question,
            "options": q.options,
            "proposed_correct_option_id": q.correct_option_id,
            "explanation": q.explanation,
        }
        for idx, q in enumerate(quizzes)
    ]
    return f"""You are a strict fact-checker for a daily GK & Current Affairs quiz.
Independently verify each question below against the news headlines and established facts.

Reference News Headlines:
{headlines_text or "(None)"}

Questions to verify:
{json.dumps(quiz_payload, indent=2)}

Return ONLY a JSON array with one object per question:
- "index": integer matching the input question index
- "is_valid": boolean (false if the question is factually wrong, ambiguous, or has 0 or >1 correct options)
- "correct_option_id": integer (0-3) for the truly correct option (fix it if proposed_correct_option_id is wrong)
- "explanation": concise, accurate explanation (max 190 characters)
"""


def verify_quizzes(
    config: Config,
    quizzes: list[QuizQuestion],
    headlines: list[NewsItem],
) -> list[QuizQuestion]:
    """Run a second AI fact-checking pass to fix wrong answer indices or drop bad questions."""
    prompt = _build_verification_prompt(quizzes=quizzes, headlines=headlines)
    raw_text = _call_ai(config, prompt, temperature=0.1)
    verdicts = _extract_json_array(raw_text)

    verdict_by_idx = {
        v["index"]: v
        for v in verdicts
        if isinstance(v, dict) and isinstance(v.get("index"), int)
    }

    verified: list[QuizQuestion] = []
    for idx, quiz in enumerate(quizzes):
        verdict = verdict_by_idx.get(idx)
        if not verdict:
            verified.append(quiz)
            continue

        if not verdict.get("is_valid", True):
            logger.warning("Dropped unverified/ambiguous question Q%d: %s", idx + 1, quiz.question)
            continue

        new_correct = verdict.get("correct_option_id", quiz.correct_option_id)
        if not isinstance(new_correct, int) or not (0 <= new_correct < len(quiz.options)):
            logger.warning("Dropped Q%d due to invalid verified index: %s", idx + 1, new_correct)
            continue

        if new_correct != quiz.correct_option_id:
            logger.info(
                "Corrected answer index for Q%d: %d -> %d",
                idx + 1,
                quiz.correct_option_id,
                new_correct,
            )

        explanation = _format_explanation(
            str(verdict.get("explanation") or quiz.explanation),
            quiz.options[new_correct],
        )
        verified.append(
            QuizQuestion(
                category=quiz.category,
                question=quiz.question,
                options=quiz.options,
                correct_option_id=new_correct,
                explanation=explanation,
            )
        )

    if not verified:
        raise RuntimeError("All generated quizzes failed the fact-verification pass.")
    return verified


def _generate_batch(
    config: Config,
    headlines: list[NewsItem],
    ca_count: int,
    gk_count: int,
    today_str: str,
    topic_focus: str | None = None,
    avoid_questions: list[str] | None = None,
    verify: bool = True,
) -> list[QuizQuestion]:
    prompt = _build_prompt(
        headlines=headlines,
        ca_count=ca_count,
        gk_count=gk_count,
        today_str=today_str,
        topic_focus=topic_focus,
        avoid_questions=avoid_questions,
    )
    raw_text = _call_ai(config, prompt, temperature=0.4)
    raw_items = _extract_json_array(raw_text)
    quizzes = validate_and_normalize_quizzes(raw_items)
    if verify:
        quizzes = verify_quizzes(config=config, quizzes=quizzes, headlines=headlines)
    return quizzes


def generate_daily_quizzes(
    config: Config,
    headlines: list[NewsItem],
    today: date | None = None,
    verify: bool = True,
) -> list[QuizQuestion]:
    """Generate, validate, and optionally fact-check daily GK & Current Affairs quizzes."""
    today_str = (today or date.today()).strftime("%B %d, %Y")
    target_total = config.total_quiz_count

    if target_total <= BATCH_SIZE:
        return _generate_batch(
            config=config,
            headlines=headlines,
            ca_count=config.current_affairs_count,
            gk_count=config.gk_count,
            today_str=today_str,
            verify=verify,
        )

    collected: list[QuizQuestion] = []
    seen_questions: set[str] = set()
    ca_remaining = config.current_affairs_count
    gk_remaining = config.gk_count
    batch_idx = 0
    max_batches = (target_total // BATCH_SIZE) + 5

    while (ca_remaining > 0 or gk_remaining > 0) and batch_idx < max_batches:
        batch_ca = min(ca_remaining, BATCH_SIZE)
        batch_gk = min(gk_remaining, BATCH_SIZE - batch_ca)
        topic = GK_TOPICS[batch_idx % len(GK_TOPICS)] if batch_gk > 0 else None
        batch_idx += 1

        try:
            batch = _generate_batch(
                config=config,
                headlines=headlines,
                ca_count=batch_ca,
                gk_count=batch_gk,
                today_str=today_str,
                topic_focus=topic,
                avoid_questions=[q.question for q in collected],
                verify=verify,
            )
        except Exception as exc:
            logger.warning("Batch %d failed (%s); continuing.", batch_idx, exc)
            continue

        for q in batch:
            norm = q.question.strip().lower()
            if norm in seen_questions:
                continue
            seen_questions.add(norm)
            collected.append(q)
            if q.category.lower().startswith("current") and ca_remaining > 0:
                ca_remaining -= 1
            elif gk_remaining > 0:
                gk_remaining -= 1

    if not collected:
        raise RuntimeError("Failed to generate any valid quizzes.")
    return collected
