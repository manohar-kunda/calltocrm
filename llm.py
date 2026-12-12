import json
import os
import re
from datetime import date
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from schemas import (
    STAGES,
    CallExtractionResult,
    ExtractedFollowUpStep,
    FieldEvidence,
    SimplifiedCallExtractionResult,
)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"


class GeminiExtractionError(Exception):
    """Raised when Gemini call extraction fails after retries."""


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip()
    return text


def _normalize_optional_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s and s.lower() not in ("null", "none", "n/a") else None


def _coerce_to_extraction_result(data: dict[str, Any]) -> CallExtractionResult:
    """Normalize dict (from full or simplified schema) into CallExtractionResult."""
    cleaned = dict(data)
    for opt_field in (
        "proposed_stage",
        "proposed_close_date",
        "budget_confirmed",
        "decision_maker",
        "timeline",
        "risk_signal",
    ):
        cleaned[opt_field] = _normalize_optional_str(cleaned.get(opt_field))

    stage = cleaned.get("proposed_stage")
    if stage is not None and stage not in STAGES:
        matched = next((s for s in STAGES if s.lower() == stage.lower()), None)
        cleaned["proposed_stage"] = matched

    amt = cleaned.get("proposed_amount")
    if isinstance(amt, str):
        num = re.sub(r"[^0-9.]", "", amt)
        cleaned["proposed_amount"] = float(num) if num else None
    elif amt is not None and float(amt) < 0:
        cleaned["proposed_amount"] = None

    sentiment = str(cleaned.get("sentiment") or "neutral").strip().lower()
    cleaned["sentiment"] = sentiment if sentiment in ("positive", "neutral", "negative") else "neutral"

    steps_raw = cleaned.get("action_steps") or []
    normalized_steps: list[ExtractedFollowUpStep] = []
    for item in steps_raw:
        if isinstance(item, dict):
            desc = str(item.get("description") or item.get("task") or "").strip()
            if desc:
                normalized_steps.append(
                    ExtractedFollowUpStep(
                        description=desc,
                        due_date=_normalize_optional_str(item.get("due_date") or item.get("due")),
                    )
                )
        elif isinstance(item, str) and item.strip():
            normalized_steps.append(ExtractedFollowUpStep(description=item.strip()))

    if not normalized_steps and cleaned.get("next_steps"):
        normalized_steps.append(ExtractedFollowUpStep(description=str(cleaned["next_steps"]).strip()))

    cleaned["action_steps"] = [s.model_dump() for s in normalized_steps]

    raw_evidence = cleaned.get("evidence")
    ev_dict: dict[str, str | None] = {}
    if isinstance(raw_evidence, dict):
        for ev_key in FieldEvidence.model_fields:
            ev_dict[ev_key] = _normalize_optional_str(raw_evidence.get(ev_key))
    cleaned["evidence"] = ev_dict

    return CallExtractionResult.model_validate(cleaned)


