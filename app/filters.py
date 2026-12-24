"""Limpieza de texto, análisis automático de tecnologías, regiones US y motor de filtrado."""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit

from dateutil import parser as dateutil_parser

from app.classifier import classify_job, compute_content_hash
from app.classifier.scoring import classify_modalities as _classify_modalities_v2
from app.classifier.scoring import classify_work_mode as _classify_work_mode_v2
from app.models import FilterRequest, JobIn

TAG_STRIP_RE = re.compile(r"<[^>]+>")
CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)
MD_SEP_RE = re.compile(r"[=\-_~*]{4,}")
MD_BOLD_RE = re.compile(r"\*\*|__|(?<!\S)#{1,6}\s+")
WS_RE = re.compile(r"\s+")

# Detección de horario (jornada)
PART_TIME_RE = re.compile(
    r"\b(part[\s-]?time|medio\s+tiempo|media\s+jornada|jornada\s+parcial|tiempo\s+parcial|"
    r"(?:10|15|20|24|25|30)\s*h(?:rs|ours|oras)?(?:/|\s*per|\s*por|\s*sem)?|"
    r"turno\s+de\s+(?:ma[nñ]ana|tarde)|half[\s-]?time)\b",
    re.I,
)
WEEKEND_RE = re.compile(
    r"\b(weekend(?:s)?|fin(?:es)?\s+de\s+semana|s[aá]bado(?:s)?\s+y\s+domingo(?:s)?|"
    r"saturday\s+and\s+sunday|sat[\s/-]+sun)\b",
    re.I,
)
FLEXIBLE_RE = re.compile(
    r"\b(flexible|flex\s+hours|horario\s+flexible|async(?:hronous)?|as[ií]ncrono|"
    r"work\s+at\s+your\s+own\s+pace|self[\s-]?paced|por\s+horas|per\s+hour|"
    r"choose\s+your\s+hours|horario\s+libre)\b",
    re.I,
)
CONTRACT_RE = re.compile(
    r"\b(contract(?:or)?|contrato|freelance(?:r)?|por\s+proyecto|project[\s-]?based|"
    r"aut[oó]nomo|b2b|1099|temporary|temporal|gig|task[\s-]?based|intern(?:ship)?|pr[aá]ctica(?:s)?|becario)\b",
    re.I,
)
FULL_TIME_RE = re.compile(
    r"\b(full[\s-]?time|tiempo\s+completo|jornada\s+completa|40\s*h(?:rs|ours|oras)?)\b",
    re.I,
)

# Detección de modalidad (Remoto / Híbrido / En sitio) en título, ubicación y descripción
HYBRID_RE = re.compile(
    r"\b(h[ií]brid[oa]|hybrid|semi[\s-]?presencial|semipresencial|"
    r"[1-4]\s*d[ií]as\s+(?:en\s+)?(?:la\s+)?oficina|[1-4]\s*days\s+(?:in[\s-]?office|on[\s-]?site))\b",
    re.I,
)
REMOTE_WORK_RE = re.compile(
    r"\b(remot[eo]|teletrabajo|work\s+from\s+home|\bwfh\b|home\s+office|desde\s+casa|"
    r"100%\s*remoto|fully\s+remote|work\s+from\s+anywhere|en\s+remoto|a\s+distancia|trabajo\s+online)\b",
    re.I,
)
ONSITE_WORK_RE = re.compile(
    r"\b(presencial|on[\s-]?site|onsite|in[\s-]?person|en\s+oficina|en\s+sitio|en\s+sede|"
    r"work\s+from\s+office|\bwfo\b|office[\s-]?based|trabajo\s+en\s+oficina)\b",
    re.I,
)
REMOTE_ONLY_SOURCES = {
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

# Pistas de idioma
SPANISH_HINTS_RE = re.compile(
    r"\b(buscamos|se\s+busca|vacante|contratando|teletrabajo|trabajo\s+remoto|"
    r"medio\s+tiempo|media\s+jornada|jornada\s+parcial|jornada\s+completa|"
    r"atenci[oó]n\s+al\s+cliente|soporte\s+t[eé]cnico|asistente\s+virtual|"
    r"desarrollador|programador|requisitos|experiencia|sueldo|salario|postular|"
    r"ofrecemos|empresa|funciones|horario|espa[nñ]ol|ventas|administrativo|"
    r"practicante|teleoperador|biling[uü]e|remoto)\b",
    re.I,
)
ENGLISH_HINTS_RE = re.compile(
    r"\b(we\s+are\s+hiring|looking\s+for|remote|software|engineer|developer|"
    r"assistant|customer\s+support|requirements|experience|salary|apply|"
    r"full[\s-]?time|part[\s-]?time|contract|flexible|responsibilities|"
    r"benefits|skills|team|work\s+from\s+home|english|spanish)\b",
    re.I,
)
BILINGUAL_RE = re.compile(
    r"\b(biling[uü]e|bilingual|english\s*[/&+]\s*spanish|spanish\s*[/&+]\s*english|"
    r"ingl[eé]s\s+y\s+espa[nñ]ol|espa[nñ]ol\s+e\s+ingl[eé]s)\b",
    re.I,
)

REL_DATE_RE = re.compile(
    r"(?:hace|ago)?\s*(\d+)\s*(min(?:uto)?s?|hora?s?|hour?s?|hr?s?|d[ií]a?s?|day?s?|semana?s?|week?s?|mes(?:es)?|month?s?)\s*(?:ago)?",
    re.I,
)
EXPLICIT_ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
EXPLICIT_DMY_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b")
SPANISH_MONTHS = {
    "ene": 1, "enero": 1,
    "feb": 2, "febrero": 2,
    "mar": 3, "marzo": 3,
    "abr": 4, "abril": 4,
    "may": 5, "mayo": 5,
    "jun": 6, "junio": 6,
    "jul": 7, "julio": 7,
    "ago": 8, "agosto": 8,
    "sep": 9, "sept": 9, "septiembre": 9, "setiembre": 9,
    "oct": 10, "octubre": 10,
    "nov": 11, "noviembre": 11,
    "dic": 12, "diciembre": 12,
}
SPANISH_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+(?:de\s+)?(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|ene|feb|mar|abr|may|jun|jul|ago|sept?|oct|nov|dic)\.?(?:\s+de|\s*,)?\s+(20\d{2})\b",
    re.I,
)

