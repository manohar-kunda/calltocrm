from datetime import date, timedelta
from typing import Optional
from schemas import CallExtractionResult, ExtractedFollowUpStep, FieldEvidence


def _next_weekday(start: date, target_weekday: int, min_days_ahead: int = 1) -> date:
    """Return the next date matching target_weekday (0=Mon..6=Sun) at least min_days_ahead."""
    days = (target_weekday - start.weekday()) % 7
    if days < min_days_ahead:
        days += 7
    return start + timedelta(days=days)


def get_sample_transcripts(today: Optional[date] = None) -> dict[int, dict]:
    """Return sample transcripts and deterministic cached fallback payloads keyed by seeded deal index (1-based)."""
    ref = today or date.today()
    next_friday = _next_weekday(ref, 4, min_days_ahead=3)  # Friday
    next_thursday = _next_weekday(ref, 3, min_days_ahead=2)  # Thursday
    brightwave_close = ref + timedelta(days=18)
    finedge_close = ref + timedelta(days=14)
    it_call_date = _next_weekday(ref, 1, min_days_ahead=2)  # Tuesday

    brightwave_transcript = (
        f"uh hey Rohit thanks for hopping on—sorry my audio cut out for a sec. "
        f"yeah so looking at what you guys showed on the dispatch screen, the auto-routing piece actually solves the two hours a day each planner wastes re-keying orders. "
        f"quick reality check though: RouteIQ sent us a quote last week that came in around 24k, pretty aggressive. "
        f"We're ready to bump our scope up to 28,000 for the multi-hub rollout if you can include the EDI connector, and move out of discovery into a formal proposal. "
        f"One catch—anything over 25k needs sign-off from our CFO Meera Menon, and she's traveling till Tuesday. "
        f"Can you get me a clean proposal with the security questionnaire answers by next Friday ({next_friday.isoformat()})? "
        f"Also I'm looping in Karan from IT early next week for an API sync check. Let's aim to wrap the deal by {brightwave_close.strftime('%b %d')}."
    )

    finedge_transcript = (
        f"Hey Ananya, appreciate you squeezing this in before your board prep. "
        f"Look, I'll be blunt—procurement is dragging their feet and ClearLedger is pitching a multi-year bundle at 42k to try to displace us. "
        f"Our team still prefers your real-time fraud rules, and we're willing to go up to 52,000 if you lock in the 99.95% SLA and waive onboarding. "
        f"That said, I don't have final signature authority above 45k; our SVP of Finance Vikram Rao has to sign off on the budget delta before legal releases the MSA. "
        f"Because our close target is right around the corner, we really need your updated proposal and redline responses by Thursday afternoon ({next_thursday.isoformat()}) so Vikram can review Friday morning. "
        f"Assuming he signs off, we're ready to move straight into final negotiation and close within two weeks. "
        f"Next step on your end: send the revised pricing sheet and SLA addendum."
    )

    return {
        1: {
            "account_name": "Brightwave Logistics",
            "label": "Brightwave Logistics — Discovery to Proposal + RouteIQ objection",
            "transcript": brightwave_transcript,
            "cached_result": CallExtractionResult(
                summary=(
                    "• Auto-routing demo resonated strongly, addressing ~2 hrs/day per planner spent re-keying orders.\n"
                    "• Scope expanded to $28,000 (including EDI connector) to move into Proposal, though competitor RouteIQ quoted ~$24k.\n"
                    "• CFO Meera Menon must sign off above $25k; Rohit wants proposal + security questionnaire by next Friday."
                ),
                proposed_stage="Proposal",
                proposed_amount=28000.0,
                proposed_close_date=brightwave_close.isoformat(),
                budget_confirmed="$28,000 scoped; requires CFO Meera Menon sign-off above $25k",
                decision_maker="Rohit Nair (VP Ops) + Meera Menon (CFO, final budget sign-off)",
                timeline=f"Proposal due {next_friday.isoformat()}; IT call early next week; target close {brightwave_close.isoformat()}",
                next_steps=f"Deliver formal proposal with EDI connector and security questionnaire by {next_friday.isoformat()}, and run IT API sync with Karan.",
                action_steps=[
                    ExtractedFollowUpStep(
                        description="Draft $28,000 multi-hub proposal including EDI connector and RouteIQ value comparison",
                        due_date=next_friday.isoformat(),
                    ),
                    ExtractedFollowUpStep(
                        description="Complete and attach vendor security questionnaire responses",
                        due_date=next_friday.isoformat(),
                    ),
                    ExtractedFollowUpStep(
                        description="Coordinate technical API integration check with IT lead Karan",
                        due_date=it_call_date.isoformat(),
                    ),
                    ExtractedFollowUpStep(
                        description="Prepare CFO executive ROI one-pager for Meera Menon's >$25k sign-off",
                        due_date=it_call_date.isoformat(),
                    ),
                ],
                sentiment="positive",
                risk_signal="Competitor RouteIQ quoted ~$24k; CFO Meera Menon approval required above $25k.",
                evidence=FieldEvidence(
                    stage="move out of discovery into a formal proposal",
                    amount="bump our scope up to 28,000 for the multi-hub rollout",
                    close_date=f"aim to wrap the deal by {brightwave_close.strftime('%b %d')}",
                    budget_confirmed="anything over 25k needs sign-off from our CFO Meera Menon",
                    decision_maker="needs sign-off from our CFO Meera Menon, and she's traveling till Tuesday",
                    timeline=f"by next Friday ({next_friday.isoformat()})? Also I'm looping in Karan from IT early next week",
                    next_steps=f"get me a clean proposal with the security questionnaire answers by next Friday ({next_friday.isoformat()})",
                ),
                followup_subject="Brightwave Logistics: Auto-Routing Recap, EDI Scope & Next Steps",
                followup_body=(
                    "Hi Rohit,\n\n"
                    "Thanks for taking the time today—glad to hear the auto-routing workflow hit the mark for cutting down the daily order re-keying overhead.\n\n"
                    f"As discussed, I am preparing the formal $28,000 multi-hub proposal with the EDI connector included, along with our completed security questionnaire responses, to land in your inbox by {next_friday.isoformat()} so you have everything ready for Meera's review.\n\n"
                    "Please feel free to loop in Karan whenever he's free early next week so we can align on the API integration check ahead of your target close.\n\n"
                    "Best regards,\n"
                    "[Your Name]"
                ),
            ),
        },
        2: {
            "account_name": "FinEdge Payments",
            "label": "FinEdge Payments — Proposal to Negotiation + ClearLedger risk",
            "transcript": finedge_transcript,
            "cached_result": CallExtractionResult(
                summary=(
                    "• Team prefers real-time fraud rules over competitor ClearLedger's $42k multi-year bundle.\n"
                    "• Buyer willing to expand to $52,000 with 99.95% SLA and waived onboarding, moving into Negotiation.\n"
                    "• SVP of Finance Vikram Rao must approve above $45k; revised proposal and redlines due by Thursday."
                ),
                proposed_stage="Negotiation",
                proposed_amount=52000.0,
                proposed_close_date=finedge_close.isoformat(),
                budget_confirmed="$45,000 base approved; $52,000 delta pending SVP Finance Vikram Rao sign-off",
                decision_maker="Ananya Deshmukh (Head of Risk) + Vikram Rao (SVP Finance)",
                timeline=f"Updated proposal & redlines due {next_thursday.isoformat()}; close targeted within 2 weeks ({finedge_close.isoformat()})",
                next_steps=f"Send revised $52k pricing sheet, 99.95% SLA addendum (onboarding waived), and legal redline responses by {next_thursday.isoformat()}.",
                action_steps=[
                    ExtractedFollowUpStep(
                        description="Send revised $52,000 pricing sheet with onboarding fee waived",
                        due_date=next_thursday.isoformat(),
                    ),
                    ExtractedFollowUpStep(
                        description="Draft and attach 99.95% uptime SLA addendum",
                        due_date=next_thursday.isoformat(),
                    ),
                    ExtractedFollowUpStep(
                        description="Return legal MSA redline responses ahead of Vikram Rao's Friday review",
                        due_date=next_thursday.isoformat(),
                    ),
                ],
                sentiment="neutral",
                risk_signal="ClearLedger pitched $42k multi-year bundle; SVP Finance Vikram Rao sign-off required above $45k.",
                evidence=FieldEvidence(
                    stage="ready to move straight into final negotiation",
                    amount="willing to go up to 52,000 if you lock in the 99.95% SLA and waive onboarding",
                    close_date="close within two weeks",
                    budget_confirmed="I don't have final signature authority above 45k; our SVP of Finance Vikram Rao has to sign off",
                    decision_maker="our SVP of Finance Vikram Rao has to sign off on the budget delta",
                    timeline=f"need your updated proposal and redline responses by Thursday afternoon ({next_thursday.isoformat()})",
                    next_steps="Next step on your end: send the revised pricing sheet and SLA addendum.",
                ),
                followup_subject="FinEdge Payments: Revised Pricing Sheet, 99.95% SLA & Redlines",
                followup_body=(
                    "Hi Ananya,\n\n"
                    "Appreciate you making time before board prep for a candid update on where things stand.\n\n"
                    "Confirming our path forward: we will lock in the 99.95% SLA commitment and waive onboarding under the $52,000 package so your team has clear total-cost justification against alternative bundles.\n\n"
                    f"I will send over the updated proposal, SLA addendum, and our legal redline responses by Thursday afternoon ({next_thursday.isoformat()}) so Vikram has everything ready for his Friday morning review.\n\n"
                    "Best regards,\n"
                    "[Your Name]"
                ),
            ),
        },
    }


def match_sample_transcript(deal_id: int, transcript: str, today: Optional[date] = None) -> Optional[CallExtractionResult]:
    """Return cached CallExtractionResult ONLY if transcript matches a built-in sample transcript."""
    samples = get_sample_transcripts(today)
    normalized_input = " ".join(transcript.split())
    # Match either by selected deal_id or any built-in sample transcript if exact text matches
    entry = samples.get(deal_id)
    if entry and " ".join(entry["transcript"].split()) == normalized_input:
        return entry["cached_result"]
    for item in samples.values():
        if " ".join(item["transcript"].split()) == normalized_input:
            return item["cached_result"]
    return None
