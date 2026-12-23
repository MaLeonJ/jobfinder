"""Normalización de empresas y huella de ofertas para detectar anuncios duplicados en varias ciudades."""

from __future__ import annotations

import hashlib
import re
import unicodedata

COMPANY_SUFFIX_RE = re.compile(
    r"\b(inc\.?|llc\.?|ltd\.?|s\.?a\.?|s\.?l\.?|s\.?r\.?l\.?|gmbh|corp\.?|co\.?|spa|sp\.?a\.?|ltda\.?)\b",
    re.I,
)
CITY_PARENS_RE = re.compile(r"\([^)]*\)")
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _norm(text: str) -> str:
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def normalize_company(company: str) -> str:
    """Limpia el nombre de la empresa para agrupar sus ofertas históricas."""
    s = _norm(company or "")
    s = COMPANY_SUFFIX_RE.sub(" ", s)
    s = NON_ALNUM_RE.sub(" ", s).strip()
    return s[:80] or "desconocida"


def compute_content_hash(company: str, title: str) -> str:
    """Genera una huella por empresa + título sin paréntesis para detectar la misma vacante repetida."""
    comp = normalize_company(company)
    t_core = CITY_PARENS_RE.sub(" ", _norm(title or ""))
    t_core = NON_ALNUM_RE.sub(" ", t_core).strip()
    key = f"{comp}|{t_core}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