# Patrones precisos de tecnologías/roles para auto-etiquetado y separación limpia (C#, C++, .NET, etc.)
AUTO_TAG_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("C#", re.compile(r"(?<![a-z0-9])(c#|c\s*sharp|csharp)(?![a-z0-9])", re.I)),
    ("C++", re.compile(r"(?<![a-z0-9])(c\+\+|cpp|c\s+plus\s+plus)(?![a-z0-9])", re.I)),
    (".NET", re.compile(r"(?<![a-z0-9])(\.net|dotnet|asp\.net)(?![a-z0-9])", re.I)),
    ("Python", re.compile(r"(?<![a-z0-9])(python|django|fastapi|flask|pandas)(?![a-z])", re.I)),
    ("Java", re.compile(r"(?<![a-z0-9])(java|spring\s*boot)(?![a-z])", re.I)),
    ("JavaScript", re.compile(r"(?<![a-z0-9])(javascript|ecmascript)(?![a-z])", re.I)),
    ("TypeScript", re.compile(r"(?<![a-z0-9])typescript(?![a-z])", re.I)),
    ("React", re.compile(r"(?<![a-z0-9])(react|reactjs|react\.js|next\.js|nextjs)(?![a-z])", re.I)),
    ("Node.js", re.compile(r"(?<![a-z0-9])(node\.js|nodejs)(?![a-z])", re.I)),
    ("Vue", re.compile(r"(?<![a-z0-9])(vue|vuejs|vue\.js|nuxt)(?![a-z])", re.I)),
    ("Angular", re.compile(r"(?<![a-z0-9])angular(?![a-z])", re.I)),
    ("PHP", re.compile(r"(?<![a-z0-9])(php|laravel|symfony)(?![a-z])", re.I)),
    ("WordPress", re.compile(r"(?<![a-z0-9])(wordpress|woocommerce|elementor)(?![a-z])", re.I)),
    ("Go", re.compile(r"(?<![a-z0-9])(golang|go\s+developer|go\s+engineer)(?![a-z])", re.I)),
    ("Rust", re.compile(r"(?<![a-z0-9])(rust\s+developer|rust\s+engineer|rustlang|\brust\b)(?![a-z])", re.I)),
    ("Ruby", re.compile(r"(?<![a-z0-9])(ruby|rails)(?![a-z])", re.I)),
    ("SQL", re.compile(r"(?<![a-z0-9])(sql|mysql|postgres|postgresql|sqlite|sql\s*server|pl/sql|tsql)(?![a-z])", re.I)),
    ("AWS", re.compile(r"(?<![a-z0-9])(aws|amazon\s+web\s+services)(?![a-z])", re.I)),
    ("Azure", re.compile(r"(?<![a-z0-9])azure(?![a-z])", re.I)),
    ("Docker/K8s", re.compile(r"(?<![a-z0-9])(docker|kubernetes|k8s)(?![a-z])", re.I)),
    ("Linux", re.compile(r"(?<![a-z0-9])(linux|ubuntu|bash|sysadmin)(?![a-z])", re.I)),
    ("DevOps", re.compile(r"(?<![a-z0-9])(devops|sre|ci/cd|terraform)(?![a-z])", re.I)),
    ("QA/Testing", re.compile(r"(?<![a-z0-9])(qa|quality\s+assurance|tester|playwright|selenium|pytest|cypress)(?![a-z])", re.I)),
    ("IA/LLM", re.compile(r"(?<![a-z0-9])(llm|ai\s+trainer|machine\s+learning|openai|langchain|prompt\s+engineer|inteligencia\s+artificial)(?![a-z])", re.I)),
    ("Data", re.compile(r"(?<![a-z0-9])(data\s+engineer|data\s+analyst|data\s+scientist|power\s*bi|tableau|etl)(?![a-z])", re.I)),
    ("Soporte TI", re.compile(r"(?<![a-z0-9])(soporte\s+t[eé]cnico|technical\s+support|help\s*desk|service\s*desk|it\s+support)(?![a-z])", re.I)),
    ("Call Center", re.compile(r"(?<![a-z0-9])(call\s*center|contact\s*center|teleoperador|telemarketing|atenci[oó]n\s+telef[oó]nica)(?![a-z])", re.I)),
    ("Ventas", re.compile(r"(?<![a-z0-9])(ventas|sales|comercial|account\s+executive|sdr|bdr)(?![a-z])", re.I)),
    ("Asistente Virtual", re.compile(r"(?<![a-z0-9])(asistente\s+virtual|virtual\s+assistant|executive\s+assistant|back\s*office)(?![a-z])", re.I)),
]

