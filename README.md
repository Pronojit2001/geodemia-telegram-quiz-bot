# Telegram Exam Preparation Bot (Hourly World Current Affairs + 50+ Daily GK Quizzes)

Automated Telegram group/channel bot built for competitive exam preparation (UPSC, SSC, Banking, State PSC, Defence):

1. **Hourly World Current Affairs (`--mode news`)**:
   - Runs **every 1 hour, 24/7** via GitHub Actions (`.github/workflows/hourly_news.yml`).
   - Fetches global & national RSS feeds, filters out already-posted items, and summarizes only **exam-relevant** news with key facts & exam focus.
2. **Twice-Daily Anonymous GK Quizzes (`--mode gk`)**:
   - Runs **twice daily** at **08:00 AM IST** (`02:30 UTC`) and **06:00 PM IST** (`12:30 UTC`) via `.github/workflows/daily_gk_quiz.yml`.
   - Generates & fact-checks **50+ General Knowledge** multiple-choice questions per run in batches.
   - Posts as **anonymous native Telegram Quiz Polls** (`is_anonymous=true`): users get instant 👍 feedback when right, or see the highlighted **correct answer + explanation** when wrong.

## GitHub Actions Setup (1-Year Continuous Operation)

1. Push this folder to a GitHub repository.
2. Under **Settings → Secrets and variables → Actions → New repository secret**, add:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `GEMINI_API_KEY` (or `OPENAI_API_KEY`)
3. Open the **Actions** tab to manually trigger or monitor both workflows.

> **Important for 1-Year Continuous Runs on GitHub**: GitHub automatically pauses scheduled workflows if a repository has **no commits for 60 days**. Either make a small commit once every 2 months (e.g. via a keepalive action or README edit), or click **Enable workflow** in the Actions tab if GitHub sends a reminder email.

## Local Testing

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env

# Preview hourly news digest without posting (set DRY_RUN=true in .env)
python -m src.main --mode news

# Preview 50-question GK quiz without posting (set DRY_RUN=true in .env)
python -m src.main --mode gk
```

Run tests:

```powershell
pytest -v
```
