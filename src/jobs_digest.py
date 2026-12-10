"""Generate category-wise All-India Govt & Private job alerts for Geodemia Jobs."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import html
import logging
import re

from src.config import Config
from src.news_fetcher import NewsItem
from src.quiz_generator import _call_ai, _extract_json_array

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class JobPosting:
    category: str  # "Govt" or "Private"
    subcategory: str  # e.g. "Banking", "SSC", "IT & Software", "Freshers"
    title: str
    organization: str
    details: list[str]
    apply_link: str


def _build_jobs_prompt(items: list[NewsItem], timestamp_str: str) -> str:
    feed_text = "\n".join(
        f"- [{item.source}] {item.title}"
        + (f" — {item.summary}" if item.summary else "")
        + (f" | Link: {item.link}" if item.link else "")
        for item in items[:50]
    )
    return f"""Current time: {timestamp_str} (IST).
You are curating **Geodemia Jobs**, an All-India job & recruitment Telegram group covering EVERY Government and Private field.

Review the latest feed entries below and extract ALL genuine **All-India job/recruitment openings** (up to 100 in Govt and up to 100 in Private) balanced across BOTH **Govt** and **Private** sectors and across multiple fields & qualification levels:
- **Govt sub-categories:** GIS & Geospatial (ISRO/NRSC/Survey/State GIS), SSC, UPSC, Civil Services & State Admin, Banking & Insurance, Railway (RRB), Defence & Police, PSU & Engineering, Science & Atomic Energy (BARC/CSIR/DRDO), Energy & Mining (Coal India/PGCIL), Teaching & Research (CTET/KVS/NET/JRF), State PSC, Medical & Nursing, Judiciary & Law, Agriculture & Forestry, India Post (GDS), Apprenticeships (ITI/NAPS), Accounts & Audit (CAG/SEBI/EPFO), Urban Planning & Environment, Clerical & Stenographer, Sports Quota & Cultural, Library & Archives, Social Work & Rural Development, General Degree (Any Graduate), 10th/12th/ITI/Diploma.
- **Private sub-categories:** GIS & Geospatial, Subject-Specific (Geography, Environmental Science, Geology, Law, Commerce, Science), IT & Software, Data Science & AI, Cybersecurity & Cloud, Product & UI/UX Design, Engineering & Core (Civil/Mech/Elec), Architecture & Interior, Finance & Accounting, Banking & FinTech, Management & HR, Sales & Business Development, BPO & Customer Support (Voice/Non-Voice/Telecalling), Back Office & Data Entry, Healthcare & Pharma, EdTech & Teaching, Media & Content, Manufacturing & Supply Chain, Logistics & Aviation, Hospitality & Retail, Legal & Compliance, NGO & Policy Research, Remote / WFH, General Degree / Freshers & Internships.

Link & accuracy rules:
- If the hiring organization is a well-known official body or company whose official careers/recruitment portal URL you know with 100% certainty (e.g. `https://ssc.gov.in`, `https://upsc.gov.in`, `https://ibps.in`, `https://sbi.co.in/web/careers`, `https://www.isro.gov.in/Careers.html`, `https://drdo.gov.in`), use that **official portal URL** in `apply_link`.
- Otherwise, use the exact `Link` URL from the feed item above. NEVER invent or guess a URL.
- Always mention the **Qualification / Degree required** (e.g. GIS/Geospatial, Subject-Specific degree, Any Graduate / BA-BSc-BCom, 10th/12th/Diploma/ITI) if present in the feed, and use ONLY facts from the feed item (never invent fake salaries, vacancy counts, or dates).

Feed Entries:
{feed_text}