# Equivalencias técnicas para que buscar "c#" encuentre "csharp", "c++" encuentre "cpp", ".net" encuentre "dotnet", etc.
TECH_ALIASES: dict[str, tuple[str, ...]] = {
    "c#": ("c#", "csharp", "c-sharp", "c sharp"),
    "csharp": ("c#", "csharp", "c-sharp", "c sharp"),
    "c++": ("c++", "cpp", "c plus plus"),
    "cpp": ("c++", "cpp", "c plus plus"),
    ".net": (".net", "dotnet", "asp.net", "aspnet"),
    "dotnet": (".net", "dotnet", "asp.net", "aspnet"),
    "node": ("node.js", "nodejs", "node"),
    "node.js": ("node.js", "nodejs", "node js"),
    "nodejs": ("node.js", "nodejs", "node js"),
    "next.js": ("next.js", "nextjs", "next js"),
    "nextjs": ("next.js", "nextjs", "next js"),
    "vue": ("vue", "vue.js", "vuejs"),
    "vue.js": ("vue", "vue.js", "vuejs"),
    "react": ("react", "react.js", "reactjs"),
    "reactjs": ("react", "react.js", "reactjs"),
    "js": ("js", "javascript"),
    "ts": ("ts", "typescript"),
    "golang": ("golang", "go developer", "go engineer"),
    "postgres": ("postgres", "postgresql"),
    "postgresql": ("postgres", "postgresql"),
    "k8s": ("k8s", "kubernetes"),
    "kubernetes": ("k8s", "kubernetes"),
    "aws": ("aws", "amazon web services"),
    "qa": ("qa", "quality assurance", "qa engineer", "tester"),
    "frontend": ("frontend", "front-end", "front end"),
    "backend": ("backend", "back-end", "back end"),
    "fullstack": ("fullstack", "full-stack", "full stack"),
    "call center": ("call center", "contact center", "teleoperador", "teleoperadora"),
    "atencion al cliente": ("atencion al cliente", "customer support", "customer service", "soporte al cliente"),
}

COUNTRY_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    ("Venezuela", "LATAM", re.compile(r"\b(venezuela|caracas|maracaibo|valencia\s*,?\s*ve|vzla)\b", re.I)),
    ("Chile", "LATAM", re.compile(r"\b(chile|santiago\s+de\s+chile|chiletrabajos|\bcl\b)\b", re.I)),
    ("México", "LATAM", re.compile(r"\b(m[eé]xico|mexico|cdmx|guadalajara|monterrey)\b", re.I)),
    ("Colombia", "LATAM", re.compile(r"\b(colombia|bogot[aá]|medell[ií]n|cali)\b", re.I)),
    ("Argentina", "LATAM", re.compile(r"\b(argentina|buenos\s+aires|c[oó]rdoba\s*,?\s*ar)\b", re.I)),
    ("Perú", "LATAM", re.compile(r"\b(per[uú]|peru|lima)\b", re.I)),
    ("España", "Europa", re.compile(r"\b(espa[nñ]a|spain|madrid|barcelona|valencia\s*,?\s*es|sevilla|m[aá]laga|bilbao)\b", re.I)),
    (
        "Estados Unidos",
        "Norteamérica",
        re.compile(
            r"\b(united\s+states|usa|u\.s\.a\.?|u\.s\.|us\s+remote|new\s+york|california|texas|florida|"
            r"washington|illinois|massachusetts|georgia|colorado|virginia|north\s+carolina|"
            r"san\s+francisco|los\s+angeles|seattle|austin|dallas|houston|miami|boston|chicago|atlanta|denver)\b|"
            r",\s*(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)\b",
            re.I,
        ),
    ),
    ("Canadá", "Norteamérica", re.compile(r"\b(canada|canad[aá]|toronto|vancouver|montreal)\b", re.I)),
    ("Reino Unido", "Europa", re.compile(r"\b(united\s+kingdom|\buk\b|london|england|scotland)\b", re.I)),
    ("Alemania", "Europa", re.compile(r"\b(germany|alemania|berlin|munich|m[uü]nchen|deutschland)\b", re.I)),
]

REGION_ONLY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("Worldwide", re.compile(r"\b(worldwide|anywhere|global|international|remote\s*-\s*global|everywhere|all\s+countries|todo\s+el\s+mundo)\b", re.I)),
    ("LATAM", re.compile(r"\b(latam|latin\s+america|latinoam[eé]rica|south\s+america|sudam[eé]rica|hispanohablante|uruguay|ecuador|costa\s+rica|panam[aá]|paraguay|bolivia|guatemala|dominicana)\b", re.I)),
    ("Norteamérica", re.compile(r"\b(north\s+america|norteam[eé]rica|americas|na\s+remote)\b", re.I)),
    ("Europa", re.compile(r"\b(europe|europa|emea|\beu\b|european\s+union|france|italy|portugal|netherlands|poland|ireland|sweden|switzerland)\b", re.I)),
]

