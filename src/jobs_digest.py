"""Generate formatted Govt & Private job alerts for Geodemia Jobs."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import html
import logging

from src.config import Config
from src.news_fetcher import NewsItem
from src.quiz_generator import _call_ai, _extract_json_array

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class JobPosting:
    category: str  # "Govt" or "Private"
    title: str
    organization: str
    details: list[str]
    apply_link: str


def _build_jobs_prompt(items: list[NewsItem], timestamp_str: str) -> str:
    feed_text = "\n".join(
        f"- [{item.source}] {item.title}"
        + (f" — {item.summary}" if item.summary else "")
        + (f" | Link: {item.link}" if item.link else "")
        for item in items[:40]
    )
    return f"""Current time: {timestamp_str} (IST).
You are curating **Geodemia Jobs**, a Telegram channel for Indian Government & Private job seekers.

Review the latest job feed entries below and extract up to 10 genuine **job recruitment / hiring notifications** (include both Govt: SSC, UPSC, Banking, Railway, Defence, State PSC AND Private/Tech/Fresher hiring).
Skip unrelated news or generic opinion blogs.
Use ONLY facts present in the feed item (do NOT invent fake salary numbers, dates, or links; if a detail is missing, omit it or say "See official link").

Feed Entries:
{feed_text}

Return ONLY a valid JSON array (return [] if no genuine job openings):
Each object must have:
- "category": "Govt" or "Private"
- "title": concise role / recruitment title (max 110 chars)
- "organization": hiring department or company name (max 80 chars)
- "details": array of 2 to 3 concise bullet points (eligibility, vacancies, last date, or location if mentioned)
- "apply_link": exact Link URL from the feed item above (or "" if none)
"""


def generate_jobs_digest(
    config: Config,
    items: list[NewsItem],
    now_ist: datetime | None = None,
) -> list[JobPosting]:
    """Extract and structure Govt & Private job postings from RSS items."""
    if not items:
        return []

    ts = (now_ist or datetime.now(IST)).strftime("%d %b %Y, %I:%M %p")
    prompt = _build_jobs_prompt(items=items, timestamp_str=ts)
    raw_text = _call_ai(config, prompt, temperature=0.2)
    raw_items = _extract_json_array(raw_text)

    postings: list[JobPosting] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title", "")).strip()
        if not title:
            continue
        details = [
            str(d).strip()
            for d in (entry.get("details") or [])
            if str(d).strip()
        ][:3]
        postings.append(
            JobPosting(
                category=str(entry.get("category", "Govt")).strip() or "Govt",
                title=title,
                organization=str(entry.get("organization", "")).strip(),
                details=details,
                apply_link=str(entry.get("apply_link", "")).strip(),
            )
        )
    return postings


def format_jobs_messages(
    postings: list[JobPosting],
    now_ist: datetime | None = None,
    max_chars: int = 3800,
) -> list[str]:
    """Format JobPostings into one or more Telegram HTML messages within 4096 chars."""
    if not postings:
        return []

    ts = (now_ist or datetime.now(IST)).strftime("%d %b %Y • %I:%M %p IST")
    header = f"<b>💼 Geodemia Jobs — Latest Openings</b>\n<i>{html.escape(ts)}</i>\n\n"
    footer = (
        "📢 <b>Channel:</b> https://t.me/geodemia2024\n"
        "📝 <b>Mock Tests:</b> https://exams.geodemia.com | 📖 <b>Books:</b> https://books.geodemia.com"
    )

    blocks: list[str] = []
    for idx, job in enumerate(postings, start=1):
        icon = "🏛️" if job.category.lower().startswith("gov") else "💻"
        lines = [f"<b>{idx}. {icon} [{html.escape(job.category)}] {html.escape(job.title)}</b>"]
        if job.organization:
            lines.append(f"🏢 <b>Org:</b> {html.escape(job.organization)}")
        for detail in job.details:
            lines.append(f"• {html.escape(detail)}")
        if job.apply_link:
            lines.append(f"🔗 <a href=\"{html.escape(job.apply_link)}\">View / Apply</a>")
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

    if len(current + footer) <= 4096:
        messages.append((current + footer).rstrip())
    else:
        messages.append(current.rstrip())
        messages.append(footer)
    return messages
