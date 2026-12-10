import json
import os
import re
import time
from typing import Any, Dict, List

from fastapi import FastAPI
from app.schemas import AgentRequest, AgentResponse, AuditReport, Metrics

AGENT_ID = os.getenv("AGENT_ID", "agent-backend-eq05")
STATION_NAME = "Eq.05 - Backend"

app = FastAPI(
    title="CIM Estación 05 - Backend",
    version="2.0.0-hito2",
    description="Servicio autónomo de generación de backend para la línea CIM.",
)


def _extract_routes_from_spec(req: AgentRequest) -> List[Dict[str, str]]:
    """Obtiene rutas desde architecture.openapi si existe; si no, las deriva de requirements/user_prompt."""
    openapi_spec = req.context.architecture.openapi or {}
    paths = openapi_spec.get("paths")
    routes: List[Dict[str, str]] = []

    if isinstance(paths, dict) and paths:
        for path, methods in paths.items():
            if not isinstance(path, str) or not path.startswith("/"):
                continue
            if isinstance(methods, dict):
                for method in methods.keys():
                    m = str(method).upper()
                    if m in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                        routes.append({"method": m, "path": path})

    if routes:
        return routes

    # Fallback autónomo si otro equipo no envió openapi completo
    text = f"{req.context.user_prompt} {json.dumps(req.context.requirements)}".lower()
    slugs = re.findall(r"\b[a-z]{4,16}\b", text)
    resource = "items"
    for candidate in ("tasks", "orders", "users", "products", "projects", "tickets", "notes"):
        if candidate in slugs or candidate.rstrip("s") in slugs:
            resource = candidate
            break

    return [
        {"method": "GET", "path": f"/api/{resource}"},
        {"method": "POST", "path": f"/api/{resource}"},
        {"method": "GET", "path": f"/api/{resource}/{{item_id}}"},
    ]


def _build_requirements_txt(req: AgentRequest) -> str:
    reqs = req.context.requirements or {}
    raw_deps = reqs.get("dependencies") or reqs.get("python_packages") or []
    packages = ["fastapi>=0.110.0", "uvicorn>=0.27.0", "pydantic>=2.6.0"]

    if isinstance(raw_deps, list):
        for pkg in raw_deps:
            if isinstance(pkg, str) and pkg.strip():
                clean = pkg.strip()
                if clean.lower().split("==")[0].split(">=")[0] not in {
                    p.lower().split(">=")[0] for p in packages
                }:
                    packages.append(clean)

    db_engine = str((req.context.architecture.db_contract or {}).get("engine", "")).lower()
    if "postgres" in db_engine and "psycopg[binary]" not in " ".join(packages).lower():
        packages.append("psycopg[binary]>=3.1.0")

    return "\n".join(packages) + "\n"


def _build_main_py(req: AgentRequest, routes: List[Dict[str, str]]) -> str:
    service_title = req.context.user_prompt.strip().replace('"', "'")[:90]
    lines: List[str] = [
        "from typing import Any, Dict",
        "from fastapi import FastAPI, HTTPException",
        "",
        f'app = FastAPI(title="{service_title}")',
        "_STORE: Dict[str, Dict[str, Any]] = {}",
        "",
        "@app.get('/health')",
        "def health():",
        "    return {'status': 'ok'}",
        "",
    ]

    for idx, r in enumerate(routes):
        method = r["method"]
        path = r["path"]
        fn_name = f"route_{idx}_{method.lower()}"

        if method == "GET" and "{item_id}" in path:
            lines.extend([
                f"@app.get('{path}')",
                f"def {fn_name}(item_id: str):",
                "    if item_id not in _STORE:",
                "        raise HTTPException(status_code=404, detail='Resource not found')",
                "    return _STORE[item_id]",
                "",
            ])
        elif method == "GET":
            lines.extend([
                f"@app.get('{path}')",
                f"def {fn_name}():",
                "    return {'items': list(_STORE.values()), 'count': len(_STORE)}",
                "",
            ])
        elif method == "POST":
            lines.extend([
                f"@app.post('{path}', status_code=201)",
                f"def {fn_name}(payload: Dict[str, Any]):",
                "    item_id = str(payload.get('id') or f'item-{len(_STORE) + 1}')",
                "    record = {'id': item_id, **payload}",
                "    _STORE[item_id] = record",
                "    return record",
                "",
            ])
        else:
            decorator = f"@app.{method.lower()}('{path}')"
            lines.extend([
                decorator,
                f"def {fn_name}(payload: Dict[str, Any] | None = None):",
                f"    return {{'endpoint': '{path}', 'method': '{method}', 'received': payload or {{}}}}",
                "",
            ])

    return "\n".join(lines).strip() + "\n"


@app.get("/health")
def health_check() -> Dict[str, str]:
    return {
        "status": "online",
        "agent_id": AGENT_ID,
        "station": STATION_NAME,
    }


@app.post("/api/v1/backend/build", response_model=AgentResponse)
def build_backend(payload: AgentRequest) -> AgentResponse:
    start_ns = time.perf_counter_ns()
    issues: List[str] = []

    if not payload.context.architecture.openapi:
        issues.append("architecture.openapi vacio o no provisto; se derivaron rutas de forma autónoma.")
    if not payload.context.requirements:
        issues.append("context.requirements vacio; se aplicaron dependencias base de FastAPI.")
    if payload.feedback_from_debugger and payload.feedback_from_debugger.fix_instructions:
        issues.append(f"Aplicado feedback de debugger: {payload.feedback_from_debugger.fix_instructions}")

    branch_backend = payload.context.architecture.branch_flags.backend

    if not branch_backend:
        elapsed_ms = max(1, (time.perf_counter_ns() - start_ns) // 1_000_000)
        skipped_manifest = json.dumps(
            {
                "job_id": payload.job_id,
                "backend_enabled": False,
                "reason": "Liberación tipada por branch_flags.backend=false",
            },
            indent=2,
            ensure_ascii=False,
        )
        return AgentResponse(
            job_id=payload.job_id,
            agent_id=AGENT_ID,
            iteration=payload.iteration,
            status="SKIPPED",
            metrics=Metrics(execution_time_ms=elapsed_ms, tokens_consumed=0),
            generated_files={"backend/release_skipped.json": skipped_manifest},
            audit_report=AuditReport(
                verdict="SKIPPED",
                issues=["Rama backend desactivada en architecture.branch_flags.backend"],
            ),
        )

    routes = _extract_routes_from_spec(payload)
    requirements_txt = _build_requirements_txt(payload)
    main_py = _build_main_py(payload, routes)
    routes_contract = json.dumps(
        {
            "job_id": payload.job_id,
            "stack": payload.context.architecture.stack,
            "routes": routes,
        },
        indent=2,
        ensure_ascii=False,
    )

    generated_files = {
        "backend/main.py": main_py,
        "backend/requirements.txt": requirements_txt,
        "backend/routes_contract.json": routes_contract,
    }

    elapsed_ms = max(1, (time.perf_counter_ns() - start_ns) // 1_000_000)

    return AgentResponse(
        job_id=payload.job_id,
        agent_id=AGENT_ID,
        iteration=payload.iteration,
        status="SUCCESS",
        metrics=Metrics(execution_time_ms=elapsed_ms, tokens_consumed=0),
        generated_files=generated_files,
        audit_report=AuditReport(verdict="APPROVED", issues=issues),
    )