# Regiones y estados de Estados Unidos (para el sub-selector de Estados Unidos)
US_SUBREGION_PATTERNS: dict[str, re.Pattern[str]] = {
    "Este (East Coast)": re.compile(
        r"\b(east\s+coast|est\b|et\b|new\s+york|nyc|brooklyn|manhattan|boston|massachusetts|philadelphia|pennsylvania|"
        r"new\s+jersey|connecticut|maryland|baltimore|washington\s*,?\s*d\.?c\.?|virginia|delaware|maine|vermont|"
        r"new\s+hampshire|rhode\s+island|north\s+carolina|south\s+carolina|georgia|atlanta|florida|miami|orlando|tampa)\b|"
        r",\s*(NY|MA|PA|NJ|CT|MD|DC|VA|DE|ME|VT|NH|RI|NC|SC|GA|FL)\b",
        re.I,
    ),
    "Oeste (West Coast)": re.compile(
        r"\b(west\s+coast|pst\b|pt\b|california|san\s+francisco|los\s+angeles|san\s+diego|san\s+jose|bay\s+area|silicon\s+valley|"
        r"seattle|bellevue|washington\s+state|oregon|portland|nevada|las\s+vegas|arizona|phoenix|colorado|denver|utah|salt\s+lake|idaho|hawaii|alaska)\b|"
        r",\s*(CA|WA|OR|NV|AZ|CO|UT|ID|HI|AK|MT|WY|NM)\b",
        re.I,
    ),
    "Centro (Midwest)": re.compile(
        r"\b(midwest|cst\b|chicago|illinois|ohio|columbus|cleveland|michigan|detroit|minnesota|minneapolis|"
        r"wisconsin|milwaukee|indiana|indianapolis|missouri|st\.?\s+louis|kansas|iowa|nebraska)\b|"
        r",\s*(IL|OH|MI|MN|WI|IN|MO|KS|IA|NE|ND|SD)\b",
        re.I,
    ),
    "Sur (South)": re.compile(
        r"\b(texas|austin|dallas|houston|san\s+antonio|florida|miami|orlando|tampa|georgia|atlanta|savannah|"
        r"north\s+carolina|charlotte|raleigh|tennessee|nashville|virginia|louisiana|new\s+orleans|alabama|kentucky|oklahoma|arkansas|south\s+carolina)\b|"
        r",\s*(TX|FL|GA|NC|SC|TN|VA|LA|AL|KY|OK|AR|MS|WV)\b",
        re.I,
    ),
    "California": re.compile(r"\b(california|san\s+francisco|los\s+angeles|san\s+diego|san\s+jose|oakland|sacramento|palo\s+alto|bay\s+area)\b|,\s*CA\b", re.I),
    "Nueva York": re.compile(r"\b(new\s+york|nyc|manhattan|brooklyn|buffalo|albany)\b|,\s*NY\b", re.I),
    "Texas": re.compile(r"\b(texas|austin|dallas|houston|san\s+antonio|fort\s+worth)\b|,\s*TX\b", re.I),
    "Florida": re.compile(r"\b(florida|miami|orlando|tampa|jacksonville|tallahassee|fort\s+lauderdale)\b|,\s*FL\b", re.I),
    "Washington": re.compile(r"\b(seattle|bellevue|tacoma|spokane|redmond|washington\s+state)\b|,\s*WA\b", re.I),
    "Illinois": re.compile(r"\b(illinois|chicago|naperville|itasca)\b|,\s*IL\b", re.I),
    "Massachusetts": re.compile(r"\b(massachusetts|boston|cambridge\s*,?\s*ma)\b|,\s*MA\b", re.I),
    "Georgia": re.compile(r"\b(georgia|atlanta|savannah|alpharetta)\b|,\s*GA\b", re.I),
    "Colorado": re.compile(r"\b(colorado|denver|boulder|colorado\s+springs)\b|,\s*CO\b", re.I),
    "Virginia": re.compile(r"\b(virginia|arlington|reston|mclean|richmond|herndon)\b|,\s*VA\b", re.I),
    "North Carolina": re.compile(r"\b(north\s+carolina|charlotte|raleigh|durham|chapel\s+hill)\b|,\s*NC\b", re.I),
}

WINDOW_HOURS = {
    "24h": 24,
    "48h": 48,
    "72h": 72,
    "7d": 168,
    "all": None,
}


def strip_accents(text: str) -> str:
    """Quita tildes y pasa a minúsculas preservando símbolos técnicos (#, +, .)."""
    if not text:
        return ""
    if text.isascii():
        return text.lower()
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def build_search_blob(title: str, company: str, location: str, description: str, tags: list[str]) -> str:
    """Precalcula el texto normalizado una sola vez al guardar la vacante para filtrar en milisegundos."""
    return strip_accents(f"{title} {company} {location} {description} {' '.join(tags or [])}")


def extract_auto_tags(title: str, description: str, raw_tags: list[str]) -> list[str]:
    """Analiza título y descripción completa para etiquetar tecnologías (C#, C++, .NET, Python, etc.) y roles clave."""
    text = f"{title} {' '.join(raw_tags or [])} {description}"
    found: list[str] = []
    seen: set[str] = set()

    for label, rx in AUTO_TAG_RULES:
        if rx.search(text):
            low = label.lower()
            if low not in seen:
                seen.add(low)
                found.append(label)

    # Conservo también etiquetas originales útiles descartando nombres de portales o países ya mostrados arriba
    noise = {
        "remote", "direct", "linkedin", "indeed", "glassdoor", "remotive", "jobspresso",
        "nodesk", "wwr", "anywhere", "computrabajo", "adzuna", "infoempleo", "jobsora",
        "greenhouse", "lever", "ashby", "hacker news", "reddit",
        "united states", "usa", "mexico", "méxico", "spain", "españa", "colombia",
        "chile", "argentina", "peru", "perú", "venezuela", "canada", "canadá",
        "united kingdom", "germany", "alemania", "latam", "worldwide", "global",
    }
    for t in raw_tags or []:
        ts = str(t).strip()
        low = ts.lower()
        if ts and low not in seen and low not in noise and len(ts) <= 30:
            seen.add(low)
            found.append(ts)
    return found[:12]


