from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

STAGES = ("Discovery", "Proposal", "Negotiation", "Closed Won", "Closed Lost")
StageLiteral = Literal["Discovery", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]


class ExtractedFollowUpStep(BaseModel):
    description: str = Field(
        description="Single concrete action item the sales rep must complete"
    )
    due_date: Optional[str] = Field(
        default=None, description="Suggested ISO YYYY-MM-DD due date if mentioned"
    )


class FieldEvidence(BaseModel):
    stage: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for proposed_stage; null if none")
    amount: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for proposed_amount; null if none")
    close_date: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for proposed_close_date; null if none")
    budget_confirmed: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for budget_confirmed; null if none")
    decision_maker: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for decision_maker; null if none")
    timeline: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for timeline; null if none")
    next_steps: Optional[str] = Field(default=None, description="Short verbatim quote from transcript for next_steps; null if none")


class CallExtractionResult(BaseModel):
    summary: str = Field(description="3 concise bullet points summarizing the call")
    proposed_stage: Optional[StageLiteral] = None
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
    evidence: FieldEvidence = Field(
        default_factory=FieldEvidence,
        description="Short verbatim transcript quote supporting each proposed CRM change; null if no direct quote",
    )


class SimplifiedCallExtractionResult(BaseModel):
    """Fallback schema avoiding Optional/Literal constructs if a model rejects complex schemas."""

    summary: str
    proposed_stage: str = ""
    proposed_amount: Optional[float] = None
    proposed_close_date: str = ""
    budget_confirmed: str = ""
    decision_maker: str = ""
    timeline: str = ""
    next_steps: str
    action_steps: list[dict[str, Any]]
    sentiment: str = "neutral"
    risk_signal: str = ""
    followup_subject: str
    followup_body: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class CreateDealRequest(BaseModel):
    account_name: str
    contact_name: str
    contact_email: str


class ProcessCallRequest(BaseModel):
    deal_id: int
    transcript: str
    use_cached: bool = False


class ApproveStepInput(BaseModel):
    description: str
    due_date: Optional[str] = None


class ApproveCallRequest(BaseModel):
    approved_fields: Optional[list[str]] = None
    edited_values: Optional[dict[str, Any]] = None
    followup_subject: Optional[str] = None
    followup_body: Optional[str] = None
    action_steps: Optional[list[ApproveStepInput]] = None


class ToggleStepRequest(BaseModel):
    is_completed: bool


class RiskFlag(BaseModel):
    deal_id: int
    account_name: str
    amount: Optional[float] = None
    severity: Literal["HIGH", "MEDIUM"]
    reasons: list[str]
    recommended_next_step: str
