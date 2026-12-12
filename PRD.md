# Product Requirements Document (PRD) & Software Requirements Specification (SRS)

## Project: Automated Sales Ops Intelligence & CRM Sync (1-Hour Hackathon MVP)

## 1. Product Requirements Document (PRD)

### 1.1 Product Vision & Scope Cut

Transform raw sales call transcripts into structured CRM updates, actionable follow-up checklists, deals-at-risk flags, and a weekly pipeline digest inside a single self-contained web application—eliminating multi-app OAuth setup while demonstrating full end-to-end intelligence.

**Scope Decisions:**

- **Cut (Out of Scope for 1-Hour Build):** Zoom/Gong webhooks, Gmail/Outlook OAuth drafts, Salesforce/HubSpot OAuth, Celery/Redis task queues, interactive Slack modals.

- **Kept (High Demo Impact):**
  1. **Paste/Upload Transcript → Instant CRM Extraction:** Extracts BANT/MEDDIC fields, stage changes, and next steps with one-click **Approve & Apply** to a built-in SQLite CRM.

  2. **Follow-Up Center & Interactive Execution Checklists:** Generates ready-to-copy follow-up emails and breaks down every post-call follow-up into individual, checkable action steps so reps can track and record completion directly in the app.

  3. **Live Deals-at-Risk Engine:** Automatically flags stalled, slipping, or negative-sentiment deals with prescriptive next steps.

  4. **One-Click Pipeline Digest (UI + Optional Slack Webhook):** Generates a formatted executive digest on screen and optionally pushes it to a single Slack Incoming Webhook URL.

### 1.2 Target Outcomes & 3-Minute Demo Flow

1. **Outcome 1 — Zero-Friction CRM Hygiene:** User pastes a messy sales call transcript; within 5 seconds, the system displays extracted deal updates (`Stage`, `Amount`, `Budget`, `Timeline`, `Objections`) alongside current CRM values for one-click approval.

2. **Outcome 2 — Trackable Follow-Up Execution:** Approving a call creates an entry in the **Follow-Ups Tracker**, displaying the tailored follow-up email alongside an itemized checklist of required user steps (e.g., _"Send pricing deck"_, _"Confirm procurement timeline"_, _"Schedule technical deep-dive"_). The user checks off each step as completed, persisting progress in real time.

3. **Outcome 3 — Proactive Risk Detection:** Viewing the pipeline or applying a call immediately highlights at-risk deals (e.g., _"Stalled > 7 days"_, _"No economic buyer"_, _"Competitor mentioned"_) with concrete next actions.

4. **Outcome 4 — Executive Digest:** Clicking **Generate Weekly Digest** compiles pipeline totals, wins, follow-up completion status, and top risks into a clean report (and posts to Slack if `SLACK_WEBHOOK_URL` is configured).

### 1.3 Functional Requirements

- **FR-1 (Built-in Mini-CRM):** Pre-seeded on startup with 5 realistic deals across stages (`Discovery`, `Proposal`, `Negotiation`, `Closed Won`) and sample pending follow-up checklists so the dashboard is immediately populated.

- **FR-2 (Call Processing):** Accept raw text transcript + selected `deal_id`, extract structured JSON via LLM (including an itemized list of discrete follow-up steps), store a pending update proposal, and generate a follow-up email.

- **FR-3 (Human-in-the-Loop Apply):** User reviews proposed field diffs (`old_value` → `new_value`) and clicks **Approve** to commit changes to the database, log a call note, and publish the follow-up item with its step-by-step checklist.

- **FR-4 (Follow-Ups List & Step-by-Step Checklist Recording):** Provide a dedicated **Follow-Ups** view listing all active and completed follow-ups by deal. Expanding or viewing a follow-up displays the generated email draft and every discrete action step with interactive checkboxes; checking/unchecking a step immediately persists its completion state (`is_completed`, `completed_at`) and updates overall follow-up progress (e.g., `2/4 steps completed`).

- **FR-5 (Deterministic + AI Risk Flagging):** Evaluate every open deal on load/update for inactivity (`days_since_last_contact > 7`), close-date slippage (`close_date <= today + 5 days`), incomplete overdue follow-up steps, and transcript risk signals (`sentiment == "negative"` or unresolved objections).

