<p align="center">
  <img src="banner.svg" width="100%" alt="NOVA Job Hunter AI v5 — autonomous job hunting agent with Gmail alerts, CV scoring and 80%+ auto-apply" />
</p>

# NOVA — Autonomous Job Hunter AI (v5)

**NOVA** is an automated AI job-hunting agent built in **Python** with a **Streamlit Command Centre**. It reads job-alert emails from Gmail, parses and de-duplicates every opening, scores each role against your CV, and applies automatically to the strongest matches — while keeping you in control through a live dashboard, audit trails and voice/UI alerts.

> **No scraping. No Selenium. No Playwright.** NOVA only uses the official Gmail API, documented public job APIs and publisher-approved RSS feeds. Credentials and personal data never leave your machine.

---

## Overview

Job hunting is repetitive: the same alerts arrive every day, the same roles get re-posted, and tailoring an application takes time. NOVA turns that into a passive background loop:

1. **Ingest** — Gmail alerts from LinkedIn, Indeed, Rozee.pk, Mustakbil.com, Bayt.com and Glassdoor.
2. **Parse & normalise** — extract title, company, location, description and source from every email.
3. **Score** — compare each job against your CV and skills, with an offline heuristic scorer and optional Gemini scoring.
4. **Route** — strong matches go to auto-apply; non-core community roles go to a separate **Jobs for Others** board.
5. **Apply & log** — send tailored applications through the Gmail API and keep a complete audit trail in SQLite.

Everything is visible in one dark, professional **Command Centre** dashboard.

---

## Screenshots

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/overview.png" alt="NOVA Command Centre overview with live monitoring and activity metrics" /><br/>
      <sub><b>Command Centre</b> — live monitoring, auto-apply status, approvals and today's activity.</sub>
    </td>
    <td width="50%">
      <img src="docs/screenshots/job-search.png" alt="NOVA job search page with role, location and source filters" /><br/>
      <sub><b>Job Search</b> — discover roles by title, category, location and source, scored against your CV.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/jobs-for-others.png" alt="NOVA Jobs for Others board for community roles that are never auto-applied" /><br/>
      <sub><b>Jobs for Others</b> — Driver, Office Boy, Security Guard and similar roles, with WhatsApp-ready summaries and <b>no auto-apply</b>.</sub>
    </td>
    <td width="50%">
      <img src="docs/screenshots/auto-apply.png" alt="NOVA auto-apply page with approval bands and recent automatic applications" /><br/>
      <sub><b>Auto-Apply</b> — approval bands, score-and-apply actions and a log of recent automatic applications.</sub>
    </td>
  </tr>
</table>

---

## Key Features

### Automated Gmail Alert Ingestion
Connects through **Gmail OAuth 2.0** (`gmail.readonly` + `gmail.send`) and continuously monitors job-portal alerts from **LinkedIn, Indeed, Rozee.pk, Mustakbil.com, Bayt.com and Glassdoor**. Incremental sync means every email is parsed exactly once, with retries and backoff for transient failures.

### Smart Location & Role Filtering
Enforces strict location targeting (for example **Karachi, Pakistan**) and scores every opportunity against the user's CV, skills and career preferences. Low-confidence emails are flagged for review instead of being guessed at.

### 80%+ Threshold Auto-Apply
Automatically tailors and sends applications for high-match roles (**match score ≥ 80%**). Non-core community roles — **Driver, Office Boy, Graphic Designer, Packing Helper** and similar — are routed to a dedicated **Jobs for Others** board with WhatsApp-ready shareable summaries and are **never auto-applied**.

### Live Monitoring & Voice/UI Alerts
Runs passive background cycles **every 300 seconds**, with full audit trails in **Email History**, **Application History** and **Processing Status**. In-app notifications and optional voice alerts keep the operator informed without staring at the dashboard.

### Command Centre Dashboard
A Streamlit app covering overview metrics, agent chat, WhatsApp groups, job search, jobs for others, applications, notifications, email history, processing status, monitoring, career profile, settings and Excel export.

---

## How It Works

```mermaid
flowchart LR
  G["Gmail job alerts<br/>LinkedIn · Indeed · Rozee<br/>Mustakbil · Bayt · Glassdoor"] --> P["Parser &amp; normaliser"]
  P --> D[("SQLite<br/>jobs · history · logs")]
  P --> S["CV matcher &amp; scorer"]
  S -->|"match ≥ 80%"| A["Tailored auto-apply"]
  S -->|"community roles"| O["Jobs for Others<br/>WhatsApp-ready summary"]
  A --> D
  O --> D
  D --> U["Streamlit Command Centre"]
```

**Application safety:** every automated send is logged with the job, recipient, CV version and status. Applications are de-duplicated, and the **Jobs for Others** audience is structurally excluded from the send pipeline.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.11 |
| Dashboard | Streamlit, Pandas |
| Email | Gmail API v1, OAuth 2.0 (`readonly` + `send`) |
| AI scoring | Google Gemini (optional) + offline heuristic scorer |
| Storage | SQLite via SQLAlchemy 2.0 |
| Parsing | BeautifulSoup, Feedparser, pypdf |
| Discovery | Documented job APIs + publisher-approved RSS feeds |
| Testing | pytest, pytest-mock |
| Desktop | PySide6 launcher + Windows `.bat` scripts |