Return ONLY a valid JSON array (return [] if no genuine job openings):
Each object must have:
- "category": "Govt" or "Private"
- "subcategory": specific field from the sub-categories above
- "title": concise role / recruitment title (max 110 chars)
- "organization": hiring department or company name (max 80 chars)
- "details": array of 2 to 3 concise bullet points (qualification/eligibility, vacancies, last date, or location if mentioned)
- "apply_link": official portal URL or exact feed Link URL
"""


def generate_jobs_digest(
    config: Config,
    items: list[NewsItem],
    now_ist: datetime | None = None,
    max_per_category: int = 100,
) -> list[JobPosting]:
    """Extract and structure category-wise Govt & Private job postings (up to 100 each)."""
    if not items:
        return []

    ts = (now_ist or datetime.now(IST)).strftime("%d %b %Y, %I:%M %p")
    postings: list[JobPosting] = []
    seen_titles: set[str] = set()
    govt_count = 0
    private_count = 0

    for start in range(0, len(items), 50):
        chunk = items[start : start + 50]
        prompt = _build_jobs_prompt(items=chunk, timestamp_str=ts)
        raw_text = _call_ai(config, prompt, temperature=0.2)
        raw_items = _extract_json_array(raw_text)

        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title", "")).strip()
            if not title:
                continue
            norm = title.lower()
            if norm in seen_titles:
                continue

            cat = str(entry.get("category", "Govt")).strip() or "Govt"
            is_govt = cat.lower().startswith("gov")
            if is_govt and govt_count >= max_per_category:
                continue
            if not is_govt and private_count >= max_per_category:
                continue

            seen_titles.add(norm)
            if is_govt:
                govt_count += 1
            else:
                private_count += 1

            details = [
                str(d).strip()
                for d in (entry.get("details") or [])
                if str(d).strip()
            ][:3]
            subcat = str(entry.get("subcategory", "General")).strip() or "General"
            postings.append(
                JobPosting(
                    category=cat,
                    subcategory=subcat,
                    title=title,
                    organization=str(entry.get("organization", "")).strip(),
                    details=details,
                    apply_link=str(entry.get("apply_link", "")).strip(),
                )
            )
    return postings


SUBCATEGORY_HASHTAGS = {
    "gis & geospatial": "#GIS",
    "gis": "#GIS",
    "ssc": "#SSC",
    "upsc": "#UPSC",
    "civil services & state admin": "#Civil_Services",
    "banking & insurance": "#Banking",
    "banking": "#Banking",
    "banking & fintech": "#FinTech_Banking",
    "railway (rrb)": "#Railway",
    "railway": "#Railway",
    "defence & police": "#Defence_Police",
    "defence": "#Defence_Police",
    "psu & engineering": "#PSU",
    "psu": "#PSU",
    "science & atomic energy": "#Science_Atomic",
    "energy & mining": "#Energy_Mining",
    "teaching & research": "#Teaching_Research",
    "state psc": "#State_PSC",
    "medical & nursing": "#Medical_Nursing",
    "medical": "#Medical_Nursing",
    "judiciary & law": "#Law_Judiciary",
    "agriculture & forestry": "#Agriculture_Forestry",
    "india post (gds)": "#India_Post",
    "apprenticeships": "#Apprenticeship",
    "accounts & audit": "#Accounts_Audit",
    "urban planning & environment": "#Urban_Environment",
    "clerical & stenographer": "#Clerical_Steno",
    "sports quota & cultural": "#Sports_Quota",
    "library & archives": "#Library_Archives",
    "social work & rural development": "#Rural_Development",
    "general degree": "#General_Degree",
    "10th/12th/iti/diploma": "#10th_12th_Diploma",
    "subject-specific": "#Subject_Specific",
    "it & software": "#IT_Software",
    "data science & ai": "#Data_AI",
    "cybersecurity & cloud": "#Cyber_Cloud",
    "product & ui/ux design": "#Product_UIUX",
    "engineering & core": "#Core_Engineering",
    "architecture & interior": "#Architecture",
    "finance & accounting": "#Finance_Accounting",
    "management & hr": "#Management_HR",
    "sales & marketing": "#Sales_Marketing",
    "sales & business development": "#Sales_Marketing",
    "bpo & customer support": "#BPO_Support",
    "bpo": "#BPO_Support",
    "back office & data entry": "#Back_Office",
    "healthcare & pharma": "#Healthcare_Pharma",
    "edtech & teaching": "#EdTech_Teaching",
    "media & content": "#Media_Content",
    "manufacturing & supply chain": "#Manufacturing_SupplyChain",
    "logistics & aviation": "#Logistics_Aviation",
    "hospitality & retail": "#Hospitality_Retail",
    "legal & compliance": "#Legal_Compliance",
    "ngo & policy research": "#NGO_Policy",
    "remote / wfh": "#Remote_WFH",
    "general degree / freshers & internships": "#Freshers_Internships",
    "freshers": "#Freshers_Internships",
}


def to_hashtag(label: str) -> str:
    """Convert a category/subcategory name into a valid clickable Telegram hashtag."""
    key = " ".join(label.lower().split()).strip()
    if key in SUBCATEGORY_HASHTAGS:
        return SUBCATEGORY_HASHTAGS[key]
    slug = re.sub(r"[^A-Za-z0-9]+", "_", label.strip()).strip("_")
    return f"#{slug}" if slug else "#Jobs"


def build_jobs_category_index_message() -> str:
    """Build the pinned clickable #hashtag Category Index message for Geodemia Jobs."""
    return (
        "<b>📌 Geodemia Jobs — Click Any Category to View All Openings!</b>\n"
        "<i>Tap any blue #hashtag below to filter all matching Govt &amp; Private jobs in this group:</i>\n\n"
        "<b>🏛️ GOVERNMENT JOBS (#Govt)</b>\n"
        "• 🗺️ GIS &amp; Geospatial (ISRO/NRSC/State GIS): #GIS\n"
        "• 📋 SSC: #SSC | 🎖️ UPSC: #UPSC | 🏛️ Civil Services: #Civil_Services\n"
        "• 🏦 Banking &amp; Insurance: #Banking | 🚆 Railway (RRB): #Railway\n"
        "• 🛡️ Defence &amp; Police: #Defence_Police | ⚙️ PSU &amp; Engg: #PSU\n"
        "• 🔬 Science &amp; Atomic (BARC/CSIR): #Science_Atomic | ⚡ Energy &amp; Mining: #Energy_Mining\n"
        "• 👩‍🏫 Teaching &amp; Research (NET/JRF): #Teaching_Research | 🏢 State PSC: #State_PSC\n"
        "• 🩺 Medical &amp; Nursing: #Medical_Nursing | ⚖️ Judiciary &amp; Law: #Law_Judiciary\n"
        "• 🌾 Agriculture &amp; Forestry: #Agriculture_Forestry | 📮 India Post: #India_Post\n"
        "• 🔧 Apprenticeships (ITI): #Apprenticeship | 💰 Accounts &amp; Audit: #Accounts_Audit\n"
        "• 🌿 Urban Planning &amp; Env: #Urban_Environment | ⌨️ Clerical &amp; Steno: #Clerical_Steno\n"
        "• 🏅 Sports Quota: #Sports_Quota | 📚 Library &amp; Archives: #Library_Archives\n"
        "• 🤝 Rural Dev: #Rural_Development | 🎓 Any Graduate: #General_Degree\n"
        "• 📜 10th / 12th / ITI / Diploma: #10th_12th_Diploma\n\n"
        "<b>💻 PRIVATE &amp; CORPORATE JOBS (#Private)</b>\n"
        "• 🗺️ GIS &amp; Geospatial: #GIS | 📖 Subject-Specific: #Subject_Specific\n"
        "• 💻 IT &amp; Software: #IT_Software | 🤖 Data Science &amp; AI: #Data_AI\n"
        "• 🔐 Cybersecurity &amp; Cloud: #Cyber_Cloud | 🎨 Product &amp; UI/UX: #Product_UIUX\n"
        "• 🏗️ Core Engineering: #Core_Engineering | 📐 Architecture: #Architecture\n"
        "• 📊 Finance &amp; Accounting: #Finance_Accounting | 💳 FinTech: #FinTech_Banking\n"
        "• 👔 Management & HR: #Management_HR | 📣 Sales &amp; BD: #Sales_Marketing\n"
        "• 🎧 BPO &amp; Customer Support: #BPO_Support | 🗂️ Back Office &amp; Data Entry: #Back_Office\n"
        "• 💊 Healthcare &amp; Pharma: #Healthcare_Pharma | 🎓 EdTech: #EdTech_Teaching\n"
        "• ✍️ Media &amp; Content: #Media_Content | 🏭 Manufacturing: #Manufacturing_SupplyChain\n"
        "• ✈️ Logistics &amp; Aviation: #Logistics_Aviation | 🏨 Hospitality &amp; Retail: #Hospitality_Retail\n"
        "• ⚖️ Legal &amp; Compliance: #Legal_Compliance | 🌍 NGO &amp; Policy: #NGO_Policy\n"
        "• 🏠 Remote / WFH: #Remote_WFH | 🌱 Freshers &amp; Internships: #Freshers_Internships\n\n"
        "📝 <b>Govt Exam Mock Tests:</b> https://exams.geodemia.com\n"
        "📖 <b>Books:</b> https://books.geodemia.com | 📢 <b>Channel:</b> https://t.me/geodemia2024"
    )