- **FR-6 (Pipeline Digest):** Aggregate total pipeline, weighted forecast, closed-won value, pending follow-up steps, and top 3 at-risk deals into Markdown/Slack format, with an optional `POST` to `SLACK_WEBHOOK_URL`.

## 2. Software Requirements Specification (SRS) — Coding-Agent Ready

### 2.1 System Architecture & Tech Stack

- **Runtime:** Python 3.11+

- **Backend & UI Serving:** FastAPI (`main.py`) serving REST JSON endpoints + a single static HTML/Tailwind/Vanilla JS frontend (`static/index.html`) — zero Node/npm build step required.

- **Database:** SQLite (`sales_ops.db`) via built-in `sqlite3`.

- **LLM Client:** `google-genai` (using `gemini-2.5-flash` with `response_schema` for guaranteed structured JSON output).

- **Third-Party Integrations:** **0 required** (1 optional `SLACK_WEBHOOK_URL` environment variable via `httpx`).

### 2.2 Project Directory Structure

```
sales-ops-mvp/
├── main.py              # FastAPI app, DB init/seed, LLM service, risk engine, routes
├── schemas.py           # Pydantic request/response & LLM structured output schemas
├── static/
│   └── index.html       # Single-page Tailwind CSS + Vanilla JS dashboard
├── requirements.txt     # fastapi, uvicorn, pydantic, google-genai, httpx
└── .env.example         # GEMINI_API_KEY, SLACK_WEBHOOK_URL (optional)

```

### 2.3 Database Schema (SQLite)

#### Table: `deals`

| Column              | Type      | Constraints / Notes                                                       |
| ------------------- | --------- | ------------------------------------------------------------------------- |
| `id`                | `INTEGER` | `PRIMARY KEY AUTOINCREMENT`                                               |
| `account_name`      | `TEXT`    | `NOT NULL` (e.g., `"Acme Corp"`)                                          |
| `contact_name`      | `TEXT`    | `NOT NULL`                                                                |
| `contact_email`     | `TEXT`    | `NOT NULL`                                                                |
| `stage`             | `TEXT`    | Enum: `Discovery`, `Proposal`, `Negotiation`, `Closed Won`, `Closed Lost` |
| `amount`            | `REAL`    | Deal value in USD                                                         |
| `close_date`        | `TEXT`    | ISO date `YYYY-MM-DD`                                                     |
| `last_contact_date` | `TEXT`    | ISO date `YYYY-MM-DD`                                                     |
| `budget_confirmed`  | `TEXT`    | Extracted BANT field                                                      |
| `decision_maker`    | `TEXT`    | Extracted BANT/MEDDIC field                                               |
| `timeline`          | `TEXT`    | Extracted BANT field                                                      |
| `next_steps`        | `TEXT`    | Summary of agreed action items                                            |
| `ai_risk_notes`     | `TEXT`    | Latest transcript-derived risk signal (nullable)                          |

#### Table: `call_logs`

| Column                  | Type      | Constraints / Notes                            |
| ----------------------- | --------- | ---------------------------------------------- |
| `id`                    | `INTEGER` | `PRIMARY KEY AUTOINCREMENT`                    |
| `deal_id`               | `INTEGER` | `FOREIGN KEY REFERENCES deals(id)`             |
| `transcript`            | `TEXT`    | Raw input text                                 |
| `summary`               | `TEXT`    | LLM bullet summary                             |
| `proposed_updates_json` | `TEXT`    | JSON string of extracted field updates & steps |
| `followup_subject`      | `TEXT`    | Generated email subject                        |
| `followup_body`         | `TEXT`    | Generated email body                           |
| `status`                | `TEXT`    | `PENDING` or `APPROVED`                        |
| `created_at`            | `TEXT`    | ISO timestamp                                  |

#### Table: `followup_steps`

| Column         | Type      | Constraints / Notes                              |
| -------------- | --------- | ------------------------------------------------ |
| `id`           | `INTEGER` | `PRIMARY KEY AUTOINCREMENT`                      |
| `call_log_id`  | `INTEGER` | `FOREIGN KEY REFERENCES call_logs(id)`           |
| `deal_id`      | `INTEGER` | `FOREIGN KEY REFERENCES deals(id)`               |
| `step_order`   | `INTEGER` | `NOT NULL` (1-based display sequence)            |
| `description`  | `TEXT`    | `NOT NULL` (Actionable step for user to execute) |
| `due_date`     | `TEXT`    | Optional ISO date `YYYY-MM-DD`                   |
| `is_completed` | `INTEGER` | `0` (unchecked) or `1` (checked), default `0`    |
| `completed_at` | `TEXT`    | ISO timestamp when checked, `NULL` if unchecked  |