def _normalize_for_match(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _verify_evidence_quotes(result: CallExtractionResult, transcript: str) -> CallExtractionResult:
    """Keep each evidence quote only if it appears verbatim in transcript (case/whitespace-insensitive)."""
    norm_transcript = _normalize_for_match(transcript)
    verified: dict[str, str | None] = {}
    for field_name in FieldEvidence.model_fields:
        quote = getattr(result.evidence, field_name, None)
        if quote:
            norm_quote = _normalize_for_match(quote)
            verified[field_name] = quote.strip() if norm_quote and norm_quote in norm_transcript else None
        else:
            verified[field_name] = None
    return result.model_copy(update={"evidence": FieldEvidence(**verified)})


def _build_prompts(deal: dict[str, Any], transcript: str, today: date) -> tuple[str, str]:
    system_instruction = (
        "You are an expert Sales Operations AI assistant for a B2B CRM.\n"
        f"Today's date is {today.isoformat()}.\n"
        "Rules:\n"
        f"- Use only facts in the transcript; never invent names, amounts, or dates; resolve relative dates like 'next Friday' to ISO YYYY-MM-DD using today's date ({today.isoformat()}).\n"
        "- Omit (set to null) any proposed CRM field not mentioned or unchanged in the transcript.\n"
        "- For every proposed CRM field (stage, amount, close_date, budget_confirmed, decision_maker, timeline, next_steps), set evidence.<field> to a short verbatim quote copied directly from the transcript; set to null if there is no direct quote.\n"
        "- summary must be 3 concise bullet points (separated by newlines).\n"
        "- action_steps must contain 2 to 5 concrete, granular checklist items for the sales rep.\n"
        "- risk_signal should capture competitor mentions, blockers, or senior budget sign-off gates (null if none).\n"
        "- followup_subject and followup_body must be a ready-to-copy 90-140 word follow-up email referencing specifics from the call, signed '[Your Name]'. Never claim the email was sent."
    )

    user_content = (
        "CURRENT CRM DEAL RECORD:\n"
        f"- Account: {deal['account_name']}\n"
        f"- Contact: {deal['contact_name']} ({deal['contact_email']})\n"
        f"- Stage: {deal['stage']}\n"
        f"- Amount (USD): {deal['amount'] if deal.get('amount') is not None else '-'}\n"
        f"- Close Date: {deal.get('close_date') or '-'}\n"
        f"- Last Contact Date: {deal.get('last_contact_date') or '-'}\n"
        f"- Budget Confirmed: {deal.get('budget_confirmed') or 'Unknown'}\n"
        f"- Decision Maker: {deal.get('decision_maker') or 'Unknown'}\n"
        f"- Timeline: {deal.get('timeline') or 'Unknown'}\n"
        f"- Next Steps: {deal.get('next_steps') or 'None'}\n"
        f"- Existing Risk Notes: {deal.get('ai_risk_notes') or 'None'}\n\n"
        "RAW CALL TRANSCRIPT:\n"
        f"{transcript}"
    )
    return system_instruction, user_content


def _is_schema_rejection_error(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.APIError):
        msg = str(exc).lower()
        code = getattr(exc, "code", None)
        if code == 400 or any(k in msg for k in ("schema", "invalid_argument", "response_schema", "oneof", "nesting")):
            return True
    return False


def _call_gemini_once(
    client: genai.Client,
    model_name: str,
    system_instruction: str,
    user_content: str,
    schema_mode: str,
) -> CallExtractionResult:
    if schema_mode == "full":
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=CallExtractionResult,
            temperature=0.2,
        )
    elif schema_mode == "simplified":
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=SimplifiedCallExtractionResult,
            temperature=0.2,
        )
    else:
        schema_hint = (
            "\n\nReturn ONLY raw JSON matching keys: "
            "summary (str), proposed_stage (Discovery|Proposal|Negotiation|Closed Won|Closed Lost|null), "
            "proposed_amount (number|null), proposed_close_date (YYYY-MM-DD|null), "
            "budget_confirmed (str|null), decision_maker (str|null), timeline (str|null), "
            "next_steps (str), action_steps ([{description, due_date}]), "
            "sentiment (positive|neutral|negative), risk_signal (str|null), "
            "followup_subject (str), followup_body (str), "
            "evidence ({stage, amount, close_date, budget_confirmed, decision_maker, timeline, next_steps} with verbatim transcript quotes or null)."
        )
        config = types.GenerateContentConfig(
            system_instruction=system_instruction + schema_hint,
            response_mime_type="application/json",
            temperature=0.2,
        )

    response = client.models.generate_content(
        model=model_name,
        contents=user_content,
        config=config,
    )

    if schema_mode == "full" and getattr(response, "parsed", None) is not None:
        parsed = response.parsed
        if isinstance(parsed, CallExtractionResult):
            return parsed
        if hasattr(parsed, "model_dump"):
            return _coerce_to_extraction_result(parsed.model_dump())

    raw_text = response.text or ""
    if not raw_text.strip():
        raise ValueError("Empty response text from Gemini")

    cleaned_json = _strip_code_fences(raw_text)
    loaded = json.loads(cleaned_json)
    if not isinstance(loaded, dict):
        raise ValueError("Gemini JSON root must be an object")
    return _coerce_to_extraction_result(loaded)


def extract_call_updates(deal: dict[str, Any], transcript: str, today: date | None = None) -> CallExtractionResult:
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise GeminiExtractionError("GEMINI_API_KEY is not configured.")

    model_name = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    ref_today = today or date.today()
    system_instruction, user_content = _build_prompts(deal, transcript, ref_today)

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=25_000),
    )

    schema_modes = ["full", "simplified", "json_only"]
    current_mode_idx = 0
    last_error: Exception | None = None

    # Allow initial attempt + 1 retry on invalid output (and fallback on schema rejection)
    attempts_remaining = 2
    while attempts_remaining > 0:
        mode = schema_modes[current_mode_idx]
        try:
            extracted = _call_gemini_once(client, model_name, system_instruction, user_content, mode)
            return _verify_evidence_quotes(extracted, transcript)
        except Exception as exc:
            last_error = exc
            if _is_schema_rejection_error(exc) and current_mode_idx < len(schema_modes) - 1:
                current_mode_idx += 1
                continue
            if isinstance(exc, (json.JSONDecodeError, ValidationError, ValueError)):
                attempts_remaining -= 1
                continue
            # Transient API / timeout error: retry once
            attempts_remaining -= 1

    raise GeminiExtractionError(f"Gemini extraction failed: {last_error}")