---

## Project Structure

```text
nova-job-hunter-ai/
├── main.py                  # CLI entry point (auth, collect, search, stats, demo)
├── desktop_app.py           # Desktop launcher shell
├── run.bat                  # One-click Streamlit dashboard launcher
├── launch_native.bat        # Native desktop launcher
├── requirements.txt
├── .env.example             # Safe template — copy to .env
├── banner.svg
├── config/
│   ├── nova.example.ini     # Safe template — copy to nova.ini
│   ├── settings.py          # Typed settings loader
│   └── loader.py
├── core/                    # Parsing, matching, scoring, auto-apply, categories
├── database/                # SQLAlchemy models and repositories
├── dashboard/               # Streamlit Command Centre and views
├── discovery/               # API + RSS job discovery providers
├── integrations/            # Gmail and Gemini clients, desktop notifications
├── tests/                   # Unit and integration tests
├── assets/                  # Application icon
├── docs/screenshots/        # Curated portfolio screenshots
└── README.md
```

> `data/`, `logs/`, `config/nova.ini`, `credentials.json` and `token.json` are created locally at runtime and are **excluded from version control**.

---

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/adilkhattak42201-del/nova-job-hunter-ai.git
cd nova-job-hunter-ai
```

### 2. Create a virtual environment

**Windows (PowerShell / CMD):**

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**macOS / Linux:**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure the app

```bat
copy .env.example .env
copy config\nova.example.ini config\nova.ini
```

Open `.env` (or `config/nova.ini`) and fill in your own values:

- `NOVA_CV_PATH` — path to your CV (PDF or text)
- `GEMINI_API_KEY` — optional; leave blank to use the offline scorer
- `NOVA_APPLICANT_NAME`, `NOVA_APPLICANT_EMAIL`
- `NOVA_GITHUB_URL`, `NOVA_LINKEDIN_URL`
- `NOVA_DISCOVERY_LOCATION` — e.g. `Karachi, Pakistan`

### 4. Set up Google Cloud / Gmail OAuth

1. Create a project in [Google Cloud Console](https://console.cloud.google.com/).
2. Enable the **Gmail API**.
3. Configure the **OAuth consent screen** and add yourself as a test user.
4. Create an **OAuth client ID → Desktop app**, then download the JSON.
5. Save it as `credentials.json` in the project root.
6. Run the consent flow:

```bat
python main.py auth
```

The refresh token is stored locally in `data/token.json` and is never committed.

### 5. Run the dashboard

```bat
run.bat
```

Or start Streamlit directly:

```bat
.venv\Scripts\python.exe -m streamlit run dashboard\app.py
```

Dashboard: **http://localhost:8501**

---

## CLI Reference

```text
python main.py auth       Run the Gmail OAuth 2.0 consent flow
python main.py collect    Collect job emails from Gmail
python main.py search     Discover jobs from APIs and RSS feeds
python main.py stats      Show database statistics
python main.py history    Show email processing history
python main.py show       List stored jobs
python main.py demo       Parse bundled sample emails offline
```

---

## Testing

```bat
.venv\Scripts\python.exe -m pytest
```

The test suite covers parsing, normalisation, de-duplication, scoring, categories, database repositories, dashboard data and notification behaviour.

---

## Privacy & Security

This is a **public, portfolio-safe** repository. It intentionally contains:

- **No** OAuth client secrets or tokens
- **No** `.env`, `config/nova.ini` or API keys
- **No** SQLite databases, logs or application history
- **No** CVs, resumes or personal documents
- **No** personal email addresses in tracked source files

All sensitive paths are protected by `.gitignore`:

```text
credentials.json
token.json
data/
*.db  *.sqlite  *.sqlite3
.env  .env.*        (only .env.example is tracked)
logs/  *.log
*.pdf  *.doc  *.docx
.venv/  venv/  __pycache__/  *.pyc
_dbg*.py
config/nova.ini
```

> If you fork NOVA, keep your own `credentials.json`, `token.json`, `.env` and `data/` directory private.

---

## Roadmap

- [x] Gmail alert ingestion with incremental sync
- [x] Parsing, normalisation and de-duplication
- [x] CV scoring with offline + Gemini modes
- [x] 80%+ auto-apply with audit trail
- [x] Jobs for Others board (never auto-applied)
- [x] Streamlit Command Centre + background monitoring
- [ ] Richer application analytics
- [ ] Additional regional job providers

---

## Author

**Muhammad Adil** — AI & Data Science engineer building automation, voice agents and data products.

- GitHub: [@adilkhattak42201-del](https://github.com/adilkhattak42201-del)
- LinkedIn: [muhammad-adil-744b2a35a](https://www.linkedin.com/in/muhammad-adil-744b2a35a/)

---

<p align="center"><sub>NOVA Job Hunter AI · v5 · Built with Python, Streamlit and the Gmail API</sub></p>
