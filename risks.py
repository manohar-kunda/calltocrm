from datetime import date
from typing import Any

from db import get_conn
from schemas import RiskFlag

STAGE_WEIGHTS = {
    "Discovery": 0.20,
    "Proposal": 0.50,
    "Negotiation": 0.80,
    "Closed Won": 1.00,
    "Closed Lost": 0.00,
}


def evaluate_deal_risk(
    deal: dict[str, Any],
    overdue_steps_count: int = 0,
    today: date | None = None,
) -> RiskFlag | None:
    """Compute deterministic + transcript risk flag for an open deal."""
    if deal["stage"] in ("Closed Won", "Closed Lost"):
        return None

    ref = today or date.today()
    reasons: list[str] = []
    recommendations: list[str] = []
    high = False

    try:
        last_contact = date.fromisoformat(deal["last_contact_date"])
        days_since = (ref - last_contact).days
        if days_since > 7:
            high = True
            reasons.append(f"No contact in {days_since} days")
            recommendations.append("Send value-add check-in with calendar slots")
    except (TypeError, ValueError):
        pass

    if deal.get("close_date"):
        try:
            close_dt = date.fromisoformat(deal["close_date"])
            days_to_close = (close_dt - ref).days
            if days_to_close <= 5 and deal["stage"] != "Negotiation":
                high = True
                if days_to_close < 0:
                    reasons.append(f"Close date overdue by {abs(days_to_close)} days while still in {deal['stage']}")
                else:
                    reasons.append(f"Close date within {days_to_close} days but still in {deal['stage']}")
                recommendations.append("Confirm procurement timeline or push close date")
        except (TypeError, ValueError):
            pass

    if overdue_steps_count > 0:
        reasons.append(f"{overdue_steps_count} overdue follow-up step(s)")
        recommendations.append("Complete overdue follow-up action items today")

    if deal.get("ai_risk_notes"):
        reasons.append(f"Transcript blocker: {deal['ai_risk_notes']}")
        recommendations.append("Address blocker directly with decision maker")

    if not reasons:
        return None

    return RiskFlag(
        deal_id=deal["id"],
        account_name=deal["account_name"],
        amount=deal["amount"],
        severity="HIGH" if high else "MEDIUM",
        reasons=reasons,
        recommended_next_step=recommendations[0],
    )


def compute_all_risks(today: date | None = None) -> list[RiskFlag]:
    ref = today or date.today()
    with get_conn() as conn:
        deals = conn.execute("SELECT * FROM deals ORDER BY COALESCE(amount, -1) DESC, id ASC").fetchall()
        overdue_rows = conn.execute(
            """
            SELECT fs.deal_id, COUNT(*) AS cnt
            FROM followup_steps fs
            JOIN call_logs cl ON cl.id = fs.call_log_id
            WHERE cl.status = 'APPROVED'
              AND fs.is_completed = 0
              AND fs.due_date IS NOT NULL
              AND fs.due_date < ?
            GROUP BY fs.deal_id
            """,
            (ref.isoformat(),),
        ).fetchall()

    overdue_map = {r["deal_id"]: r["cnt"] for r in overdue_rows}
    flags: list[RiskFlag] = []
    for row in deals:
        deal = dict(row)
        flag = evaluate_deal_risk(deal, overdue_map.get(deal["id"], 0), ref)
        if flag is not None:
            flags.append(flag)

    flags.sort(key=lambda r: (0 if r.severity == "HIGH" else 1, -(r.amount if r.amount is not None else -1.0)))
    return flags