def _format_job_block(idx: int, job: JobPosting) -> str:
    icon = "🏛️" if job.category.lower().startswith("gov") else "💻"
    cat_tag = "#Govt" if job.category.lower().startswith("gov") else "#Private"
    sub_tag = to_hashtag(job.subcategory)
    lines = [
        f"<b>{idx}. {icon} [{html.escape(job.category)} • {html.escape(job.subcategory)}] "
        f"{html.escape(job.title)}</b>"
    ]
    if job.organization:
        lines.append(f"🏢 <b>Org:</b> {html.escape(job.organization)}")
    for detail in job.details:
        lines.append(f"• {html.escape(detail)}")
    if job.apply_link:
        lines.append(f"🔗 <a href=\"{html.escape(job.apply_link)}\">Official Portal / Apply</a>")
    lines.append(f"🏷️ {cat_tag} {sub_tag}")
    return "\n".join(lines)


def format_jobs_messages(
    postings: list[JobPosting],
    now_ist: datetime | None = None,
    max_chars: int = 3800,
) -> list[str]:
    """Format JobPostings grouped by Govt and Private into Telegram HTML messages."""
    if not postings:
        return []

    ts = (now_ist or datetime.now(IST)).strftime("%d %b %Y • %I:%M %p IST")
    header = f"<b>💼 Geodemia Jobs — All-India Govt &amp; Private Openings</b>\n<i>{html.escape(ts)}</i>\n\n"
    footer = (
        "📝 <b>Govt Exam Prep &amp; Mock Tests:</b> https://exams.geodemia.com\n"
        "📖 <b>Books:</b> https://books.geodemia.com | 📢 <b>Channel:</b> https://t.me/geodemia2024"
    )

    govt_jobs = [j for j in postings if j.category.lower().startswith("gov")]
    private_jobs = [j for j in postings if not j.category.lower().startswith("gov")]

    blocks: list[str] = []
    counter = 1
    if govt_jobs:
        blocks.append(
            "<b>━━━ 🏛️ GOVERNMENT JOBS (Prep: https://exams.geodemia.com) ━━━</b>"
        )
        for job in govt_jobs:
            blocks.append(_format_job_block(counter, job))
            counter += 1

    if private_jobs:
        blocks.append("<b>━━━ 💻 PRIVATE &amp; CORPORATE JOBS ━━━</b>")
        for job in private_jobs:
            blocks.append(_format_job_block(counter, job))
            counter += 1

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
