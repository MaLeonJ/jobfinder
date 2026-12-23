"""Verificación puntual de una vacante: abre la URL real bajo demanda para leer JSON-LD y texto completo."""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup

from app.classifier import classify_job
from app.classifier.jsonld import extract_jsonld_from_html
from app.scrapers.base import http_get


def _fetch_html_safe(url: str, timeout: float = 6.5) -> tuple[int, str, str]:
    """Intento bajar el HTML simulando Chrome y, si falla, pruebo con la sesión HTTP normal."""
    try:
        from curl_cffi import requests as c_requests

        r = c_requests.get(url, impersonate="chrome", timeout=timeout, allow_redirects=True)
        if 200 <= r.status_code < 400 and r.text:
            return (r.status_code, r.text, "")
        if r.status_code in (401, 403, 429):
            return (r.status_code, "", f"El portal bloqueó la lectura automática (HTTP {r.status_code})")
    except Exception:
        pass

    try:
        r2 = http_get(url, timeout=timeout)
        if 200 <= r2.status_code < 400 and r2.text:
            return (r2.status_code, r2.text, "")
        return (r2.status_code, "", f"Respuesta HTTP {r2.status_code}")
    except Exception as e:
        return (0, "", f"No se pudo conectar: {str(e)[:90]}")


def _extract_main_text(html_text: str, max_len: int = 4000) -> str:
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    txt = " ".join(main.get_text(" ", strip=True).split())
    return txt[:max_len]


def verify_job_url(job: dict[str, Any], company_prior: dict[str, Any] | None = None, timeout: float = 6.5) -> dict[str, Any]:
    """Consulta la página real de la oferta, lee su JSON-LD + texto completo y vuelve a clasificarla."""
    url = (job.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return {"verified": False, "error": "URL inválida"}

    status_code, html_text, err = _fetch_html_safe(url, timeout=timeout)
    if not html_text:
        return {"verified": False, "status_code": status_code, "error": err or "Sin contenido"}

    jsonld = extract_jsonld_from_html(html_text)
    full_text = _extract_main_text(html_text, max_len=4000)

    # Me quedo con la descripción más larga y completa que consiga
    prev_desc = job.get("description") or ""
    jsonld_desc = ""
    if jsonld.get("description"):
        jsonld_desc = " ".join(BeautifulSoup(jsonld["description"], "html.parser").get_text(" ", strip=True).split())
    best_desc = jsonld_desc if len(jsonld_desc) > len(prev_desc) else (full_text if len(full_text) > len(prev_desc) else prev_desc)
    best_desc = best_desc[:2400]

    best_loc = jsonld.get("location") or job.get("location") or "Worldwide"
    best_salary = jsonld.get("salary") or job.get("salary") or ""

    res = classify_job(
        title=job.get("title") or "",
        location=best_loc,
        description=best_desc,
        source_id=job.get("source_id") or "",
        job_type_raw="",
        salary=best_salary,
        jsonld_meta=jsonld if jsonld.get("found") else None,
        company_prior=company_prior,
    )
    res.verified = True
    res.layer_used = "verified_jsonld" if jsonld.get("found") else "verified_html"

    return {
        "verified": True,
        "verified_source": "jsonld" if jsonld.get("found") else "full_html",
        "work_mode": res.work_mode,
        "work_mode_confidence": res.work_mode_confidence,
        "modalities": res.modalities,
        "modality_confidence": res.modality_confidence,
        "description": best_desc,
        "location": best_loc,
        "salary": best_salary,
        "posted_at_raw": jsonld.get("date_posted") or "",
        "classification_meta": res.to_meta(),
    }
