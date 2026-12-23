"""API local de FastAPI que conecta el frontend con SQLite y los scrapers."""

from __future__ import annotations

import datetime as dt
import webbrowser
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app.classifier import ml_capabilities
from app.classifier.verifier import verify_job_url
from app.db import Database
from app.exporters import export_csv, export_markdown
from app.filters import WINDOW_HOURS
from app.models import (
    FeedbackRequest,
    FilterRequest,
    PresetCreateRequest,
    SearchRunRequest,
    TrackerUpdateRequest,
    VALID_COUNTRIES,
    VALID_LANGUAGES,
    VALID_MODALITIES,
    VALID_REGIONS,
    VALID_STATUSES,
    VALID_TIME_WINDOWS,
    VALID_US_SUBREGIONS,
    VALID_WORK_MODES,
)
from app.scrapers.base import SourceContext
from app.scrapers.registry import SearchOrchestrator
from app.seed import load_demo_jobs

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
EXPORTS_DIR = ROOT_DIR / "data" / "exports"

# Cambiar a True si deseas habilitar el campo opcional de versión de CV en el tracker
ENABLE_CV = False
CV_SUGGESTIONS: list[str] = []


def create_app(db_path: Path | str | None = None) -> FastAPI:
    db = Database(db_path) if db_path else Database()
    orchestrator = SearchOrchestrator(db)

    app = FastAPI(title="JobFinder", version="1.0.0")
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.state.db = db
    app.state.orchestrator = orchestrator

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(str(STATIC_DIR / "index.html"))

    @app.get("/api/health")
    def api_health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/meta")
    def api_meta() -> dict[str, Any]:
        return {
            "time_windows": list(VALID_TIME_WINDOWS),
            "modalities": list(VALID_MODALITIES),
            "work_modes": list(VALID_WORK_MODES),
            "languages": list(VALID_LANGUAGES),
            "regions": list(VALID_REGIONS),
            "countries": list(VALID_COUNTRIES),
            "us_subregions": list(VALID_US_SUBREGIONS),
            "statuses": list(VALID_STATUSES),
            "enable_cv": ENABLE_CV,
            "cv_suggestions": CV_SUGGESTIONS,
            "ml_capabilities": ml_capabilities(),
        }

    @app.get("/api/sources")
    def list_sources():
        return {
            "sources": [s.model_dump() for s in orchestrator.list_sources_with_health()],
            "health_running": orchestrator.is_health_running(),
        }

    @app.post("/api/sources/check")
    def check_sources(payload: dict[str, Any] | None = None):
        source_ids = (payload or {}).get("sources")
        updated = orchestrator.check_all_sources_sync(source_ids)
        return {
            "sources": [s.model_dump() for s in updated],
            "healthy_count": sum(1 for s in updated if s.healthy),
            "unhealthy_count": sum(1 for s in updated if not s.healthy),
        }

    @app.post("/api/search/run")
    def run_search(req: SearchRunRequest):
        health_map = {s.id: s.healthy for s in orchestrator.list_sources_with_health()}
        # Ignoro cualquier fuente que esté marcada como caída
        chosen = [sid for sid in req.sources if health_map.get(sid, True)]
        if not chosen:
            raise HTTPException(
                status_code=400,
                detail="No hay fuentes disponibles seleccionadas. Verifica las fuentes activas.",
            )
        ctx = SourceContext(
            hours_old=WINDOW_HOURS.get(req.time_window),
            keywords=req.include_tags,
            modalities=req.modalities,
            work_modes=req.work_modes,
            language=req.language,
            regions=req.regions,
            countries=req.countries,
            us_subregions=req.us_subregions,
        )
        try:
            return orchestrator.start_search_async(chosen, ctx)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/search/status")
    def search_status():
        return orchestrator.get_search_status()

    @app.post("/api/jobs/query")
    def query_jobs(flt: FilterRequest):
        total_in_db, matched = db.query_jobs_fast(flt)
        return {
            "total_in_db": total_in_db,
            "matched": len(matched),
            "jobs": matched[: flt.limit],
        }

    @app.patch("/api/jobs/{job_id}/tracker")
    def update_job_tracker(job_id: str, req: TrackerUpdateRequest):
        try:
            updated = db.update_tracker(
                job_id=job_id,
                status=req.status,
                cv_used=req.cv_used,
                notes=req.notes,
                followup_date=req.followup_date,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if updated is None:
            raise HTTPException(status_code=404, detail="Vacante no encontrada")
        return updated

    @app.post("/api/jobs/{job_id}/verify")
    def verify_job_endpoint(job_id: str):
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Vacante no encontrada")
        prior = db.get_company_prior(job.get("company") or "")
        ver = verify_job_url(job, company_prior=prior)
        if not ver.get("verified"):
            return {"verified": False, "error": ver.get("error", "No se pudo verificar"), "job": job}
        updated = db.apply_verified_job(job_id, ver)
        return {
            "verified": True,
            "verified_source": ver.get("verified_source", "full_html"),
            "job": updated or job,
        }

    @app.post("/api/jobs/{job_id}/feedback")
    def submit_job_feedback(job_id: str, req: FeedbackRequest):
        try:
            updated = db.save_user_feedback(
                job_id=job_id,
                field=req.field,
                correct_value=req.correct_value,
                reason=req.reason,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if updated is None:
            raise HTTPException(status_code=404, detail="Vacante no encontrada")
        return {"saved": True, "feedback_total": db.get_feedback_count(), "job": updated}

    @app.post("/api/reanalyze")
    def reanalyze_database():
        stats = db.reanalyze_all_jobs()
        return {"reanalyzed": True, **stats}

    @app.get("/api/stats")
    def get_stats():
        return {
            "jobs": db.get_stats(),
            "runs": db.list_runs(limit=8),
        }

    @app.get("/api/presets")
    def list_presets():
        return {"presets": db.list_presets()}

    @app.post("/api/presets")
    def save_preset(req: PresetCreateRequest):
        return db.save_preset(req.name, req.config)

    @app.delete("/api/presets/{preset_id}")
    def delete_preset(preset_id: int):
        ok = db.delete_preset(preset_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Preset no encontrado")
        return {"deleted": True}

    @app.post("/api/export/csv")
    def api_export_csv(flt: FilterRequest):
        _, matched = db.query_jobs_fast(flt)
        content = export_csv(matched, include_cv=ENABLE_CV)
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
        return Response(
            content=content.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="jobfinder_{stamp}.csv"'},
        )

    @app.post("/api/export/markdown")
    def api_export_markdown(flt: FilterRequest):
        _, matched = db.query_jobs_fast(flt)
        content = export_markdown(matched)
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
        return PlainTextResponse(
            content=content,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="jobfinder_{stamp}.md"'},
        )

    @app.post("/api/export/save/{fmt}")
    def api_export_save_local(fmt: str, flt: FilterRequest):
        """Guarda el archivo exportado directo en data/exports/ para no depender del diálogo del navegador."""
        if fmt not in ("csv", "md"):
            raise HTTPException(status_code=400, detail="Formato debe ser 'csv' o 'md'")
        _, matched = db.query_jobs_fast(flt)
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        ext = "csv" if fmt == "csv" else "md"
        out_path = EXPORTS_DIR / f"jobfinder_{stamp}.{ext}"
        content = export_csv(matched, include_cv=ENABLE_CV) if fmt == "csv" else export_markdown(matched)
        out_path.write_text(content, encoding="utf-8")
        return {"saved": True, "path": str(out_path), "count": len(matched)}

    @app.post("/api/open-url")
    def open_external_url(payload: dict[str, str]):
        # Abre la oferta en el navegador del sistema sin sacar al usuario de la app
        url = (payload.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="URL inválida")
        webbrowser.open(url)
        return {"opened": True}

    @app.post("/api/seed")
    def seed_demo():
        inserted = load_demo_jobs(db)
        return {"inserted": inserted, "total": db.get_stats()["total"]}

    return app


app = create_app()
