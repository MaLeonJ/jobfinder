"""Análisis de contexto alrededor de coincidencias: negaciones, frases engañosas y menciones futuras."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Polarity = Literal["affirmed", "negated", "irrelevant"]

# Corto por signos de puntuación o conectores para que una negación no salte a otra frase
CLAUSE_SPLIT_RE = re.compile(
    r"[.!?;,\n\r|•·—–]|\b(?:pero|aunque|sin\s+embargo|mientras|but|however|whereas|although|though)\b",
    re.I,
)

# Frases con "no/sin/not" que hablan de requisitos o beneficios y no niegan la modalidad ni el horario
IGNORE_NEGATION_PHRASES_RE = re.compile(
    r"\b(?:"
    r"sin\s+(?:experiencia(?:\s+previa)?|l[ií]mite(?:s)?|tope(?:s)?|costo(?:s)?|coste(?:s)?|compromiso|intermediarios)|"
    r"no\s+(?:se\s+)?requiere(?:n)?\s+(?:experiencia|estudios|t[ií]tulo|ingl[eé]s)|"
    r"no\s+es\s+necesari[oa]\s+(?:experiencia|t[ií]tulo|veh[ií]culo)|"
    r"no\s+(?:prior\s+)?experience\s+(?:required|needed|necessary)|"
    r"not\s+(?:required|needed|necessary|mandatory|guaranteed|limited|restricted)|"
    r"without\s+(?:prior\s+)?(?:experience|limits|borders|boundaries|commute|commuting)|"
    r"no\s+commut(?:e|ing)"
    r")\b",
    re.I,
)

# Negación justo antes del término (máximo unas pocas palabras puente en la misma cláusula)
PRE_NEGATION_RE = re.compile(
    r"(?:^|\b)(?:"
    r"not|no|non|never|without|except|excluding|cannot|can['’]?t|"
    r"is\s+not|isn['’]?t|are\s+not|aren['’]?t|does\s+not|doesn['’]?t|"
    r"instead\s+of|rather\s+than|"
    r"no\s+es|no\s+son|no\s+aplica|no\s+ofrecemos|no\s+permite|no\s+admitimos|"
    r"sin|excepto|salvo|excluye|en\s+lugar\s+de|nada\s+de|ni"
    r")\s+"
    r"(?:(?:a|an|the|un|una|el|la|los|las|de|del|para|en|por|con|es|son|ser[aá]|"
    r"this|esta|este|el\s+costo|el\s+plazo|ni\s+el\s+plazo|contrataci[oó]n|puesto|rol|role|position|job|"
    r"work|trabajo|modalidad|esquema|100%|fully|completely|truly|strictly|purely|necessarily)\s+){0,4}$",
    re.I,
)

# Negación justo después del término (permite pares como "remote and hybrid work is not guaranteed")
POST_NEGATION_RE = re.compile(
    r"^\s*(?:(?:and|or|/)\s+(?:hybrid|remote|telework|h[ií]brid[oa]|remot[eo])\s+)?"
    r"(?:(?:work|options?|arrangements?|positions?|roles?|schedules?|trabajo|modalidad)\s+){0,2}"
    r"(?:(?:is|are|may\s+be|es|son)\s+)?"
    r"(?:"
    r"not\s+available|not\s+allowed|not\s+permitted|not\s+possible|not\s+offered|not\s+supported|"
    r"not\s+guaranteed|not\s+approved|not\s+an\s+option|not\s+eligible|"
    r"unavailable|prohibited|no\s+disponible|no\s+permitid[oa]|no\s+aplica|no\s+habilitad[oa]|no\s+garantizad[oa]"
    r")\b",
    re.I,
)

# Usos de "remote/remoto" que son parte del cargo o del equipo y no dicen si el trabajo es desde casa
REMOTE_NON_WORKMODE_AFTER_RE = re.compile(
    r"^\s*(?:"
    r"team(?:s)?|colleague(?:s)?|client(?:s)?|customer(?:s)?|user(?:s)?|staff|employee(?:s)?|worker(?:s)?|"
    r"desktop|control(?:led)?|sensing|access|server(?:s)?|machine(?:s)?|device(?:s)?|system(?:s)?|"
    r"monitoring|troubleshooting|diagnostics|operator|operation(?:s)?|piloting|site(?:s)?|location(?:s)?|"
    r"area(?:s)?|region(?:s)?|office(?:s)?|branch(?:es)?|warehouse(?:s)?|campus|"
    r"support\s+(?:engineer|specialist|technician|analyst|agent|desk|to|for)|"
    r"assistance\s+(?:to|for)|"
    r"a\s+clientes|a\s+usuarios|t[eé]cnico\s+a\s+clientes"
    r")\b",
    re.I,
)

REMOTE_NON_WORKMODE_BEFORE_RE = re.compile(
    r"\b(?:"
    r"robot|drone|uav|camera|sensor|escritorio|control|acceso|servidor(?:es)?|soporte|asistencia|"
    r"colaborar\s+con\s+(?:nuestro\s+|el\s+)?equipo|coordinar\s+con\s+(?:el\s+)?equipo|"
    r"work(?:ing)?\s+with\s+(?:our\s+|a\s+)?|collaborat(?:e|ing)\s+with\s+(?:our\s+|a\s+)?|"
    r"manage\s+(?:our\s+|a\s+)?|supporting\s+(?:our\s+)?"
    r")\s*$",
    re.I,
)

# Menciones de "in-person / on-site" que son solo eventos puntuales o retiros de empresa, no trabajo presencial diario
ONSITE_OCCASIONAL_RE = re.compile(
    r"\b(?:"
    r"(?:annual|yearly|quarterly|occasional|optional|team)\s+(?:in[\s-]?person|on[\s-]?site|offsite)|"
    r"(?:in[\s-]?person|on[\s-]?site)\s+(?:retreat|offsite|meetup|gathering|summit|conference|event|events|meetings?)|"
    r"meet\s+in[\s-]?person\s+(?:once|twice|\d+\s+times)\s+a\s+year"
    r")\b",
    re.I,
)

# Menciones de "part-time" que son solo etapa inicial, estudios o frases descartando ese perfil
PART_TIME_NON_SCHEDULE_RE = re.compile(
    r"\b(?:"
    r"part[\s-]?time\s+(?:student|degree|study|studies|mba|program)|"
    r"(?:start(?:\s+out)?|begin|starting|ramp(?:\s+up)?|transition|convert)\s+(?:as\s+|from\s+)?part[\s-]?time|"
    r"part[\s-]?time\s+to\s+full[\s-]?time|"
    r"empezar\s+(?:a\s+|como\s+)?medio\s+tiempo|"
    r"if\s+you\s+(?:need|want|are\s+looking\s+for)\b[^.!?]{0,60}\bpart[\s-]?time\b[^.!?]{0,80}\b(?:not\s+the\s+right\s+fit|not\s+for\s+you|keep\s+looking|not\s+a\s+fit)"
    r")\b",
    re.I,
)

# Menciones de "full-time" que NO significan que el puesto actual sea jornada completa:
# - posibilidad futura ("may grow into full-time", "posibilidad de pasar a tiempo completo")
# - fracción de jornada ("50% of full-time workload")
# - salario calculado a equivalencia completa ("op basis van fulltime", "full-time equivalent", "FTE")
# - experiencia previa o estudios ("2 years of full-time experience", "full-time student")
FULL_TIME_NON_SCHEDULE_RE = re.compile(
    r"\b(?:"
    r"(?:may|might|could|can)\s+(?:grow|turn|evolve|lead|transition|convert|expand|develop)\s+into\s+(?:a\s+)?|"
    r"(?:potential|opportunity|option|possibility|chance|path|pathway)\s+(?:to|for|of)\s+(?:grow(?:ing)?\s+into\s+|becom(?:e|ing)\s+|transition(?:ing)?\s+to\s+|convert(?:ing)?\s+to\s+)?(?:a\s+)?|"
    r"(?:eventually|future)\s+(?:become\s+)?(?:a\s+)?|"
    r"(?:posibilidad|opci[oó]n|oportunidad)\s+de\s+(?:pasar\s+a\s+|convertirse\s+en\s+|crecer\s+a\s+)?|"
    r"(?:puede|podr[ií]a)\s+(?:pasar\s+a|convertirse\s+en|crecer\s+a)\s+(?:un\s+puesto\s+)?|"
    r"(?:\d{1,2}\s*%|half|fraction)\s+of\s+(?:a\s+)?|"
    r"(?:op\s+basis\s+van|based\s+on|pro[\s-]?rata|equivalente\s+a|base)\s+(?:a\s+)?|"
    r"(?:years?|a[nñ]os)\s+(?:of|de)\s+(?:relevant\s+|prior\s+)?(?:professional\s+)?"
    r")(?:full[\s-]?time|fulltime|tiempo\s+completo|jornada\s+completa)\b|"
    r"\b(?:full[\s-]?time|fulltime)\s+(?:equivalent|basis|workload|student|degree|studies|experience)\b",
    re.I,
)


@dataclass(frozen=True)
class ContextMatch:
    text: str
    polarity: Polarity
    clause: str


def _extract_clause_around(text: str, start: int, end: int) -> tuple[str, str, str]:
    """Devuelve el fragmento previo, el texto encontrado y el fragmento posterior de la misma cláusula."""
    left_slice = text[max(0, start - 150) : start]
    right_slice = text[end : min(len(text), end + 150)]

    left_breaks = list(CLAUSE_SPLIT_RE.finditer(left_slice))
    left_clause = left_slice[left_breaks[-1].end() :] if left_breaks else left_slice

    right_break = CLAUSE_SPLIT_RE.search(right_slice)
    right_clause = right_slice[: right_break.start()] if right_break else right_slice

    return (left_clause.strip(), text[start:end], right_clause.strip())


def _extract_sentence_around(text: str, start: int, end: int) -> str:
    """Devuelve la oración completa alrededor del match (útil para condicionales con comas)."""
    left = text[max(0, start - 180) : start]
    right = text[end : min(len(text), end + 180)]
    l_end = max(left.rfind("."), left.rfind("\n"), left.rfind("!"), left.rfind("?"))
    r_idx = [i for i in (right.find("."), right.find("\n"), right.find("!"), right.find("?")) if i >= 0]
    r_end = min(r_idx) if r_idx else len(right)
    return f"{left[l_end + 1 :]} {text[start:end]} {right[:r_end]}".strip()


def _head_words(text: str, max_words: int = 5) -> str:
    words = text.split()
    return " ".join(words[:max_words]) if words else ""


def analyze_pattern_matches(
    text: str,
    pattern: re.Pattern[str],
    *,
    kind: Literal["remote", "onsite", "part_time", "full_time", "generic"] = "generic",
) -> list[ContextMatch]:
    """Revisa cada coincidencia para saber si afirma, niega o es irrelevante por contexto."""
    if not text:
        return []
    out: list[ContextMatch] = []
    for m in pattern.finditer(text):
        left, matched, right = _extract_clause_around(text, m.start(), m.end())
        clause = f"{left} {matched} {right}".strip()

        # 1. Descarto menciones que no describen la modalidad/horario real del puesto
        if kind == "remote":
            low_m = matched.lower()
            if low_m in ("remote", "remoto", "remota", "remotely"):
                if REMOTE_NON_WORKMODE_AFTER_RE.search(right) or REMOTE_NON_WORKMODE_BEFORE_RE.search(left):
                    out.append(ContextMatch(text=matched, polarity="irrelevant", clause=clause))
                    continue
        elif kind == "onsite":
            if ONSITE_OCCASIONAL_RE.search(clause):
                out.append(ContextMatch(text=matched, polarity="irrelevant", clause=clause))
                continue
        elif kind == "part_time":
            sentence = _extract_sentence_around(text, m.start(), m.end())
            if PART_TIME_NON_SCHEDULE_RE.search(sentence):
                out.append(ContextMatch(text=matched, polarity="irrelevant", clause=clause))
                continue
        elif kind == "full_time":
            sentence = _extract_sentence_around(text, m.start(), m.end())
            if FULL_TIME_NON_SCHEDULE_RE.search(clause) or FULL_TIME_NON_SCHEDULE_RE.search(sentence):
                out.append(ContextMatch(text=matched, polarity="irrelevant", clause=clause))
                continue

        # 2. Enmascaro frases tipo "sin experiencia" o "not guaranteed" antes de buscar negaciones reales
        left_clean = IGNORE_NEGATION_PHRASES_RE.sub(" ", left).strip()
        left_probe = f"{left_clean} " if left_clean else ""
        post_window = _head_words(right, 7)

        if PRE_NEGATION_RE.search(left_probe) or POST_NEGATION_RE.search(post_window):
            out.append(ContextMatch(text=matched, polarity="negated", clause=clause))
            continue

        out.append(ContextMatch(text=matched, polarity="affirmed", clause=clause))
    return out
