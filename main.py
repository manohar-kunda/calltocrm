import json
import os
import re
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import httpx

from db import get_conn, get_sample_for_deals, init_db, reset_db
from llm import GeminiExtractionError, extract_call_updates
from risks import STAGE_WEIGHTS, compute_all_risks
from samples import match_sample_transcript
from schemas import (
    STAGES,
    ApproveCallRequest,
    CreateDealRequest,
    ProcessCallRequest,
    ToggleStepRequest,
)

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

DEFAULT_RATE_LIMIT_PER_HOUR = 100
PROCESS_RATE_WINDOW_SECONDS = 3600
_process_timestamps: deque[float] = deque()
_process_rate_lock = threading.Lock()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _get_rate_limit_per_hour() -> int:
    raw = (os.getenv("RATE_LIMIT_PER_HOUR") or "").strip()
    if not raw:
        return DEFAULT_RATE_LIMIT_PER_HOUR
    try:
        val = int(raw)
        return val if val > 0 else DEFAULT_RATE_LIMIT_PER_HOUR
    except ValueError:
        return DEFAULT_RATE_LIMIT_PER_HOUR


def _check_process_rate_limit() -> int | None:
    """Record a request if under limit; return the configured limit if exceeded, else None."""
    limit = _get_rate_limit_per_hour()
    now = time.monotonic()
    cutoff = now - PROCESS_RATE_WINDOW_SECONDS
    with _process_rate_lock:
        while _process_timestamps and _process_timestamps[0] <= cutoff:
            _process_timestamps.popleft()
        if len(_process_timestamps) >= limit:
            return limit
        _process_timestamps.append(now)
    return None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="CallToCRM — Sales Ops Intelligence", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _row_to_deal(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "account_name": row["account_name"],
        "contact_name": row["contact_name"],
        "contact_email": row["contact_email"],
        "stage": row["stage"],
        "amount": row["amount"],
        "close_date": row["close_date"],
        "last_contact_date": row["last_contact_date"],
        "budget_confirmed": row["budget_confirmed"],
        "decision_maker": row["decision_maker"],
        "timeline": row["timeline"],
        "next_steps": row["next_steps"],
        "ai_risk_notes": row["ai_risk_notes"],
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(
        str(STATIC_DIR / "index.html"),
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/api/samples")
def list_samples() -> dict[str, Any]:
    return {"samples": get_sample_for_deals()}


@app.get("/api/deals")
def list_deals() -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM deals ORDER BY COALESCE(amount, -1) DESC, id ASC").fetchall()
        step_counts = {
            r["deal_id"]: r["open_cnt"]
            for r in conn.execute(
                """
                SELECT fs.deal_id, COUNT(*) AS open_cnt
                FROM followup_steps fs
                JOIN call_logs cl ON cl.id = fs.call_log_id
                WHERE cl.status = 'APPROVED' AND fs.is_completed = 0
                GROUP BY fs.deal_id
                """
            ).fetchall()
        }

    risks_by_deal = {r.deal_id: r.model_dump() for r in compute_all_risks()}
    deals = []
    for row in rows:
        deal = _row_to_deal(row)
        deal["open_steps_count"] = step_counts.get(deal["id"], 0)
        deal["risk_flags"] = [risks_by_deal[deal["id"]]] if deal["id"] in risks_by_deal else []
        deals.append(deal)
    return {"deals": deals}


@app.post("/api/deals", status_code=201)
def create_deal(payload: CreateDealRequest) -> dict[str, Any]:
    account_name = re.sub(r"\s+", " ", payload.account_name).strip()
    contact_name = re.sub(r"\s+", " ", payload.contact_name).strip()
    contact_email = payload.contact_email.strip()

    if not account_name:
        raise HTTPException(status_code=400, detail="Company name is required.")
    if len(account_name) > 120:
        raise HTTPException(status_code=400, detail="Company name must be 120 characters or fewer.")
    if not contact_name:
        raise HTTPException(status_code=400, detail="Contact name is required.")
    if len(contact_name) > 120:
        raise HTTPException(status_code=400, detail="Contact name must be 120 characters or fewer.")
    if not contact_email or len(contact_email) > 254 or not _EMAIL_RE.match(contact_email):
        raise HTTPException(status_code=400, detail="Please enter a valid contact email address.")

    last_contact_date = date.today().isoformat()

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO deals (
                account_name, contact_name, contact_email, stage, amount,
                close_date, last_contact_date, budget_confirmed, decision_maker,
                timeline, next_steps, ai_risk_notes
            ) VALUES (?, ?, ?, 'Discovery', NULL, NULL, ?, NULL, ?, NULL, NULL, NULL)
            """,
            (account_name, contact_name, contact_email, last_contact_date, contact_name),
        )
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM deals WHERE id = ?", (new_id,)).fetchone()

    deal = _row_to_deal(row)
    deal["open_steps_count"] = 0
    deal["risk_flags"] = []
    return {"deal": deal}


@app.get("/api/risks")
def list_risks() -> dict[str, Any]:
    return {"risks": [r.model_dump() for r in compute_all_risks()]}


@app.post("/api/digest")
def generate_digest() -> dict[str, Any]:
    today_iso = date.today().isoformat()
    with get_conn() as conn:
        deal_rows = conn.execute("SELECT * FROM deals ORDER BY COALESCE(amount, -1) DESC, id ASC").fetchall()
        step_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_steps,
                COALESCE(SUM(CASE WHEN fs.is_completed = 1 THEN 1 ELSE 0 END), 0) AS completed_steps
            FROM followup_steps fs
            JOIN call_logs cl ON cl.id = fs.call_log_id
            WHERE cl.status = 'APPROVED'
            """
        ).fetchone()

    total_open_pipeline = 0.0
    weighted_pipeline = 0.0
    closed_won_total = 0.0
    open_count = 0

    for row in deal_rows:
        stage = row["stage"]
        amt = float(row["amount"] or 0.0)
        if stage == "Closed Won":
            closed_won_total += amt
        elif stage != "Closed Lost":
            open_count += 1
            total_open_pipeline += amt
            weighted_pipeline += amt * STAGE_WEIGHTS.get(stage, 0.0)

    total_steps = int(step_row["total_steps"] or 0)
    completed_steps = int(step_row["completed_steps"] or 0)
    pending_steps = total_steps - completed_steps

    top_risks = compute_all_risks()[:3]
    if top_risks:
        risk_lines = "\n".join(
            f"• *{r.account_name}* ({f'${r.amount:,.0f}' if r.amount is not None else '-'}, {r.severity}): {'; '.join(r.reasons)} → _{r.recommended_next_step}_"
            for r in top_risks
        )
    else:
        risk_lines = "• No open deals currently flagged at risk."

    digest_markdown = (
        f"*Weekly Sales Pipeline Digest ({today_iso})*\n\n"
        f"*Pipeline Summary*\n"
        f"• Open Pipeline ({open_count} deals): ${total_open_pipeline:,.0f}\n"
        f"• Weighted Forecast: ${weighted_pipeline:,.0f}\n"
        f"• Closed Won: ${closed_won_total:,.0f}\n\n"
        f"*Follow-Up Execution*\n"
        f"• Completed Steps: {completed_steps}/{total_steps} ({pending_steps} pending)\n\n"
        f"*Top Deals at Risk*\n"
        f"{risk_lines}"
    )

    webhook_url = (os.getenv("SLACK_WEBHOOK_URL") or "").strip()
    slack_configured = bool(webhook_url)
    slack_sent = False
    slack_status = "Slack not configured"

    if slack_configured:
        try:
            resp = httpx.post(webhook_url, json={"text": digest_markdown}, timeout=10.0)
            if 200 <= resp.status_code < 300:
                slack_sent = True
                slack_status = "Sent to Slack"
            else:
                slack_status = f"Slack webhook returned HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            slack_status = f"Slack request failed: {exc}"

    return {
        "digest": digest_markdown,
        "slack_configured": slack_configured,
        "slack_sent": slack_sent,
        "slack_status": slack_status,
        "metrics": {
            "total_open_pipeline": total_open_pipeline,
            "weighted_pipeline": weighted_pipeline,
            "closed_won_total": closed_won_total,
            "completed_steps": completed_steps,
            "pending_steps": pending_steps,
            "risk_count": len(top_risks),
        },
    }


@app.post("/api/calls/process")
def process_call(payload: ProcessCallRequest) -> JSONResponse:
    transcript = payload.transcript.strip()
    if len(transcript) < 20:
        raise HTTPException(status_code=400, detail="Transcript must be at least 20 characters.")

    with get_conn() as conn:
        deal_row = conn.execute("SELECT * FROM deals WHERE id = ?", (payload.deal_id,)).fetchone()
        if not deal_row:
            raise HTTPException(status_code=404, detail="Deal not found.")
        deal = _row_to_deal(deal_row)

    is_cached = False
    if payload.use_cached:
        cached = match_sample_transcript(payload.deal_id, transcript)
        if cached is None:
            raise HTTPException(
                status_code=400,
                detail="Cached example fallback only works with the built-in sample transcripts.",
            )
        extracted = cached
        is_cached = True
    else:
        exceeded_limit = _check_process_rate_limit()
        if exceeded_limit is not None:
            can_use_cached = match_sample_transcript(payload.deal_id, transcript) is not None
            return JSONResponse(
                status_code=429,
                content={
                    "detail": f"Rate limit reached: at most {exceeded_limit} call analyses per hour are allowed. Please wait a little while and try again.",
                    "can_use_cached_example": can_use_cached,
                },
            )
        try:
            extracted = extract_call_updates(deal, transcript)
        except GeminiExtractionError as exc:
            can_use_cached = match_sample_transcript(payload.deal_id, transcript) is not None
            return JSONResponse(
                status_code=502,
                content={
                    "detail": str(exc),
                    "can_use_cached_example": can_use_cached,
                },
            )

    extracted_dict = extracted.model_dump()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO call_logs (
                deal_id, transcript, summary, proposed_updates_json,
                followup_subject, followup_body, status, is_cached_example, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
            """,
            (
                deal["id"],
                transcript,
                extracted.summary,
                json.dumps(extracted_dict),
                extracted.followup_subject,
                extracted.followup_body,
                1 if is_cached else 0,
                _now_iso(),
            ),
        )
        call_log_id = cur.lastrowid

    return JSONResponse(
        status_code=200,
        content={
            "call_log_id": call_log_id,
            "is_cached_example": is_cached,
            "current_deal": deal,
            "extracted": extracted_dict,
        },
    )


@app.post("/api/calls/{call_id}/approve")
def approve_call(
    call_id: int,
    payload: Optional[ApproveCallRequest] = Body(default=None),
) -> dict[str, Any]:
    req = payload or ApproveCallRequest()

    with get_conn() as conn:
        call_row = conn.execute("SELECT * FROM call_logs WHERE id = ?", (call_id,)).fetchone()
        if not call_row:
            raise HTTPException(status_code=404, detail="Call log not found.")
        if call_row["status"] == "APPROVED":
            raise HTTPException(status_code=409, detail="Call has already been approved.")

        deal_row = conn.execute("SELECT * FROM deals WHERE id = ?", (call_row["deal_id"],)).fetchone()
        if not deal_row:
            raise HTTPException(status_code=404, detail="Parent deal not found.")

        extracted = json.loads(call_row["proposed_updates_json"])
        edited = req.edited_values or {}

        candidate_values = {
            "stage": edited.get("stage", extracted.get("proposed_stage")),
            "amount": edited.get("amount", extracted.get("proposed_amount")),
            "close_date": edited.get("close_date", extracted.get("proposed_close_date")),
            "budget_confirmed": edited.get("budget_confirmed", extracted.get("budget_confirmed")),
            "decision_maker": edited.get("decision_maker", extracted.get("decision_maker")),
            "timeline": edited.get("timeline", extracted.get("timeline")),
            "next_steps": edited.get("next_steps", extracted.get("next_steps")),
        }

        allowed_fields = (
            set(req.approved_fields)
            if req.approved_fields is not None
            else {k for k, v in candidate_values.items() if v is not None}
        )

        updates: dict[str, Any] = {}
        for field_name, val in candidate_values.items():
            if field_name not in allowed_fields:
                continue
            if val is None or (isinstance(val, str) and not val.strip()):
                continue
            if field_name == "stage":
                if val not in STAGES:
                    raise HTTPException(status_code=400, detail=f"Invalid stage: {val}")
                updates["stage"] = val
            elif field_name == "amount":
                try:
                    updates["amount"] = float(val)
                except (TypeError, ValueError) as exc:
                    raise HTTPException(status_code=400, detail="Invalid deal amount.") from exc
            else:
                updates[field_name] = str(val).strip()

        updates["last_contact_date"] = date.today().isoformat()
        if "risk_signal" in extracted:
            updates["ai_risk_notes"] = extracted.get("risk_signal")

        set_clause = ", ".join(f"{col} = ?" for col in updates.keys())
        conn.execute(
            f"UPDATE deals SET {set_clause} WHERE id = ?",
            [*updates.values(), deal_row["id"]],
        )

        final_subject = (
            req.followup_subject.strip()
            if req.followup_subject and req.followup_subject.strip()
            else call_row["followup_subject"]
        )
        final_body = (
            req.followup_body.strip()
            if req.followup_body and req.followup_body.strip()
            else call_row["followup_body"]
        )

        conn.execute(
            """
            UPDATE call_logs
            SET status = 'APPROVED', followup_subject = ?, followup_body = ?
            WHERE id = ?
            """,
            (final_subject, final_body, call_id),
        )

        raw_steps = (
            [s.model_dump() for s in req.action_steps]
            if req.action_steps is not None
            else (extracted.get("action_steps") or [])
        )
        steps_to_insert = []
        for idx, step in enumerate(raw_steps, start=1):
            desc = str(step.get("description") or "").strip()
            if not desc:
                continue
            due = step.get("due_date")
            due_clean = str(due).strip() if due else None
            steps_to_insert.append(
                (call_id, deal_row["id"], idx, desc, due_clean, 0, None)
            )

        if steps_to_insert:
            conn.executemany(
                """
                INSERT INTO followup_steps (
                    call_log_id, deal_id, step_order, description, due_date, is_completed, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                steps_to_insert,
            )

        updated_deal = _row_to_deal(
            conn.execute("SELECT * FROM deals WHERE id = ?", (deal_row["id"],)).fetchone()
        )

    return {
        "status": "approved",
        "call_log_id": call_id,
        "deal": updated_deal,
        "steps_created": len(steps_to_insert),
    }


@app.get("/api/followups")
def list_followups() -> dict[str, Any]:
    with get_conn() as conn:
        logs = conn.execute(
            """
            SELECT
                cl.id, cl.deal_id, cl.summary, cl.followup_subject, cl.followup_body,
                cl.is_cached_example, cl.created_at,
                d.account_name, d.contact_name, d.contact_email, d.stage
            FROM call_logs cl
            JOIN deals d ON d.id = cl.deal_id
            WHERE cl.status = 'APPROVED'
            ORDER BY cl.created_at DESC, cl.id DESC
            """
        ).fetchall()

        step_rows = conn.execute(
            """
            SELECT id, call_log_id, deal_id, step_order, description, due_date, is_completed, completed_at
            FROM followup_steps
            ORDER BY step_order ASC, id ASC
            """
        ).fetchall()

    steps_by_call: dict[int, list[dict[str, Any]]] = {}
    for s in step_rows:
        steps_by_call.setdefault(s["call_log_id"], []).append(
            {
                "id": s["id"],
                "step_order": s["step_order"],
                "description": s["description"],
                "due_date": s["due_date"],
                "is_completed": bool(s["is_completed"]),
                "completed_at": s["completed_at"],
            }
        )

    followups = []
    for log in logs:
        steps = steps_by_call.get(log["id"], [])
        completed_count = sum(1 for st in steps if st["is_completed"])
        followups.append(
            {
                "id": log["id"],
                "deal_id": log["deal_id"],
                "account_name": log["account_name"],
                "contact_name": log["contact_name"],
                "contact_email": log["contact_email"],
                "stage": log["stage"],
                "summary": log["summary"],
                "followup_subject": log["followup_subject"],
                "followup_body": log["followup_body"],
                "is_cached_example": bool(log["is_cached_example"]),
                "created_at": log["created_at"],
                "completed_count": completed_count,
                "total_count": len(steps),
                "steps": steps,
            }
        )
    return {"followups": followups}


@app.patch("/api/followups/steps/{step_id}")
def toggle_followup_step(step_id: int, payload: ToggleStepRequest) -> dict[str, Any]:
    with get_conn() as conn:
        step = conn.execute("SELECT * FROM followup_steps WHERE id = ?", (step_id,)).fetchone()
        if not step:
            raise HTTPException(status_code=404, detail="Follow-up step not found.")

        completed_val = 1 if payload.is_completed else 0
        completed_at = _now_iso() if payload.is_completed else None

        # Override 6: Checking a follow-up step must NOT change deals.last_contact_date.
        conn.execute(
            "UPDATE followup_steps SET is_completed = ?, completed_at = ? WHERE id = ?",
            (completed_val, completed_at, step_id),
        )

        sibling_rows = conn.execute(
            "SELECT is_completed FROM followup_steps WHERE call_log_id = ?",
            (step["call_log_id"],),
        ).fetchall()

    total_count = len(sibling_rows)
    completed_count = sum(1 for r in sibling_rows if r["is_completed"])

    return {
        "step": {
            "id": step_id,
            "call_log_id": step["call_log_id"],
            "is_completed": payload.is_completed,
            "completed_at": completed_at,
        },
        "completed_count": completed_count,
        "total_count": total_count,
    }


@app.post("/api/reset")
def reset_demo_data() -> dict[str, Any]:
    reset_db()
    with get_conn() as conn:
        deals_count = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
    return {"status": "reset", "deals_count": deals_count}


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
