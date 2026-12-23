"""Registro de todas las fuentes, chequeo de disponibilidad en paralelo y ejecución de búsquedas."""

from __future__ import annotations

import concurrent.futures
import threading
from typing import Any

from app.classifier import normalize_company
from app.db import Database
from app.filters import enrich_job
from app.models import SourceInfo
from app.scrapers.ats_direct import AshbyATSScraper, GreenhouseATSScraper, LeverATSScraper
from app.scrapers.base import BaseScraper, HealthResult, SourceContext
from app.scrapers.jobspy_boards import (
    GlassdoorJobSpyScraper,
    GoogleJobsScraper,
    IndeedJobSpyScraper,
    LinkedInJobSpyScraper,
    ZipRecruiterJobSpyScraper,
)
from app.scrapers.latam_es import (
    AdzunaESScraper,
    ChiletrabajosScraper,
    ComputrabajoScraper,
    GetOnBoardScraper,
    InfoEmpleoScraper,
    JobsoraESScraper,
)
from app.scrapers.public_apis import (
    ArbeitnowScraper,
    HimalayasScraper,
    HNHiringScraper,
    JobicyScraper,
    RedditArcticShiftScraper,
    RemoteOKScraper,
    RemotiveScraper,
    TheMuseScraper,
    WorkingNomadsScraper,
)
from app.scrapers.rss_boards import (
    BerlinStartupJobsScraper,
    NoDeskScraper,
    PythonOrgScraper,
    RemoteJobsEuroScraper,
    RWFAScraper,
    WeWorkRemotelyScraper,
)

ALL_SCRAPERS: list[BaseScraper] = [
    RemotiveScraper(),
    HimalayasScraper(),
    JobicyScraper(),
    RemoteOKScraper(),
    WorkingNomadsScraper(),
    ArbeitnowScraper(),
    TheMuseScraper(),
    WeWorkRemotelyScraper(),
    NoDeskScraper(),
    RWFAScraper(),
    PythonOrgScraper(),
    BerlinStartupJobsScraper(),
    RemoteJobsEuroScraper(),
    GetOnBoardScraper(),
    ComputrabajoScraper(),
    ChiletrabajosScraper(),
    AdzunaESScraper(),
    JobsoraESScraper(),
    InfoEmpleoScraper(),
    LinkedInJobSpyScraper(),
    IndeedJobSpyScraper(),
    GoogleJobsScraper(),
    GlassdoorJobSpyScraper(),
    ZipRecruiterJobSpyScraper(),
    GreenhouseATSScraper(),
    LeverATSScraper(),
    AshbyATSScraper(),
    HNHiringScraper(),
    RedditArcticShiftScraper(),
]

SCRAPER_MAP: dict[str, BaseScraper] = {s.id: s for s in ALL_SCRAPERS}


