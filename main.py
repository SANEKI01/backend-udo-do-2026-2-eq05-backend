import json
import os
import time
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

AGENT_ID = os.getenv("AGENT_ID", "agent-backend-eq05")

app = FastAPI(
    title="CIM Estación 05 - Agente Backend",
    description="Célula de procesamiento Backend para la línea CIM de 12 agentes.",
    version="0.1.0",
)


class ArchitecturePayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    branch_flags: Dict[str, bool] = Field(default_factory=dict)
    openapi: Optional[Dict[str, Any]] = None
    db_contract: Optional[Dict[str, Any]] = None


class JobContext(BaseModel):
    model_config = ConfigDict(extra="allow")

    user_prompt: str = Field(..., min_length=1)
    requirements: Dict[str, Any] = Field(default_factory=dict)
    architecture: ArchitecturePayload = Field(default_factory=ArchitecturePayload)


class FeedbackFromDebugger(BaseModel):
    target_agent: str
    root_cause: str
    fix_instructions: str


class AgentRequest(BaseModel):
    job_id: str = Field(..., min_length=1)
    iteration: int = Field(default=1, ge=1)
    action: str = Field(..., min_length=1)
    context: JobContext
    current_files: Dict[str, str] = Field(default_factory=dict)
    feedback_from_debugger: Optional[FeedbackFromDebugger] = None


class Metrics(BaseModel):
    llm_provider: str
    model_used: str
    tokens_consumed: int = Field(default=0, ge=0)
    execution_time_ms: int = Field(default=0, ge=0)


class AuditReport(BaseModel):
    verdict: str
    issues: List[Any] = Field(default_factory=list)


class AgentResponse(BaseModel):
    job_id: str
    agent_id: str = AGENT_ID
    iteration: int
    status: str
    metrics: Metrics
    generated_files: Dict[str, str] = Field(default_factory=dict)
    audit_report: AuditReport


def extract_routes(architecture: Dict[str, Any]) -> List[Dict[str, Any]]:
    openapi = architecture.get("openapi") or {}
    paths = openapi.get("paths") or {}
    routes = []

    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        for method, spec in methods.items():
            responses = (spec or {}).get("responses") or {"200": {"description": "OK"}}
            status_codes = [int(code) for code in responses.keys() if str(code).isdigit()]
            routes.append(
                {
                    "method": method.upper(),
                    "path": path,
                    "summary": (spec or {}).get("summary", "Endpoint generado desde plano"),
                    "http_codes": status_codes or [200],
                }
            )

    if not routes:
        routes.append(
            {
                "method": "GET",
                "path": "/api/items",
                "summary": "Ruta mínima por defecto",
                "http_codes": [200],
            }
        )

    return routes


@app.get("/", status_code=200)
def root():
    return {
        "service": "CIM Estación 05 - Agente Backend",
        "agent_id": AGENT_ID,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", status_code=200)
def health_check():
    return {
        "status": "online",
        "agent_id": AGENT_ID,
        "station": "Eq.05 - Backend",
    }


@app.post("/api/v1/backend/build", response_model=AgentResponse)
def build_backend(payload: AgentRequest):
    start = time.perf_counter()
    branch_flags = payload.context.architecture.branch_flags

    if branch_flags.get("backend") is False:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return AgentResponse(
            job_id=payload.job_id,
            agent_id=AGENT_ID,
            iteration=payload.iteration,
            status="SKIPPED",
            metrics=Metrics(
                llm_provider="none",
                model_used="none",
                tokens_consumed=0,
                execution_time_ms=elapsed_ms,
            ),
            generated_files={},
            audit_report=AuditReport(verdict="SKIPPED", issues=[]),
        )

    arch_dict = payload.context.architecture.model_dump()
    routes = extract_routes(arch_dict)
    has_db = bool(arch_dict.get("db_contract") or branch_flags.get("database"))

    fix_note = ""
    if payload.feedback_from_debugger:
        fb = payload.feedback_from_debugger
        fix_note = (
            f"# Retrabajo aplicado (iteración {payload.iteration})\n"
            f"# Causa raíz: {fb.root_cause}\n"
            f"# Corrección: {fb.fix_instructions}\n\n"
        )

    route_handlers = []
    for idx, r in enumerate(routes):
        method_lower = r["method"].lower()
        default_code = r["http_codes"][0]
        route_handlers.append(
            f'@app.{method_lower}("{r["path"]}", status_code={default_code})\n'
            f'def handler_{idx}():\n'
            f'    return {{"endpoint": "{r["path"]}", "method": "{r["method"]}", "db_enabled": {has_db}}}\n'
        )

    main_py_code = (
        f"{fix_note}"
        "from fastapi import FastAPI\n\n"
        f'app = FastAPI(title="Generated Backend - Job {payload.job_id}")\n\n'
        '@app.get("/health")\n'
        'def health():\n'
        '    return {"status": "ok"}\n\n'
        + "\n".join(route_handlers)
    )

    generated_files = {
        "backend/main.py": main_py_code,
        "backend/requirements.txt": "fastapi>=0.115.0\nuvicorn>=0.32.0\n",
        "backend/routes_contract.json": json.dumps(
            {"routes": routes, "uses_db_contract": has_db},
            indent=2,
            ensure_ascii=False,
        ),
    }

    elapsed_ms = int((time.perf_counter() - start) * 1000)

    return AgentResponse(
        job_id=payload.job_id,
        agent_id=AGENT_ID,
        iteration=payload.iteration,
        status="SUCCESS",
        metrics=Metrics(
            llm_provider="mock-hito1",
            model_used="deterministic-stub-v1",
            tokens_consumed=0,
            execution_time_ms=elapsed_ms,
        ),
        generated_files=generated_files,
        audit_report=AuditReport(verdict="APPROVED", issues=[]),
    )