### 2.4 Pydantic Schemas (`schemas.py`)

```
from typing import Literal, Optional
from pydantic import BaseModel, Field


class ExtractedFollowUpStep(BaseModel):
    description: str = Field(
        description="Single concrete action item the sales rep must complete"
    )
    due_date: Optional[str] = Field(
        default=None, description="Suggested ISO YYYY-MM-DD due date if mentioned"
    )


class CallExtractionResult(BaseModel):
    summary: str = Field(description="3 concise bullet points summarizing the call")
    proposed_stage: Optional[
        Literal["Discovery", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]
    ] = None
    proposed_amount: Optional[float] = None
    proposed_close_date: Optional[str] = Field(
        default=None, description="ISO YYYY-MM-DD if mentioned"
    )
    budget_confirmed: Optional[str] = None
    decision_maker: Optional[str] = None
    timeline: Optional[str] = None
    next_steps: str = Field(description="High-level summary of agreed next steps")
    action_steps: list[ExtractedFollowUpStep] = Field(
        description="Ordered list of 2-5 granular checklist items for the rep to complete"
    )
    sentiment: Literal["positive", "neutral", "negative"]
    risk_signal: Optional[str] = Field(
        default=None,
        description="Specific objection, competitor mention, or blocker; null if none",
    )
    followup_subject: str
    followup_body: str


class ProcessCallRequest(BaseModel):
    deal_id: int
    transcript: str


class ToggleStepRequest(BaseModel):
    is_completed: bool


class RiskFlag(BaseModel):
    deal_id: int
    account_name: str
    amount: float
    severity: Literal["HIGH", "MEDIUM"]
    reasons: list[str]
    recommended_next_step: str

```

### 2.5 REST API Specifications (`main.py`)

1. **`GET /api/deals`**
   - **Action:** Returns all deals sorted by `amount DESC`, automatically calculating and attaching live `risk_flags` and `open_steps_count` for each open deal.

2. **`POST /api/calls/process`**
   - **Input:** `ProcessCallRequest` (`deal_id`, `transcript`).

   - **Action:** Fetches current deal context from SQLite, calls Gemini (`gemini-2.5-flash`) with `response_schema=CallExtractionResult`, inserts a `PENDING` record into `call_logs`, and returns `call_log_id`, `current_deal`, and `extracted` payload (including `action_steps`).

3. **`POST /api/calls/{call_id}/approve`**
   - **Action:** Reads `proposed_updates_json` from `call_logs`, updates non-null fields on `deals`, sets `last_contact_date` to today (`YYYY-MM-DD`), sets `ai_risk_notes` from `risk_signal`, inserts each item from `action_steps` into `followup_steps` (`is_completed = 0`), and marks `call_logs.status = 'APPROVED'`.

4. **`GET /api/followups`**
   - **Action:** Returns all `APPROVED` call follow-ups joined with `deals` (`account_name`, `contact_name`, `contact_email`, `stage`), ordered by `created_at DESC`. Each follow-up object includes `followup_subject`, `followup_body`, `summary`, `completed_count`, `total_count`, and an ordered `steps` array (`id`, `step_order`, `description`, `due_date`, `is_completed`, `completed_at`).

5. **`PATCH /api/followups/steps/{step_id}`**
   - **Input:** `ToggleStepRequest` (`is_completed: bool`).

   - **Action:** Updates `followup_steps` setting `is_completed = 1` and `completed_at = now_iso()` (or `0` and `NULL` if unchecked). Also updates the parent deal's `last_contact_date` to today when a step is checked off, and returns the updated step and parent follow-up progress counts.

