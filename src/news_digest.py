"""Generate exam-oriented hourly Current Affairs digests from world news headlines."""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import html
import logging

from src.config import Config
from src.news_fetcher import NewsItem
from src.quiz_generator import _call_ai, _extract_json_array

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class ExamNewsBrief:
    category: str
    headline: str
    exam_facts: list[str]
    exam_relevance: str


def _build_digest_prompt(headlines: list[NewsItem], timestamp_str: str) -> str:
    headlines_text = "\n".join(
        f"- [{item.source}] {item.title}" + (f" — {item.summary}" if item.summary else "")
        for item in headlines[:60]
    )
    return f"""Current time: {timestamp_str} (IST).
You are curating a comprehensive, detailed **Competitive Exam Preparation** Current Affairs feed (UPSC, SSC, Banking, State PSC, Defence).

Review the latest global & national news headlines below and extract **10 to 15** detailed exam-relevant items balanced across ALL available priority topics — do NOT focus on only one category:
- Geopolitics & International Relations (Summits, Treaties, Diplomacy, Conflicts)
- Science & Tech and Innovation (Space, AI, Patents, R&D, Defence Tech)
- Index & Ranking (Global/National Reports, Surveys, Rankings, Scores)
- New Appointments (Heads of State, Organizations, Committees, CEOs)
- Sports (Major Tournaments, Records, Championships, Awards)
- Polity, Economy, Banking & Environment

Skip celebrity gossip, trivial local crimes, or opinion pieces.

Latest Headlines:
{headlines_text}

Return ONLY a valid JSON array (10 to 15 rich, detailed exam-relevant items balanced across categories; return [] if none are exam-relevant):
Each object must have:
- "category": one of "Geopolitics", "Science & Tech", "Innovation", "Index & Ranking", "New Appointment", "Sports", "Economy", "Polity", "Environment", or "Defence"
- "headline": clear, informative headline (max 140 chars)
- "exam_facts": array of 3 to 4 detailed factual bullet points (include exact names, countries, organizations, numbers, dates, rankings, and key background context)
- "exam_relevance": 1–2 lines explaining why this matters for exams and any related static GK link (max 160 chars)
"""


def generate_exam_news_digest(
    config: Config,
    headlines: list[NewsItem],
    now_ist: datetime | None = None,
) -> list[ExamNewsBrief]:
    """Filter headlines for exam relevance and structure them into ExamNewsBriefs."""
    if not headlines:
        return []

    ts = (now_ist or datetime.now(IST)).strftime("%d %b %Y, %I:%M %p")
    prompt = _build_digest_prompt(headlines=headlines, timestamp_str=ts)
    raw_text = _call_ai(config, prompt, temperature=0.2)
    raw_items = _extract_json_array(raw_text)

    briefs: list[ExamNewsBrief] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        headline = str(item.get("headline", "")).strip()
        if not headline:
            continue
        facts_raw = item.get("exam_facts") or []
        facts = [str(f).strip() for f in facts_raw if str(f).strip()][:4]
        if not facts:
            continue
        briefs.append(
            ExamNewsBrief(
                category=str(item.get("category", "Current Affairs")).strip() or "Current Affairs",
                headline=headline,
                exam_facts=facts,
                exam_relevance=str(item.get("exam_relevance", "")).strip(),
            )
        )
    return briefs


def format_digest_messages(
    briefs: list[ExamNewsBrief],
    now_ist: datetime | None = None,
    max_chars: int = 3800,
) -> list[str]:
    """Format ExamNewsBriefs into one or more Telegram HTML messages within 4096 chars."""
    if not briefs:
        return []

    ts = (now_ist or datetime.now(IST)).strftime("%d %b %Y • %I:%M %p IST")
    header = f"<b>🌍 Hourly Exam Current Affairs Update</b>\n<i>{html.escape(ts)}</i>\n\n"

    blocks: list[str] = []
    for idx, brief in enumerate(briefs, start=1):
        lines = [
            f"<b>{idx}. [{html.escape(brief.category)}] {html.escape(brief.headline)}</b>"
        ]
        for fact in brief.exam_facts:
            lines.append(f"• {html.escape(fact)}")
        if brief.exam_relevance:
            lines.append(f"<i>📌 Exam Focus: {html.escape(brief.exam_relevance)}</i>")
        blocks.append("\n".join(lines))

    messages: list[str] = []
    current = header
    for block in blocks:
        candidate = current + block + "\n\n"
        if len(candidate) > max_chars and current != header:
            messages.append(current.rstrip())
            current = block + "\n\n"
        else:
            current = candidate

    if current.strip():
        messages.append(current.rstrip())
    return messages