def clean_html(raw: str, max_len: int = 2400) -> str:
    """Limpia etiquetas HTML, CDATA y ruido Markdown (===, ---, **) de las descripciones."""
    if not raw:
        return ""
    txt = CDATA_RE.sub(r"\1", str(raw))
    txt = html.unescape(TAG_STRIP_RE.sub(" ", txt))
    txt = MD_SEP_RE.sub(" ", txt)
    txt = MD_BOLD_RE.sub("", txt)
    txt = WS_RE.sub(" ", txt).strip()
    if len(txt) > max_len:
        return txt[: max_len - 3].rstrip() + "..."
    return txt


# Parámetros de query que identifican una vacante específica (no tracking)
IDENTITY_QUERY_PARAMS = {
    "jk",            # Indeed (?jk=...)
    "jl",            # Glassdoor (?jl=...)
    "id",            # Hacker News (?id=...) y portales genéricos
    "job_id",
    "jobid",
    "jid",
    "gh_jid",        # Greenhouse embebido (?gh_jid=...)
    "ashby_jid",     # Ashby embebido
    "currentjobid",  # LinkedIn collections (?currentJobId=...)
    "vacancy",
    "vacancy_id",
    "offer",
    "offer_id",
    "posting_id",
    "ad_id",
    "req_id",
}


def compute_job_id(url: str, title: str, company: str) -> str:
    """Genera un ID único por URL preservando parámetros identificadores (?jk=, ?jl=, ?id=) y limpiando tracking."""
    raw_u = (url or "").strip()
    if raw_u:
        parts = urlsplit(raw_u)
        if parts.scheme and parts.netloc:
            base = f"{parts.scheme}://{parts.netloc}{parts.path}".lower().rstrip("/")
        else:
            base = raw_u.split("?")[0].split("#")[0].strip().lower().rstrip("/")
        if base:
            kept: list[tuple[str, str]] = []
            for k, v in parse_qsl(parts.query, keep_blank_values=False):
                kl = k.lower()
                val = v.strip()
                if kl in IDENTITY_QUERY_PARAMS and val:
                    # Si gh_jid ya viene en el path (/jobs/12345?gh_jid=12345), mantengo compatibilidad con IDs previos
                    if kl == "gh_jid" and f"/{val.lower()}" in parts.path.lower():
                        continue
                    kept.append((kl, val))
            if kept:
                kept.sort()
                clean_u = f"{base}?{urlencode(kept)}"
            else:
                clean_u = base
            key = f"url:{clean_u}"
            return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    t = re.sub(r"\W+", "", strip_accents(title))
    c = re.sub(r"\W+", "", strip_accents(company))
    key = f"tc:{t}|{c}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def to_utc_iso(val: dt.datetime) -> str:
    """Formatea cualquier datetime en UTC fijo (YYYY-MM-DDTHH:MM:SSZ) para ordenar y filtrar exacto en SQLite."""
    utc_dt = val.astimezone(dt.timezone.utc) if val.tzinfo else val.replace(tzinfo=dt.timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _clamp_date(parsed: dt.datetime, now: dt.datetime) -> tuple[dt.datetime, bool]:
    """Descarta fechas imposibles (futuras o anteriores a 2018); devuelve (fecha, fue_estimada)."""
    if parsed > now + dt.timedelta(hours=2):
        return now, True
    if parsed.year < 2018:
        return now, True
    return parsed, False


def parse_any_date_with_flag(val: Any) -> tuple[dt.datetime, bool]:
    """Convierte cualquier fecha a UTC válido e indica si tuvo que estimarse (True = portal sin fecha)."""
    now = dt.datetime.now(dt.timezone.utc)
    if val is None or val == "":
        return now, True
    if isinstance(val, dt.datetime):
        d = val.astimezone(dt.timezone.utc) if val.tzinfo else val.replace(tzinfo=dt.timezone.utc)
        return _clamp_date(d, now)
    if isinstance(val, dt.date):
        return _clamp_date(dt.datetime(val.year, val.month, val.day, tzinfo=dt.timezone.utc), now)
    if isinstance(val, (int, float)):
        try:
            ts = float(val)
            if ts > 1e12:
                ts /= 1000.0
            return _clamp_date(dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc), now)
        except Exception:
            return now, True

    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return now, True

    if len(s) >= 19 and s[4] == "-" and s[7] == "-":
        try:
            iso = s.replace("Z", "+00:00")
            parsed = dt.datetime.fromisoformat(iso)
            d = parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
            return _clamp_date(d, now)
        except ValueError:
            pass

    if s.isdigit():
        try:
            ts = float(s)
            if ts > 1e12:
                ts /= 1000.0
            return _clamp_date(dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc), now)
        except Exception:
            pass

    low = strip_accents(s)

    # Fechas con meses en español (ej. "15 de Diciembre de 2026" en Chiletrabajos o portales hispanos)
    m_es = SPANISH_DATE_RE.search(low)
    if m_es:
        try:
            day = int(m_es.group(1))
            month = SPANISH_MONTHS[m_es.group(2).lower()]
            year = int(m_es.group(3))
            return _clamp_date(dt.datetime(year, month, day, tzinfo=dt.timezone.utc), now)
        except (ValueError, KeyError):
            pass

    if any(w in low for w in ("hoy", "today", "just now", "recien", "ahora")):
        return now, False
    if "ayer" in low or "yesterday" in low:
        return now - dt.timedelta(days=1), False

    m = REL_DATE_RE.search(low)
    if m:
        num = int(m.group(1))
        unit = m.group(2)
        if unit.startswith("min"):
            return now - dt.timedelta(minutes=num), False
        if unit.startswith(("hor", "hour", "hr")):
            return now - dt.timedelta(hours=num), False
        if unit.startswith(("di", "day")):
            return now - dt.timedelta(days=num), False
        if unit.startswith(("sem", "week")):
            return now - dt.timedelta(weeks=num), False
        if unit.startswith(("mes", "month")):
            return now - dt.timedelta(days=num * 30), False

    if len(s) > 45:
        m_iso = EXPLICIT_ISO_DATE_RE.search(s)
        if m_iso:
            try:
                return _clamp_date(dt.datetime.fromisoformat(m_iso.group(1)).replace(tzinfo=dt.timezone.utc), now)
            except ValueError:
                pass
        m_dmy = EXPLICIT_DMY_DATE_RE.search(s)
        if m_dmy:
            try:
                return _clamp_date(
                    dt.datetime(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)), tzinfo=dt.timezone.utc),
                    now,
                )
            except ValueError:
                pass
        return now, True

    try:
        parsed = dateutil_parser.parse(s, fuzzy=False)
        d = parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
        return _clamp_date(d, now)
    except Exception:
        return now, True