6. **`GET /api/risks`**
   - **Action:** Runs deterministic + AI risk evaluation across all deals where `stage NOT IN ('Closed Won', 'Closed Lost')`:
     - If `(today - last_contact_date).days > 7` → `HIGH` risk: _"No contact in X days"_ + next step _"Send value-add check-in with calendar slots"_.

     - If `(close_date - today).days <= 5` and `stage != 'Negotiation'` → `HIGH` risk: _"Close date within 5 days but still in {stage}"_ + next step _"Confirm procurement timeline or push close date"_.

     - If `ai_risk_notes` is present → `MEDIUM`/`HIGH` risk: surfaces transcript blocker + next step _"Address blocker directly with decision maker"_.

7. **`POST /api/digest`**
   - **Action:** Computes `total_open_pipeline`, `weighted_pipeline` (`Discovery`: 20%, `Proposal`: 50%, `Negotiation`: 80%), `closed_won_total`, pending vs. completed follow-up step counts, and top 3 `RiskFlag` items. Formats a clean digest string. If `SLACK_WEBHOOK_URL` is set in environment, sends `{"text": digest_markdown}` via `httpx.post` and returns `{"digest": ..., "slack_sent": True/False}`.

### 2.6 Frontend UI Requirements (`static/index.html`)

Build a single-page dashboard using Tailwind CSS CDN (`https://cdn.tailwindcss.com`) with 4 clear sections:

1. **Top KPI Bar:** Total Open Pipeline, Weighted Forecast, Closed Won, Open Follow-Up Steps (`completed / total`), and Deals-at-Risk Count.

2. **Left Column — Call Notes Processor:**
   - Dropdown to select an existing Deal + button to **"Load Sample Call Transcript"** (for instant 1-click live demo).

   - Textarea for transcript + **"Analyze Call"** button.

   - Result Card showing: Side-by-side CRM field diffs (`Old` → `New`), preview of extracted follow-up checklist items, **"Approve & Update CRM"** button, and the generated **Follow-Up Email** box with a **"Copy Email"** button.

3. **Right Column (Top) — Follow-Ups & Execution Checklists:**
   - **Follow-Ups List:** Displays all logged follow-ups grouped by deal with a progress badge (e.g., `1/3 Done`) and completion bar.

   - **Follow-Up Detail Drawer / Accordion:** Clicking any follow-up expands its full detail view containing:
     - **Interactive Action Checklist:** Every step listed with a clickable checkbox; checking/unchecking immediately fires `PATCH /api/followups/steps/{step_id}`, strikes through completed steps, records the completion timestamp, and updates the progress bar.

     - **Email Template & Copy Button:** Quick access to the follow-up email subject/body with one-click copy.

4. **Right Column (Bottom) — Deals-at-Risk, Pipeline Table & Weekly Digest:**
   - **Deals-at-Risk Panel:** Highlighted red/amber cards showing flagged deals, risk reasons, and prescriptive next steps.

   - **Live CRM Deals Table:** Displays all deals, BANT fields, and stage badges (updates immediately upon approving a call).

   - **Weekly Digest Panel:** **"Generate Weekly Pipeline Digest"** button displaying the formatted summary and a **"Send to Slack"** status badge.

## 3. 60-Minute Hackathon Execution Plan

| Time Window       | Milestone            | Deliverable                                                                                                                                                                                                               |
| ----------------- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **00:00 – 00:10** | Setup & DB Seed      | Create project files, install dependencies, write SQLite schema (`deals`, `call_logs`, `followup_steps`) + 5 pre-seeded deals and 2 pre-seeded follow-up checklists so all panels render data immediately.                |
| **00:10 – 00:25** | LLM Extraction & API | Implement `schemas.py`, Gemini structured extraction endpoint (`/api/calls/process`), CRM commit + step creation endpoint (`/api/calls/{id}/approve`), and step toggle endpoint (`PATCH /api/followups/steps/{step_id}`). |
| **00:25 – 00:40** | Risk Engine & Digest | Implement `/api/risks` rules + `/api/digest` aggregator (including follow-up step metrics) with optional `SLACK_WEBHOOK_URL` POST.                                                                                        |
| **00:40 – 00:55** | Single-Page UI       | Build `static/index.html` with Tailwind CDN, sample transcript loader, diff approval card, interactive Follow-Ups list & step checklists, risk cards, and digest viewer.                                                  |
| **00:55 – 01:00** | End-to-End Dry Run   | Test full demo loop: inspect initial risks → load sample transcript → approve CRM diff → open Follow-Up detail and check off steps → generate weekly digest.                                                              |
