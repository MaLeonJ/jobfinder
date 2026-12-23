"""Punto de entrada del clasificador de modalidad y horario de JobFinder."""

from __future__ import annotations

from typing import Any, Optional

from app.classifier.jsonld import extract_jsonld_from_html
from app.classifier.priors import compute_content_hash, normalize_company
from app.classifier.scoring import ClassificationResult, classify_modalities, classify_work_mode
from app.classifier.semantic import ml_capabilities

__all__ = [
    "ClassificationResult",
    "classify_job",
    "compute_content_hash",
    "extract_jsonld_from_html",
    "ml_capabilities",
    "normalize_company",
]


def classify_job(
    *,
    title: str,
    location: str,
    description: str,
    source_id: str,
    job_type_raw: str = "",
    salary: str = "",
    raw_is_remote: Optional[bool] = None,
    jsonld_meta: Optional[dict[str, Any]] = None,
    company_prior: Optional[dict[str, Any]] = None,
) -> ClassificationResult:
    """Combina metadatos del portal, análisis de contexto e historial de empresa para etiquetar cada oferta."""
    wm, wm_conf, wm_reasons, wm_contradictions, layer_used = classify_work_mode(
        title=title,
        location=location,
        description=description,
        source_id=source_id,
        raw_is_remote=raw_is_remote,
        jsonld_meta=jsonld_meta,
        company_prior=company_prior,
    )
    mods, mod_conf, mod_reasons, mod_contradictions = classify_modalities(
        title=title,
        job_type_raw=job_type_raw,
        description=description,
        salary=salary,
        jsonld_meta=jsonld_meta,
        company_prior=company_prior,
    )

    return ClassificationResult(
        work_mode=wm,
        work_mode_confidence=wm_conf,
        modalities=mods,
        modality_confidence=mod_conf,
        reasons=wm_reasons + mod_reasons,
        contradictions=wm_contradictions + mod_contradictions,
        layer_used=layer_used,
        verified=layer_used == "jsonld",
    )
