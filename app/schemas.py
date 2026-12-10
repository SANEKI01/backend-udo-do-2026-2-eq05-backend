from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class BranchFlags(BaseModel):
    frontend: bool = True
    backend: bool = True
    database: bool = True


class ArchitecturePayload(BaseModel):
    stack: str = "FastAPI"
    branch_flags: BranchFlags = Field(default_factory=BranchFlags)
    openapi: Dict[str, Any] = Field(default_factory=dict)
    db_contract: Dict[str, Any] = Field(default_factory=dict)


class JobContext(BaseModel):
    user_prompt: str = Field(..., min_length=1)
    requirements: Dict[str, Any] = Field(default_factory=dict)
    architecture: ArchitecturePayload = Field(default_factory=ArchitecturePayload)


class FeedbackFromDebugger(BaseModel):
    target_agent: Optional[str] = None
    root_cause: Optional[str] = None
    fix_instructions: Optional[str] = None


class AgentRequest(BaseModel):
    job_id: str = Field(..., min_length=1)
    iteration: int = Field(default=1, ge=1)
    action: Literal["BUILD", "FIX", "REBUILD"] = "BUILD"
    context: JobContext
    current_files: Dict[str, str] = Field(default_factory=dict)
    feedback_from_debugger: Optional[FeedbackFromDebugger] = None


class Metrics(BaseModel):
    execution_time_ms: int
    tokens_consumed: int = 0
    llm_provider: str = "deterministic-planner-v2"
    model_used: str = "rule-based-codegen-eq05"


class AuditReport(BaseModel):
    verdict: Literal["APPROVED", "SKIPPED", "NEEDS_REVIEW"]
    issues: List[str] = Field(default_factory=list)


class AgentResponse(BaseModel):
    job_id: str
    agent_id: str
    iteration: int
    status: Literal["SUCCESS", "SKIPPED", "ERROR"]
    metrics: Metrics
    generated_files: Dict[str, str]
    audit_report: AuditReport
