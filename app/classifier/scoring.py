"""Cálculo de modalidad (Remoto/Híbrido/En sitio) y horario (Part-Time/Full-Time) por peso de evidencia."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from app.classifier.negex import analyze_pattern_matches

# Patrones de modalidad: híbrido incluye expresiones combinadas (presencial y remoto, teletrabajo parcial, etc.)
HYBRID_RE = re.compile(
    r"\b("
    r"h[ií]brid[oa]|hybrid|semi[\s-]?presencial|semipresencial|esquema\s+mixto|modalidad\s+mixta|"
    r"teletrabajo\s+parcial|presencial\s*(?:y|/|e|\+)\s*(?:remoto|teletrabajo)|"
    r"(?:remoto|teletrabajo)\s*(?:y|/|e|\+)\s*presencial|"
    r"presencial\s+teletrabajo|on[\s-]?site\s+(?:and|/)\s+remote|remote\s+(?:and|/)\s+on[\s-]?site|"
    r"[1-4]\s*d[ií]as?\s+(?:a\s+la\s+semana\s+)?(?:en\s+)?(?:la\s+)?(?:oficina|presencial|sede|teletrabajo|remoto)|"
    r"(?:en\s+oficina|presencial|on[\s-]?site|onsite|in[\s-]?office)\s*[:,-]?\s*[1-4]\s*(?:d[ií]as?|days?)|"
    r"[1-4]\s*(?:days?|x)\s*(?:per\s+week|a\s+week|/wk|/week)?\s*(?:in[\s-]?office|on[\s-]?site|onsite|in[\s-]?person)|"
    r"(?:in[\s-]?office|on[\s-]?site)\s+[1-4]\s*(?:days?|times)\s*(?:per\s+week|a\s+week|/wk)?"
    r")\b",
    re.I,
)

REMOTE_STRONG_RE = re.compile(
    r"\b("
    r"100%\s*remot[eo]|fully\s+remote|full\s+remote|work\s+from\s+home|work\s+from\s+anywhere|"
    r"\bwfh\b|\bwfa\b|teletrabajo|home\s+office|desde\s+casa|a\s+distancia|trabajo\s+online|en\s+remoto"
    r")\b",
    re.I,
)

REMOTE_WEAK_RE = re.compile(r"\b(remot[eo]a?|remotely)\b", re.I)

ONSITE_RE = re.compile(
    r"\b("
    r"presencial|on[\s-]?site|onsite|in[\s-]?person|en\s+oficina|en\s+sitio|en\s+sede|"
    r"work\s+from\s+office|\bwfo\b|office[\s-]?based|trabajo\s+en\s+oficina|in[\s-]?office\s+role"
    r")\b",
    re.I,
)

# Pistas claras de trabajos físicos o presenciales aunque el anuncio no escriba la palabra "presencial"
PHYSICAL_ONSITE_RE = re.compile(
    r"\b("
    r"must\s+relocate|relocation\s+(?:required|package|assistance)|"
    r"commute\s+to|daily\s+commute|commuting\s+distance|"
    r"must\s+(?:live|reside)\s+within\s+\d+\s*(?:miles|km|kilometers)|"
    r"free\s+lunch\s+(?:in|at)\s+(?:the\s+)?office|on[\s-]?site\s+(?:parking|cafeteria|gym|training)|"
    r"badge\s+access|trabajo\s+en\s+planta|turno\s+rotativo\s+en\s+planta|"
    r"tienda\s+f[ií]sica|punto\s+de\s+venta|en\s+sucursal|presencial\s+en\s+sucursal|"
    r"mantenimiento\s+(?:general|industrial|de\s+hoteles|cadena\s+hotelera)|"
    r"camarer[oa](?:/o)?\s+de\s+pisos|carretiller[oa]|gruista|operari[oa]\s+(?:de\s+)?producci[oó]n|"
    r"peluquer[ií]a|carga\s+y\s+descarga|manejo\s+de\s+carretilla|veh[ií]culo\s+propio|"
    r"fontaner[ií]a|climatizaci[oó]n|electricidad\s+industrial|entornos\s+industriales|"
    r"forklift|warehouse\s+(?:worker|associate)|housekeeper|mechanic|barista|cashier"
    r")\b",
    re.I,
)

# Horario parcial: exige palabra clave clara o rango de horas semanales (ES/EN/NL/DE), evitando 24/7 o 24 hours
PART_TIME_RE = re.compile(
    r"\b("
    r"part[\s-]?time|parttime|medio\s+tiempo|media\s+jornada|jornada\s+parcial|tiempo\s+parcial|half[\s-]?time|"
    r"fraccional|fractional|por\s+horas|turno\s+de\s+(?:ma[nñ]ana|tarde)|"
    r"(?:[1-9]|[12]\d|3[0-2])\s*(?:(?:[-–a]|tot|bis|to)\s*(?:[1-9]|[12]\d|3[0-2])\s*)?"
    r"(?:h|hrs|hours|horas|uur|stunden|std\.?)\s*"
    r"(?:/\s*(?:week|wk|sem|semana|woche)|per\s+week|a\s+week|por\s+semana|semanales|weekly|pro\s+woche)"
    r")\b",
    re.I,
)

FULL_TIME_RE = re.compile(
    r"\b("
    r"full[\s-]?time|fulltime|tiempo\s+completo|jornada\s+completa|"
    r"(?:38|40|42|44|45|48)\s*(?:h|hrs|hours|horas|uur)\s*(?:/\s*(?:week|wk|sem|semana)|per\s+week|a\s+week|por\s+semana|semanales|weekly)?|"
    r"monday\s*(?:to|-|–|through)\s*friday\s*(?:9|8)\s*(?:am)?\s*(?:to|-|–)\s*(?:5|6)\s*(?:pm)?|"
    r"lunes\s+a\s+viernes\s+(?:de\s+)?(?:8|9)(?::00)?\s*(?:a|-)\s*(?:17|18|19)(?::00)?"
    r")\b",
    re.I,
)

# Ofertas que abren explícitamente ambas jornadas (no es contradicción, aceptan las dos)
DUAL_SCHEDULE_RE = re.compile(
    r"\b("
    r"full[\s-]?time\s*(?:,|or|and|y|o|/|&)\s*part[\s-]?time|"
    r"part[\s-]?time\s*(?:,|or|and|y|o|/|&)\s*full[\s-]?time|"
    r"ft\s*/\s*pt|pt\s*/\s*ft|"
    r"tiempo\s+completo\s*(?:,|o|y|/)\s*medio\s+tiempo|"
    r"medio\s+tiempo\s*(?:,|o|y|/)\s*tiempo\s+completo"
    r")\b",
    re.I,
)

WEEKEND_RE = re.compile(
    r"\b(weekend(?:s)?|fin(?:es)?\s+de\s+semana|s[aá]bado(?:s)?\s+y\s+domingo(?:s)?|"
    r"saturday\s+and\s+sunday|sat[\s/-]+sun)\b",
    re.I,
)

FLEXIBLE_RE = re.compile(
    r"\b(flexible\s+(?:hours|schedule|time)|flex[\s-]?time|flex\s+hours|horario\s+flexible|"
    r"async(?:hronous)?|as[ií]ncrono|work\s+at\s+your\s+own\s+pace|self[\s-]?paced|"
    r"choose\s+your\s+hours|horario\s+libre)\b",
    re.I,
)

CONTRACT_RE = re.compile(
    r"\b(contract(?:or)?|independent\s+contractor|contrato\s+(?:temporal|por\s+proyecto)|"
    r"freelance(?:r)?|por\s+proyecto|project[\s-]?based|aut[oó]nomo|b2b|1099|"
    r"temporary|temporal|gig|task[\s-]?based|intern(?:ship)?|pr[aá]ctica(?:s)?|becario)\b",
    re.I,
)

# Salario anual alto solo en monedas fuertes (evita falsos positivos con sueldos en CLP/COP/MXN)
STRONG_ANNUAL_SALARY_RE = re.compile(
    r"(?:(?:\$|USD|EUR|€|GBP|£|CAD|AUD)\s*([5-9]\d|1\d{2}|2\d{2}|3\d{2})[\.,]?\d{3}|"
    r"([5-9]\d|1\d{2}|2\d{2}|3\d{2})k\s*(?:USD|EUR|GBP|CAD|AUD)?)\s*"
    r"(?:/\s*(?:yr|year|anual)|per\s+year|a\s+year|annually|annual|al\s+a[nñ]o)",
    re.I,
)

FULL_TIME_BENEFITS_RE = re.compile(
    r"\b(401\s*\(?k\)?|health\s+insurance|medical\s*,?\s*dental\s*(?:and|&)\s*vision|"
    r"paid\s+time\s+off|unlimited\s+pto|parental\s+leave|seguro\s+m[eé]dico|prestaciones\s+de\s+ley)\b",
    re.I,
)

# Bolsas que publican exclusivamente empleos remotos
REMOTE_ONLY_BOARDS = {
    "remotive",
    "himalayas",
    "jobicy",
    "remoteok",
    "workingnomads",
    "weworkremotely",
    "nodesk",
    "rwfa",
    "euro_remote",
}


@dataclass
class ClassificationResult:
    work_mode: str
    work_mode_confidence: float
    modalities: list[str]
    modality_confidence: float
    reasons: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    layer_used: str = "rules"
    verified: bool = False

    def to_meta(self) -> dict[str, Any]:
        return {
            "layer": self.layer_used,
            "verified": self.verified,
            "reasons": self.reasons[:8],
            "contradictions": self.contradictions[:6],
        }


def _score_work_mode_field(
    text: str,
    weight: float,
    label: str,
    scores: dict[str, float],
    reasons: list[str],
    negated_flags: dict[str, list[str]],
    hybrid_seen: list[bool],
) -> None:
    if not text:
        return

    # 1. Híbrido (tiene prioridad natural cuando combina días en oficina y teletrabajo)
    for m in analyze_pattern_matches(text, HYBRID_RE, kind="generic"):
        if m.polarity == "affirmed":
            scores["Híbrido"] += weight * 1.4
            hybrid_seen[0] = True
            reasons.append(f"Híbrido en {label} ('{m.text}')")
            break
        if m.polarity == "negated":
            scores["Híbrido"] -= weight

    # 2. Remoto fuerte y débil
    rem_affirmed = False
    for m in analyze_pattern_matches(text, REMOTE_STRONG_RE, kind="remote"):
        if m.polarity == "affirmed":
            scores["Remoto"] += weight * 1.1
            reasons.append(f"Remoto en {label} ('{m.text}')")
            rem_affirmed = True
            break
        if m.polarity == "negated":
            scores["Remoto"] -= weight * 1.6
            scores["En sitio"] += weight * 1.1
            reasons.append(f"Descarta remoto en {label}")
            negated_flags["Remoto"].append(f"Negación de remoto en {label}: '{m.clause[:65]}'")

    if not rem_affirmed:
        for m in analyze_pattern_matches(text, REMOTE_WEAK_RE, kind="remote"):
            if m.polarity == "affirmed":
                scores["Remoto"] += weight * 0.85
                reasons.append(f"Remoto en {label} ('{m.text}')")
                break
            if m.polarity == "negated":
                scores["Remoto"] -= weight * 1.6
                scores["En sitio"] += weight * 1.1
                reasons.append(f"Descarta remoto en {label}")
                negated_flags["Remoto"].append(f"Negación de remoto en {label}: '{m.clause[:65]}'")

    # 3. En sitio / Presencial (ignorando retiros o eventos puntuales)
    for m in analyze_pattern_matches(text, ONSITE_RE, kind="onsite"):
        if m.polarity == "affirmed":
            scores["En sitio"] += weight * 1.1
            reasons.append(f"Presencial en {label} ('{m.text}')")
            break
        if m.polarity == "negated":
            scores["En sitio"] -= weight * 1.3
            scores["Remoto"] += weight * 0.8
            reasons.append(f"Descarta presencial en {label}")

    # 4. Pistas de puesto físico/oficina
    fm = PHYSICAL_ONSITE_RE.search(text)
    if fm:
        scores["En sitio"] += max(2.6, weight * 1.0)
        reasons.append(f"Puesto físico/presencial ('{fm.group(0)}')")


def classify_work_mode(
    *,
    title: str,
    location: str,
    description: str,
    source_id: str,
    raw_is_remote: Optional[bool] = None,
    jsonld_meta: Optional[dict[str, Any]] = None,
    company_prior: Optional[dict[str, Any]] = None,
) -> tuple[str, float, list[str], list[str], str]:
    """Determina si la oferta es Remoto, Híbrido o En sitio junto con su nivel de confianza."""
    scores = {"Remoto": 0.0, "Híbrido": 0.0, "En sitio": 0.0}
    reasons: list[str] = []
    contradictions: list[str] = []
    negated_flags: dict[str, list[str]] = {"Remoto": [], "Híbrido": [], "En sitio": []}
    hybrid_seen = [False]
    layer_used = "rules"

    # Metadatos directos de la página o del portal (JSON-LD o campo is_remote)
    if jsonld_meta and jsonld_meta.get("work_mode"):
        wm0 = jsonld_meta["work_mode"]
        scores[wm0] += 5.5
        if wm0 == "Híbrido":
            hybrid_seen[0] = True
        reasons.append(f"Dato oficial del portal: {wm0}")
        layer_used = "jsonld"
    elif raw_is_remote is True:
        scores["Remoto"] += 4.2
        reasons.append("Marcado como remoto por el portal")
        layer_used = "structured_meta"
    elif raw_is_remote is False:
        scores["En sitio"] += 3.0
        reasons.append("Marcado como presencial por el portal")
        layer_used = "structured_meta"

    # Analizo por orden de importancia: título > ubicación > descripción completa
    _score_work_mode_field(title, 4.0, "título", scores, reasons, negated_flags, hybrid_seen)
    _score_work_mode_field(location, 3.0, "ubicación", scores, reasons, negated_flags, hybrid_seen)
    _score_work_mode_field(description, 2.2, "descripción", scores, reasons, negated_flags, hybrid_seen)

    # Si viene de una bolsa 100% remota y no hay mención híbrida, sumo confianza a Remoto
    if source_id in REMOTE_ONLY_BOARDS:
        scores["Remoto"] += 3.2
        reasons.append(f"Bolsa remota ({source_id})")

    if re.search(r"\b(worldwide|anywhere|global|everywhere)\b", location or "", re.I):
        scores["Remoto"] += 2.0

    # Historial previo de la misma empresa en SQLite (si ya hay al menos 3 ofertas guardadas)
    if company_prior and company_prior.get("total_jobs", 0) >= 3:
        tot = float(company_prior["total_jobs"])
        for mode, key in (("Remoto", "remote_count"), ("Híbrido", "hybrid_count"), ("En sitio", "onsite_count")):
            ratio = company_prior.get(key, 0) / tot
            if ratio >= 0.8:
                scores[mode] += 1.2
                reasons.append(f"Historial de la empresa ({int(ratio * 100)}% {mode})")

    # Si el texto explica explícitamente un esquema híbrido (ej. "Híbrido 3 días teletrabajo" o
    # "presencial y teletrabajo"), es normal que también aparezcan "remoto" y "presencial": no hay conflicto
    if hybrid_seen[0] and scores["Híbrido"] >= 3.0 and not negated_flags["Remoto"]:
        return ("Híbrido", 0.90, reasons, [], layer_used)

    max_score = max(scores.values())
    if max_score <= 0.1:
        # Si el anuncio sí trae descripción real y no menciona teletrabajo ni híbrido, lo normal es que sea presencial
        if len((description or "").strip()) >= 80:
            return ("En sitio", 0.72, ["Sin mención de teletrabajo en la descripción (presencial)"], contradictions, layer_used)
        return ("En sitio", 0.52, ["Anuncio sin descripción completa (asumido En sitio)"], contradictions, layer_used)

    # Solo marco contradicción real si afirma Remoto en un lado y lo niega o exige presencial en otro (sin ser híbrido)
    has_rem_claim = any(r.startswith(("Remoto en", "Marcado como remoto", "Bolsa remota")) for r in reasons)
    if has_rem_claim and negated_flags["Remoto"]:
        contradictions.append(negated_flags["Remoto"][0])
    elif scores["Remoto"] >= 3.0 and scores["En sitio"] >= 3.0 and not hybrid_seen[0]:
        contradictions.append("Mezcla señales fuertes de Remoto y Presencial sin aclarar si es híbrido")

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    winner, top_val = ranked[0]
    runner_up, second_val = ranked[1]

    margin = top_val - max(0.0, second_val)
    if margin >= 4.0 and not contradictions:
        conf = 0.95
    elif margin >= 2.2 and not contradictions:
        conf = 0.88
    elif margin >= 1.2 and not contradictions:
        conf = 0.80
    elif not contradictions:
        conf = 0.68
    else:
        conf = 0.50

    if layer_used == "jsonld" and not contradictions:
        conf = max(conf, 0.96)

    return (winner, round(conf, 2), reasons, contradictions, layer_used)


def classify_modalities(
    *,
    title: str,
    job_type_raw: str,
    description: str,
    salary: str = "",
    jsonld_meta: Optional[dict[str, Any]] = None,
    company_prior: Optional[dict[str, Any]] = None,
) -> tuple[list[str], float, list[str], list[str]]:
    """Determina la jornada real (Part-Time, Full-Time y extras) resolviendo conflictos y menciones falsas."""
    pt_score = 0.0
    ft_score = 0.0
    pt_affirmed = False
    ft_affirmed = False
    pt_negated_msg: Optional[str] = None
    ft_negated_msg: Optional[str] = None
    reasons: list[str] = []
    contradictions: list[str] = []
    secondary: list[str] = []

    full_text = f"{title}\n{job_type_raw}\n{description}"
    allows_both = bool(DUAL_SCHEDULE_RE.search(full_text))

    # Datos directos del JSON-LD si existen
    if jsonld_meta and jsonld_meta.get("employment_types"):
        j_emps = jsonld_meta["employment_types"]
        if "Part-Time" in j_emps:
            pt_score += 5.5
            pt_affirmed = True
            reasons.append("Dato oficial del portal: Part-Time")
        if "Full-Time" in j_emps:
            ft_score += 5.5
            ft_affirmed = True
            reasons.append("Dato oficial del portal: Full-Time")
        if "Part-Time" in j_emps and "Full-Time" in j_emps:
            allows_both = True
        for sec in ("Contrato", "Flexible"):
            if sec in j_emps and sec not in secondary:
                secondary.append(sec)

    # Analizo título, tipo y descripción completa
    for field_text, weight, label in (
        (title, 4.0, "título"),
        (job_type_raw, 3.8, "tipo"),
        (description, 2.2, "descripción"),
    ):
        if not field_text:
            continue
        for m in analyze_pattern_matches(field_text, PART_TIME_RE, kind="part_time"):
            if m.polarity == "affirmed":
                pt_score += weight
                pt_affirmed = True
                reasons.append(f"Part-Time en {label} ('{m.text}')")
                break
            if m.polarity == "negated":
                pt_score -= weight * 1.6
                ft_score += weight * 1.1
                reasons.append(f"Descarta Part-Time en {label}")
                pt_negated_msg = f"Negación de Part-Time en {label}: '{m.clause[:65]}'"

        for m in analyze_pattern_matches(field_text, FULL_TIME_RE, kind="full_time"):
            if m.polarity == "affirmed":
                ft_score += weight
                ft_affirmed = True
                reasons.append(f"Full-Time en {label} ('{m.text}')")
                break
            if m.polarity == "negated":
                ft_score -= weight * 1.5
                pt_score += weight * 1.1
                reasons.append(f"Descarta Full-Time en {label}")
                ft_negated_msg = f"Negación de Full-Time en {label}: '{m.clause[:65]}'"

    # Pistas indirectas de jornada completa (salario anual fuerte o paquete completo de beneficios)
    sal_blob = f"{salary} {description}"
    if STRONG_ANNUAL_SALARY_RE.search(sal_blob) and not ft_negated_msg and not pt_affirmed:
        ft_score += 2.2
        reasons.append("Salario anual típico de jornada completa")
    benefit_hits = len(FULL_TIME_BENEFITS_RE.findall(description or ""))
    if benefit_hits >= 2 and not ft_negated_msg and not pt_affirmed:
        ft_score += 1.6
        reasons.append(f"Paquete de {benefit_hits} beneficios de jornada completa")

    # Historial previo de la empresa (suave, solo desempata)
    if company_prior and company_prior.get("total_jobs", 0) >= 3:
        tot = float(company_prior["total_jobs"])
        if company_prior.get("full_time_count", 0) / tot >= 0.85:
            ft_score += 0.6
        elif company_prior.get("part_time_count", 0) / tot >= 0.80:
            pt_score += 0.6

    # Extras compatibles con cualquier jornada
    for tag_name, rx in (
        ("Fin de semana", WEEKEND_RE),
        ("Flexible", FLEXIBLE_RE),
        ("Contrato", CONTRACT_RE),
    ):
        matches = analyze_pattern_matches(full_text, rx, kind="generic")
        if any(m.polarity == "affirmed" for m in matches) and tag_name not in secondary:
            secondary.append(tag_name)

    modalities: list[str] = []
    if allows_both:
        modalities.extend(["Part-Time", "Full-Time"])
        conf = 0.90
        reasons.append("Acepta tanto Part-Time como Full-Time")
    elif pt_score > 0 or ft_score > 0:
        # Solo marco contradicción si ambos horarios fueron afirmados de forma directa y quedaron empatados
        margin = abs(pt_score - ft_score)
        if pt_affirmed and ft_affirmed and margin < 2.2:
            contradictions.append("Menciona Part-Time y Full-Time de forma contradictoria")
        elif pt_affirmed and pt_negated_msg:
            contradictions.append(pt_negated_msg)
        elif ft_affirmed and ft_negated_msg:
            contradictions.append(ft_negated_msg)

        if pt_score > ft_score:
            modalities.append("Part-Time")
            conf = 0.94 if (margin >= 2.8 and not contradictions) else (0.85 if not contradictions else 0.55)
        elif ft_score > pt_score:
            modalities.append("Full-Time")
            conf = 0.94 if (margin >= 2.8 and not contradictions) else (0.85 if not contradictions else 0.55)
        else:
            modalities.append("Part-Time" if PART_TIME_RE.search(title or "") else "Full-Time")
            conf = 0.52
    else:
        # Si no menciona horario pero tampoco contradice nada, asumo Full-Time sin marcar alerta falsa
        if secondary:
            conf = 0.80
        else:
            modalities.append("Full-Time")
            conf = 0.72
            reasons.append("Sin horario especificado (asumido Full-Time)")

    for sec in secondary:
        if sec not in modalities:
            modalities.append(sec)

    return (modalities, round(conf, 2), reasons, contradictions)
