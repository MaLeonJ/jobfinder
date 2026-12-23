"""Lectura de metadatos JobPosting (JSON-LD) incrustados en el HTML de las ofertas."""

from __future__ import annotations

import html
import json
import re
from typing import Any, Optional

JSONLD_SCRIPT_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

EMPLOYMENT_TYPE_MAP: dict[str, str] = {
    "FULL_TIME": "Full-Time",
    "FULLTIME": "Full-Time",
    "FULL TIME": "Full-Time",
    "PART_TIME": "Part-Time",
    "PARTTIME": "Part-Time",
    "PART TIME": "Part-Time",
    "CONTRACTOR": "Contrato",
    "CONTRACT": "Contrato",
    "TEMPORARY": "Contrato",
    "INTERN": "Contrato",
    "INTERNSHIP": "Contrato",
    "PER_DIEM": "Flexible",
    "VOLUNTEER": "Flexible",
}


def _iter_jsonld_objects(node: Any):
    """Recorre objetos, listas y bloques @graph dentro del JSON-LD."""
    if isinstance(node, list):
        for item in node:
            yield from _iter_jsonld_objects(item)
    elif isinstance(node, dict):
        yield node
        if "@graph" in node:
            yield from _iter_jsonld_objects(node["@graph"])


def _is_job_posting(obj: dict[str, Any]) -> bool:
    t = obj.get("@type")
    if isinstance(t, str):
        return t.strip().lower() == "jobposting"
    if isinstance(t, list):
        return any(isinstance(x, str) and x.strip().lower() == "jobposting" for x in t)
    return False


def _normalize_employment_types(raw: Any) -> list[str]:
    if not raw:
        return []
    vals = raw if isinstance(raw, list) else [raw]
    out: list[str] = []
    seen: set[str] = set()
    for v in vals:
        if not isinstance(v, str):
            continue
        key = re.sub(r"[\s-]+", "_", v.strip().upper())
        mapped = EMPLOYMENT_TYPE_MAP.get(key) or EMPLOYMENT_TYPE_MAP.get(v.strip().upper())
        if mapped and mapped not in seen:
            seen.add(mapped)
            out.append(mapped)
    return out


def _extract_location_info(obj: dict[str, Any]) -> tuple[str, bool]:
    """Devuelve (ubicación legible, si trae dirección física concreta)."""
    parts: list[str] = []
    has_physical_office = False

    def _collect_place(place: Any) -> None:
        nonlocal has_physical_office
        if isinstance(place, list):
            for p in place:
                _collect_place(p)
            return
        if isinstance(place, str):
            s = place.strip()
            if s:
                parts.append(s)
            return
        if not isinstance(place, dict):
            return
        addr = place.get("address")
        if isinstance(addr, str) and addr.strip():
            parts.append(addr.strip())
            has_physical_office = True
        elif isinstance(addr, dict):
            street = str(addr.get("streetAddress") or "").strip()
            city = str(addr.get("addressLocality") or "").strip()
            region = str(addr.get("addressRegion") or "").strip()
            country = addr.get("addressCountry")
            if isinstance(country, dict):
                country = country.get("name") or ""
            country = str(country or "").strip()
            if street:
                has_physical_office = True
            if city or region or country:
                if city and not any(w in city.lower() for w in ("remote", "anywhere", "worldwide")):
                    has_physical_office = True
                loc_chunk = ", ".join(x for x in (city, region, country) if x)
                if loc_chunk:
                    parts.append(loc_chunk)
        elif place.get("name"):
            name = str(place["name"]).strip()
            if name:
                parts.append(name)

    if obj.get("jobLocation"):
        _collect_place(obj["jobLocation"])

    req = obj.get("applicantLocationRequirements")
    if req:
        req_items = req if isinstance(req, list) else [req]
        for r in req_items:
            if isinstance(r, dict) and r.get("name"):
                parts.append(str(r["name"]).strip())
            elif isinstance(r, str) and r.strip():
                parts.append(r.strip())

    uniq = list(dict.fromkeys(p for p in parts if p))
    return (", ".join(uniq[:3]), has_physical_office)


def _extract_salary(obj: dict[str, Any]) -> str:
    sal = obj.get("baseSalary")
    if not isinstance(sal, dict):
        return ""
    currency = str(sal.get("currency") or "").strip()
    val = sal.get("value")
    if isinstance(val, dict):
        min_v = val.get("minValue")
        max_v = val.get("maxValue")
        single_v = val.get("value")
        unit = str(val.get("unitText") or "").strip().lower()
        unit_sfx = f"/{unit}" if unit else ""
        if min_v is not None and max_v is not None:
            return f"{min_v}-{max_v} {currency}{unit_sfx}".strip()
        if single_v is not None:
            return f"{single_v} {currency}{unit_sfx}".strip()
    elif isinstance(val, (int, float, str)) and str(val).strip():
        return f"{val} {currency}".strip()
    return ""


def parse_jobposting_jsonld(obj: dict[str, Any]) -> dict[str, Any]:
    """Extrae modalidad, horario, ubicación, fecha y salario desde un bloque JobPosting."""
    jlt = obj.get("jobLocationType")
    if isinstance(jlt, list):
        jlt_str = " ".join(str(x) for x in jlt).upper()
    else:
        jlt_str = str(jlt or "").upper()

    is_telecommute = "TELECOMMUTE" in jlt_str
    location_text, has_physical = _extract_location_info(obj)

    work_mode: Optional[str] = None
    is_remote: Optional[bool] = None
    if is_telecommute:
        # Si trae TELECOMMUTE pero también calle física de oficina, lo trato como híbrido
        has_street = False
        jl = obj.get("jobLocation")
        jl_list = jl if isinstance(jl, list) else ([jl] if isinstance(jl, dict) else [])
        for p in jl_list:
            if isinstance(p, dict) and isinstance(p.get("address"), dict) and p["address"].get("streetAddress"):
                has_street = True
        work_mode = "Híbrido" if has_street else "Remoto"
        is_remote = not has_street
    elif has_physical and obj.get("jobLocation"):
        work_mode = "En sitio"
        is_remote = False

    emp_types = _normalize_employment_types(obj.get("employmentType"))
    desc = str(obj.get("description") or "").strip()
    date_posted = str(obj.get("datePosted") or "").strip()
    salary = _extract_salary(obj)

    return {
        "found": True,
        "work_mode": work_mode,
        "is_remote": is_remote,
        "employment_types": emp_types,
        "location": location_text,
        "description": desc,
        "date_posted": date_posted,
        "salary": salary,
        "title": str(obj.get("title") or "").strip(),
    }


def extract_jsonld_from_html(html_text: str) -> dict[str, Any]:
    """Busca el primer bloque JobPosting válido en un HTML; si viene roto o no existe, devuelve {}."""
    if not html_text or "ld+json" not in html_text.lower():
        return {}
    for match in JSONLD_SCRIPT_RE.finditer(html_text):
        raw_block = html.unescape(match.group(1) or "").strip()
        if not raw_block:
            continue
        cleaned = CONTROL_CHARS_RE.sub(" ", raw_block)
        try:
            data = json.loads(cleaned)
        except Exception:
            # Algunos sitios dejan una coma de más antes de } o ]
            try:
                fixed = re.sub(r",\s*([}\]])", r"\1", cleaned)
                data = json.loads(fixed)
            except Exception:
                continue
        for obj in _iter_jsonld_objects(data):
            if _is_job_posting(obj):
                return parse_jobposting_jsonld(obj)
    return {}
