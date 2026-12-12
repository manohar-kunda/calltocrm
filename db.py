import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Iterator

from samples import get_sample_transcripts


def get_db_path() -> str:
    return os.getenv("DB_PATH", "sales_ops.db")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS deals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_name TEXT NOT NULL,
                contact_name TEXT NOT NULL,
                contact_email TEXT NOT NULL,
                stage TEXT NOT NULL,
                amount REAL,
                close_date TEXT,
                last_contact_date TEXT NOT NULL,
                budget_confirmed TEXT,
                decision_maker TEXT,
                timeline TEXT,
                next_steps TEXT,
                ai_risk_notes TEXT
            );

            CREATE TABLE IF NOT EXISTS call_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                deal_id INTEGER NOT NULL,
                transcript TEXT NOT NULL,
                summary TEXT NOT NULL,
                proposed_updates_json TEXT NOT NULL,
                followup_subject TEXT NOT NULL,
                followup_body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                is_cached_example INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (deal_id) REFERENCES deals(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS followup_steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_log_id INTEGER NOT NULL,
                deal_id INTEGER NOT NULL,
                step_order INTEGER NOT NULL,
                description TEXT NOT NULL,
                due_date TEXT,
                is_completed INTEGER NOT NULL DEFAULT 0,
                completed_at TEXT,
                FOREIGN KEY (call_log_id) REFERENCES call_logs(id) ON DELETE CASCADE,
                FOREIGN KEY (deal_id) REFERENCES deals(id) ON DELETE CASCADE
            );
            """
        )
        # Ensure column exists if upgrading an older local DB
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(call_logs)").fetchall()]
        if "is_cached_example" not in cols:
            conn.execute("ALTER TABLE call_logs ADD COLUMN is_cached_example INTEGER NOT NULL DEFAULT 0")

        # Migrate older deals table if amount/close_date were NOT NULL
        deal_cols = {r["name"]: dict(r) for r in conn.execute("PRAGMA table_info(deals)").fetchall()}
        if deal_cols.get("amount", {}).get("notnull") or deal_cols.get("close_date", {}).get("notnull"):
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.executescript(
                """
                CREATE TABLE deals_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_name TEXT NOT NULL,
                    contact_name TEXT NOT NULL,
                    contact_email TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    amount REAL,
                    close_date TEXT,
                    last_contact_date TEXT NOT NULL,
                    budget_confirmed TEXT,
                    decision_maker TEXT,
                    timeline TEXT,
                    next_steps TEXT,
                    ai_risk_notes TEXT
                );
                INSERT INTO deals_new SELECT * FROM deals;
                DROP TABLE deals;
                ALTER TABLE deals_new RENAME TO deals;
                """
            )
            conn.execute("PRAGMA foreign_keys = ON")

    seed_if_empty()


def seed_if_empty() -> None:
    with get_conn() as conn:
        count = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
        if count > 0:
            return

        today = date.today()
        now_utc = datetime.now(timezone.utc)

        deals_data = [
            (
                "Brightwave Logistics",
                "Rohit Nair",
                "rohit.nair@brightwavelogistics.com",
                "Discovery",
                22000.0,
                (today + timedelta(days=24)).isoformat(),
                (today - timedelta(days=10)).isoformat(),  # >= 9 days ago -> HIGH risk
                "Pending Q1 budget review",
                "Rohit Nair (VP Ops)",
                "Q1 rollout",
                "Run workflow discovery & live auto-routing demo",
                None,
            ),
            (
                "FinEdge Payments",
                "Ananya Deshmukh",
                "ananya@finedgepay.io",
                "Proposal",
                48000.0,
                (today + timedelta(days=3)).isoformat(),  # Proposal & close_date <= 4 days -> HIGH risk
                (today - timedelta(days=4)).isoformat(),
                "Verbal $45k approved",
                "Ananya Deshmukh (Head of Risk)",
                "Before quarter close",
                "Finalize compliance terms and pricing",
                "Procurement flagged competitive pricing pressure from ClearLedger",
            ),
            (
                "Kestrel Cloud Retail",
                "Marcus Vance",
                "mvance@kestrelretail.com",
                "Negotiation",
                65000.0,
                (today + timedelta(days=12)).isoformat(),
                (today - timedelta(days=2)).isoformat(),
                "Approved ($65k)",
                "Marcus Vance (VP Engineering)",
                "Go-live next month",
                "Complete MSA redline review with legal",
                None,
            ),
            (
                "Northstar HealthTech",
                "Priya Subramanian",
                "priya@northstarhealth.org",
                "Discovery",
                31000.0,
                (today + timedelta(days=35)).isoformat(),
                (today - timedelta(days=6)).isoformat(),
                "Unconfirmed",
                "Priya Subramanian (Director Ops)",
                "Evaluation phase",
                "Schedule HIPAA architecture deep-dive",
                None,
            ),
            (
                "Veloce Mobility",
                "Daniel Okafor",
                "d.okafor@velocemobility.eu",
                "Closed Won",
                54000.0,
                (today - timedelta(days=3)).isoformat(),
                (today - timedelta(days=3)).isoformat(),
                "Signed PO ($54k)",
                "Daniel Okafor (COO)",
                "Onboarding started",
                "Hand off implementation checklist to Customer Success",
                None,
            ),
        ]

        conn.executemany(
            """
            INSERT INTO deals (
                account_name, contact_name, contact_email, stage, amount,
                close_date, last_contact_date, budget_confirmed, decision_maker,
                timeline, next_steps, ai_risk_notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            deals_data,
        )

        # Seed 2 partly-done follow-up checklists (for FinEdge Payments id=2 and Kestrel id=3)
        finedge_created = (now_utc - timedelta(days=4)).replace(microsecond=0).isoformat()
        finedge_done_1 = (now_utc - timedelta(days=3)).replace(microsecond=0).isoformat()
        finedge_done_2 = (now_utc - timedelta(days=2)).replace(microsecond=0).isoformat()

        cur = conn.execute(
            """
            INSERT INTO call_logs (
                deal_id, transcript, summary, proposed_updates_json,
                followup_subject, followup_body, status, is_cached_example, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'APPROVED', 0, ?)
            """,
            (
                2,
                "Initial proposal review with Ananya on fraud rules integration and SOC2 documentation.",
                "• Confirmed technical fit for real-time fraud scoring.\n• Shared initial $48k commercial proposal.\n• Legal & security review kicked off ahead of target close.",
                json.dumps({"proposed_stage": "Proposal", "proposed_amount": 48000.0}),
                "FinEdge Payments: Proposal Deck & SOC2 Package",
                (
                    "Hi Ananya,\n\n"
                    "Thank you for walking us through your fraud operations workflow today.\n\n"
                    "Attached are our $48k proposal deck and SOC2 Type II summary so your compliance team can begin their review ahead of our target close.\n\n"
                    "Best regards,\n[Your Name]"
                ),
                finedge_created,
            ),
        )
        finedge_call_id = cur.lastrowid

        finedge_steps = [
            (finedge_call_id, 2, 1, "Send SOC2 Type II compliance report", (today - timedelta(days=2)).isoformat(), 1, finedge_done_1),
            (finedge_call_id, 2, 2, "Share initial $48k proposal deck", (today - timedelta(days=1)).isoformat(), 1, finedge_done_2),
            (finedge_call_id, 2, 3, "Confirm legal MSA redline turnaround", (today + timedelta(days=1)).isoformat(), 0, None),
            (finedge_call_id, 2, 4, "Schedule commercial sign-off check-in", (today + timedelta(days=2)).isoformat(), 0, None),
        ]
        conn.executemany(
            """
            INSERT INTO followup_steps (
                call_log_id, deal_id, step_order, description, due_date, is_completed, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            finedge_steps,
        )

        kestrel_created = (now_utc - timedelta(days=2)).replace(microsecond=0).isoformat()
        kestrel_done_1 = (now_utc - timedelta(days=1)).replace(microsecond=0).isoformat()

        cur2 = conn.execute(
            """
            INSERT INTO call_logs (
                deal_id, transcript, summary, proposed_updates_json,
                followup_subject, followup_body, status, is_cached_example, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'APPROVED', 0, ?)
            """,
            (
                3,
                "Negotiation alignment call with Marcus Vance covering MSA terms and rollout milestones.",
                "• Approved $65k annual scope across 3 retail regions.\n• Legal team reviewing mutual indemnification clause.\n• Target production kickoff set for next month.",
                json.dumps({"proposed_stage": "Negotiation", "proposed_amount": 65000.0}),
                "Kestrel Cloud Retail: MSA Redlines & Rollout Timeline",
                (
                    "Hi Marcus,\n\n"
                    "Great speaking today—I am glad we are aligned on the $65k multi-region rollout plan.\n\n"
                    "I have routed the updated MSA redlines to our counsel and will follow up once the final order form is ready for signature.\n\n"
                    "Best regards,\n[Your Name]"
                ),
                kestrel_created,
            ),
        )
        kestrel_call_id = cur2.lastrowid

        kestrel_steps = [
            (kestrel_call_id, 3, 1, "Send redlined MSA to Kestrel legal", (today - timedelta(days=1)).isoformat(), 1, kestrel_done_1),
            (kestrel_call_id, 3, 2, "Prepare final order form for DocuSign", (today + timedelta(days=3)).isoformat(), 0, None),
            (kestrel_call_id, 3, 3, "Introduce implementation lead for kickoff", (today + timedelta(days=5)).isoformat(), 0, None),
        ]
        conn.executemany(
            """
            INSERT INTO followup_steps (
                call_log_id, deal_id, step_order, description, due_date, is_completed, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            kestrel_steps,
        )


def reset_db() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM followup_steps")
        conn.execute("DELETE FROM call_logs")
        conn.execute("DELETE FROM deals")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('deals', 'call_logs', 'followup_steps')")
    seed_if_empty()


def get_sample_for_deals() -> dict[int, dict]:
    """Map actual DB deal IDs to sample transcripts by account_name."""
    samples = get_sample_transcripts()
    by_name = {item["account_name"]: item for item in samples.values()}
    result: dict[int, dict] = {}
    with get_conn() as conn:
        rows = conn.execute("SELECT id, account_name FROM deals ORDER BY id ASC").fetchall()
        for r in rows:
            if r["account_name"] in by_name:
                item = by_name[r["account_name"]]
                result[r["id"]] = {
                    "deal_id": r["id"],
                    "account_name": item["account_name"],
                    "label": item["label"],
                    "transcript": item["transcript"],
                }
    return result