def parse_any_date(val: Any) -> dt.datetime:
    """Atajo que devuelve solo el datetime UTC."""
    d, _ = parse_any_date_with_flag(val)
    return d


def detect_modalities(title: str, job_type_raw: str, description: str) -> list[str]:
    mods, _, _, _ = _classify_modalities_v2(
        title=title,
        job_type_raw=job_type_raw,
        description=description,
    )
    return mods


def detect_work_mode(title: str, location: str, description: str, source_id: str) -> str:
    """Detecta Remoto, Híbrido o En sitio revisando contexto, negaciones y metadatos."""
    wm, _, _, _, _ = _classify_work_mode_v2(
        title=title,
        location=location,
        description=description,
        source_id=source_id,
    )
    return wm


def detect_language(title: str, description: str, source_id: str) -> str:
    blob = f"{title} {description[:1200]}"
    if BILINGUAL_RE.search(blob):
        return "Bilingüe"
    es_hits = len(SPANISH_HINTS_RE.findall(blob))
    en_hits = len(ENGLISH_HINTS_RE.findall(blob))
    has_es_chars = bool(re.search(r"[áéíóúñ¿¡]", title))

    if source_id in {"computrabajo", "chiletrabajos", "adzuna_es", "jobsora_es", "infoempleo"}:
        if en_hits >= 3 and es_hits >= 1:
            return "Bilingüe"
        return "ES"
    if has_es_chars or es_hits >= 2:
        if en_hits >= 3:
            return "Bilingüe"
        return "ES"
    if es_hits == 1 and en_hits == 0:
        return "ES"
    return "EN"


def detect_region_and_country(location: str, description: str, source_id: str) -> tuple[str, str]:
    loc_text = f"{location or ''}"
    combined = f"{loc_text} {description[:350]}"

    if re.search(r"\b(worldwide|anywhere|global|everywhere|all\s+countries)\b", loc_text, re.I):
        return ("Worldwide", "Global")

    for country, region, rx in COUNTRY_RULES:
        if rx.search(loc_text):
            return (region, country)

    for region, rx in REGION_ONLY_RULES:
        if rx.search(loc_text):
            return (region, "Global" if region == "Worldwide" else region)

    if source_id in {"adzuna_es", "jobsora_es", "infoempleo"}:
        return ("Europa", "España")
    if source_id == "chiletrabajos":
        return ("LATAM", "Chile")
    if source_id in {"getonboard", "computrabajo"}:
        return ("LATAM", "LATAM")
    if source_id == "arbeitnow":
        return ("Europa", "Alemania")

    for country, region, rx in COUNTRY_RULES:
        if rx.search(combined):
            return (region, country)
    for region, rx in REGION_ONLY_RULES:
        if rx.search(combined):
            return (region, "Global" if region == "Worldwide" else region)

    return ("Worldwide", "Global")