class SearchOrchestrator:
    """Coordina los hilos para revisar fuentes y traer ofertas sin congelar la interfaz."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.Lock()
        self._health_running = False
        self._search_state: dict[str, Any] = {
            "running": False,
            "run_id": None,
            "total_sources": 0,
            "completed_sources": 0,
            "total_raw": 0,
            "total_new": 0,
            "source_progress": {},
        }

    def list_sources_with_health(self) -> list[SourceInfo]:
        health_map = self.db.get_all_source_health()
        items: list[SourceInfo] = []
        for s in ALL_SCRAPERS:
            h = health_map.get(s.id)
            items.append(
                SourceInfo(
                    id=s.id,
                    name=s.name,
                    category=s.category,
                    description=s.description,
                    supports_query=s.supports_query,
                    regions=s.regions,
                    healthy=h["healthy"] if h is not None else True,
                    checked=h is not None,
                    status_code=h["status_code"] if h else None,
                    latency_ms=h["latency_ms"] if h else None,
                    error=h["error"] if h else "",
                    checked_at=h["checked_at"] if h else "",
                )
            )
        return items

    def is_health_running(self) -> bool:
        with self._lock:
            return self._health_running

    def check_all_sources_sync(self, source_ids: list[str] | None = None) -> list[SourceInfo]:
        """Prueba cada fuente en paralelo y guarda en SQLite cuáles responden y cuáles fallan."""
        targets = [SCRAPER_MAP[sid] for sid in source_ids if sid in SCRAPER_MAP] if source_ids else ALL_SCRAPERS
        with self._lock:
            self._health_running = True
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
                futs = {ex.submit(s.health_check, 6.0): s for s in targets}
                for fut in concurrent.futures.as_completed(futs):
                    s = futs[fut]
                    try:
                        res: HealthResult = fut.result()
                    except Exception as e:
                        res = HealthResult(source_id=s.id, healthy=False, error=str(e)[:120])
                    self.db.save_source_health(
                        source_id=res.source_id,
                        healthy=res.healthy,
                        status_code=res.status_code,
                        latency_ms=res.latency_ms,
                        error=res.error,
                    )
        finally:
            with self._lock:
                self._health_running = False
        return self.list_sources_with_health()

    def get_search_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                **self._search_state,
                "source_progress": dict(self._search_state["source_progress"]),
                "health_running": self._health_running,
            }

    def start_search_async(self, source_ids: list[str], ctx: SourceContext) -> dict[str, Any]:
        """Lanza la búsqueda en un hilo aparte para que el frontend pueda ir leyendo el avance."""
        valid_ids = [sid for sid in source_ids if sid in SCRAPER_MAP]
        if not valid_ids:
            raise ValueError("Debes seleccionar al menos una fuente válida.")

        with self._lock:
            if self._search_state["running"]:
                return dict(self._search_state)
            run_id = self.db.create_run(valid_ids)
            self._search_state = {
                "running": True,
                "run_id": run_id,
                "total_sources": len(valid_ids),
                "completed_sources": 0,
                "total_raw": 0,
                "total_new": 0,
                "source_progress": {
                    sid: {"status": "pending", "count": 0, "error": ""} for sid in valid_ids
                },
            }

        t = threading.Thread(
            target=self._run_worker,
            args=(run_id, valid_ids, ctx),
            daemon=True,
        )
        t.start()
        return self.get_search_status()

    def _run_worker(self, run_id: int, source_ids: list[str], ctx: SourceContext) -> None:
        errors: dict[str, str] = {}
        total_raw = 0
        total_new = 0

        def _exec_one(sid: str):
            scraper = SCRAPER_MAP[sid]
            with self._lock:
                self._search_state["source_progress"][sid]["status"] = "running"
            raw_jobs = scraper.fetch(ctx)
            return sid, raw_jobs

        priors_map = self.db.get_company_priors_map()

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            futs = {ex.submit(_exec_one, sid): sid for sid in source_ids}
            for fut in concurrent.futures.as_completed(futs):
                sid = futs[fut]
                try:
                    _, raw_jobs = fut.result()
                    enriched = [
                        enrich_job(j, company_prior=priors_map.get(normalize_company(j.company)))
                        for j in raw_jobs
                        if j.title and j.url
                    ]
                    inserted, _ = self.db.upsert_jobs(enriched)
                    total_raw += len(enriched)
                    total_new += inserted
                    self.db.save_source_health(source_id=sid, healthy=True, status_code=200, error="")
                    with self._lock:
                        self._search_state["source_progress"][sid] = {
                            "status": "done",
                            "count": len(enriched),
                            "error": "",
                        }
                        self._search_state["completed_sources"] += 1
                        self._search_state["total_raw"] = total_raw
                        self._search_state["total_new"] = total_new
                except Exception as e:
                    err_msg = str(e)[:140]
                    errors[sid] = err_msg
                    # Si falla en medio de la búsqueda, también queda marcada en gris en la lista de fuentes
                    self.db.save_source_health(source_id=sid, healthy=False, error=err_msg)
                    with self._lock:
                        self._search_state["source_progress"][sid] = {
                            "status": "error",
                            "count": 0,
                            "error": err_msg,
                        }
                        self._search_state["completed_sources"] += 1

        self.db.finish_run(run_id, total_raw=total_raw, total_new=total_new, errors=errors)
        with self._lock:
            self._search_state["running"] = False