def enrich_job(raw: JobIn, company_prior: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Normaliza una vacante cruda, detecta modalidad/horario/tecnologías y precalcula su índice de texto."""
    raw_title = CDATA_RE.sub(r"\1", raw.title or "")
    clean_title = WS_RE.sub(" ", html.unescape(raw_title)).strip()
    clean_company = WS_RE.sub(" ", html.unescape(raw.company or "Confidencial")).strip() or "Confidencial"
    clean_loc = WS_RE.sub(" ", html.unescape(raw.location or "Worldwide")).strip() or "Worldwide"
    clean_desc = clean_html(raw.description, max_len=2400)
    clean_salary = (raw.salary or "").strip()[:80]
    posted_dt, date_estimated = parse_any_date_with_flag(raw.posted_at)
    # Si posted_at no trajo fecha, intento rescatarla de la descripción (ej. fechas en español)
    if date_estimated and clean_desc:
        alt_dt, alt_est = parse_any_date_with_flag(clean_desc)
        if not alt_est:
            posted_dt, date_estimated = alt_dt, False

    cls = classify_job(
        title=clean_title,
        location=clean_loc,
        description=clean_desc,
        source_id=raw.source_id,
        job_type_raw=raw.job_type_raw,
        salary=clean_salary,
        raw_is_remote=raw.raw_is_remote,
        jsonld_meta=raw.jsonld_meta,
        company_prior=company_prior,
    )
    language = detect_language(clean_title, clean_desc, raw.source_id)
    region, country = detect_region_and_country(clean_loc, clean_desc, raw.source_id)
    job_id = compute_job_id(raw.url, clean_title, clean_company)
    content_hash = compute_content_hash(clean_company, clean_title)
    now_iso = to_utc_iso(dt.datetime.now(dt.timezone.utc))
    tags_final = extract_auto_tags(clean_title, clean_desc, raw.tags or [])

    return {
        "id": job_id,
        "title": clean_title,
        "company": clean_company,
        "location": clean_loc,
        "region": region,
        "country": country,
        "language": language,
        "modalities": cls.modalities,
        "work_mode": cls.work_mode,
        "work_mode_confidence": cls.work_mode_confidence,
        "modality_confidence": cls.modality_confidence,
        "classification_meta": cls.to_meta(),
        "content_hash": content_hash,
        "source_id": raw.source_id,
        "source_name": raw.source_name,
        "url": raw.url.strip(),
        "salary": clean_salary,
        "posted_at": to_utc_iso(posted_dt),
        "date_estimated": date_estimated,
        "description": clean_desc,
        "tags": tags_final,
        "search_blob": build_search_blob(clean_title, clean_company, clean_loc, clean_desc, tags_final),
        "first_seen_at": now_iso,
        "updated_at": now_iso,
    }


@dataclass(frozen=True)
class _CompiledTerm:
    needle: str
    alias_needles: tuple[str, ...]
    exact_regexes: tuple[re.Pattern[str], ...]
    part_regexes: tuple[re.Pattern[str], ...]


def _word_rx(word: str) -> re.Pattern[str]:
    """Límites inteligentes para lenguajes y símbolos técnicos (separa C, C++, C#, .NET, Java vs JS)."""
    left = r"(?<![a-z0-9.#])" if word[0].isalnum() else r"(?<![a-z0-9])"
    if word[-1].isalpha():
        right = r"(?![a-z+#])"
    elif word[-1].isdigit():
        right = r"(?![a-z0-9+#])"
    else:
        # Símbolos como + o # al final (ej. c++, c#): no deben seguir letras ni el mismo símbolo
        right = r"(?![a-z0-9+#])"
    return re.compile(f"{left}{re.escape(word)}{right}")


def _compile_term(term: str) -> Optional[_CompiledTerm]:
    needle = strip_accents(term).strip()
    if not needle:
        return None
    aliases = TECH_ALIASES.get(needle, (needle,))
    exact_regexes = tuple(_word_rx(a) for a in aliases)
    parts = [p for p in needle.split() if len(p) >= 2]
    part_regexes = tuple(_word_rx(p) for p in parts) if (len(parts) >= 2 and needle not in TECH_ALIASES) else ()
    return _CompiledTerm(
        needle=needle,
        alias_needles=aliases,
        exact_regexes=exact_regexes,
        part_regexes=part_regexes,
    )


def _compiled_matches(ct: _CompiledTerm, haystack_norm: str) -> bool:
    if any(rx.search(haystack_norm) for rx in ct.exact_regexes):
        return True
    if ct.part_regexes and all(rx.search(haystack_norm) for rx in ct.part_regexes):
        return True
    return False


def matches_us_subregions(location: str, description: str, us_subregions: list[str]) -> bool:
    """Evalúa si una vacante de Estados Unidos pertenece a alguna de las regiones/estados elegidos."""
    if not us_subregions:
        return True
    loc_text = f"{location or ''}"
    combined = f"{loc_text} {description[:500]}"
    for sub in us_subregions:
        rx = US_SUBREGION_PATTERNS.get(sub)
        if rx and (rx.search(loc_text) or rx.search(combined)):
            return True
    return False


class CompiledFilter:
    """Precompila términos técnicos, aliases, ubicación US y puntuador de relevancia."""

    def __init__(self, flt: FilterRequest, now_utc: Optional[dt.datetime] = None) -> None:
        now = now_utc or dt.datetime.now(dt.timezone.utc)
        hours = WINDOW_HOURS.get(flt.time_window)
        self.cutoff_iso: Optional[str] = to_utc_iso(now - dt.timedelta(hours=hours)) if hours is not None else None
        self.sources = set(flt.sources) if flt.sources else None
        self.statuses = set(flt.statuses) if flt.statuses else None
        self.language = flt.language
        self.modalities = set(flt.modalities) if flt.modalities else None
        self.work_modes = set(flt.work_modes) if flt.work_modes else None
        self.regions = set(flt.regions) if flt.regions else None
        self.countries = set(flt.countries) if flt.countries else None
        self.countries_norm = tuple(strip_accents(c) for c in flt.countries) if flt.countries else ()
        self.us_subregions = list(flt.us_subregions or [])
        self.query_term = _compile_term(flt.query_text) if flt.query_text else None
        self.include_terms = tuple(c for c in (_compile_term(t) for t in (flt.include_tags or [])) if c is not None)
        self.exclusive_tags = flt.exclusive_tags
        self.exclude_terms = tuple(c for c in (_compile_term(t) for t in (flt.exclude_tags or [])) if c is not None)
        self.hide_low_confidence = bool(flt.hide_low_confidence)
        self.min_confidence = float(flt.min_confidence or 0.65)

    def matches_text_only(self, haystack: str) -> bool:
        if self.query_term and not _compiled_matches(self.query_term, haystack):
            return False
        if self.include_terms:
            if self.exclusive_tags:
                if not all(_compiled_matches(ct, haystack) for ct in self.include_terms):
                    return False
            else:
                if not any(_compiled_matches(ct, haystack) for ct in self.include_terms):
                    return False
        if self.exclude_terms:
            if any(_compiled_matches(ct, haystack) for ct in self.exclude_terms):
                return False
        return True

    def score_relevance(self, job: dict[str, Any]) -> int:
        """Prioriza vacantes donde las palabras clave aparecen en el título o etiquetas y premia más coincidencias."""
        if not self.include_terms and not self.query_term:
            return 0
        title_norm = strip_accents(job.get("title", ""))
        tags_norm = strip_accents(" ".join(job.get("tags") or []))
        desc_norm = strip_accents(job.get("description", ""))
        score = 0
        for ct in self.include_terms:
            if _compiled_matches(ct, title_norm):
                score += 12
            elif _compiled_matches(ct, tags_norm):
                score += 5
            elif _compiled_matches(ct, desc_norm):
                score += 1
        if self.query_term and _compiled_matches(self.query_term, title_norm):
            score += 8
        return score

    def matches(self, job: dict[str, Any]) -> bool:
        if self.cutoff_iso is not None:
            posted_s = job.get("posted_at") or ""
            if posted_s < self.cutoff_iso:
                return False

        if self.sources is not None and job.get("source_id") not in self.sources:
            return False

        if self.statuses is not None and job.get("status", "Nueva") not in self.statuses:
            return False

        if self.language and self.language != "Ambos":
            job_lang = job.get("language", "EN")
            if self.language == "ES" and job_lang not in ("ES", "Bilingüe"):
                return False
            if self.language == "EN" and job_lang not in ("EN", "Bilingüe"):
                return False

        if self.modalities is not None:
            if not self.modalities.intersection(job.get("modalities") or ()):
                return False

        if self.work_modes is not None:
            if job.get("work_mode", "Remoto") not in self.work_modes:
                return False

        if self.hide_low_confidence:
            meta = job.get("classification_meta") or {}
            is_manual_or_verified = bool(meta.get("verified") or meta.get("layer") == "user_feedback")
            if not is_manual_or_verified:
                wm_conf = float(job.get("work_mode_confidence", 0.5))
                mod_conf = float(job.get("modality_confidence", 0.5))
                if meta.get("contradictions"):
                    return False
                if self.work_modes and wm_conf < self.min_confidence:
                    return False
                if self.modalities and mod_conf < self.min_confidence:
                    return False
                if not self.work_modes and not self.modalities and min(wm_conf, mod_conf) < self.min_confidence:
                    return False

        if self.regions or self.countries:
            job_country = job.get("country", "Global")
            region_ok = bool(self.regions) and (job.get("region", "Worldwide") in self.regions)
            country_ok = False
            if self.countries:
                if job_country in self.countries:
                    country_ok = True
                else:
                    loc_norm = strip_accents(job.get("location", ""))
                    country_ok = any(cn in loc_norm for cn in self.countries_norm)
            if not (region_ok or country_ok):
                return False

            # Si el usuario eligió Estados Unidos y además marcó sub-regiones/estados de EE. UU.
            if (
                self.us_subregions
                and self.countries
                and "Estados Unidos" in self.countries
                and job_country == "Estados Unidos"
            ):
                if not matches_us_subregions(job.get("location", ""), job.get("description", ""), self.us_subregions):
                    return False

        if self.query_term or self.include_terms or self.exclude_terms:
            haystack = job.get("search_blob")
            if not haystack:
                haystack = build_search_blob(
                    job.get("title", ""),
                    job.get("company", ""),
                    job.get("location", ""),
                    job.get("description", ""),
                    job.get("tags") or [],
                )
            if not self.matches_text_only(haystack):
                return False

        return True


def matches_filter(job: dict[str, Any], flt: FilterRequest, now_utc: Optional[dt.datetime] = None) -> bool:
    """Atajo conveniente para evaluar un filtro sobre una vacante individual."""
    return CompiledFilter(flt, now_utc=now_utc).matches(job)


def filter_jobs_batch(jobs: list[dict[str, Any]], flt: FilterRequest, now_utc: Optional[dt.datetime] = None) -> list[dict[str, Any]]:
    """Filtra y ordena por relevancia (título primero) cuando hay palabras clave activas."""
    cf = CompiledFilter(flt, now_utc=now_utc)
    matched = [j for j in jobs if cf.matches(j)]
    if cf.include_terms or cf.query_term:
        matched.sort(key=lambda j: (cf.score_relevance(j), j.get("posted_at", "")), reverse=True)
    return matched
