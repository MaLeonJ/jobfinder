"""Modelos Pydantic y catálogos usados en la API y los filtros."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

VALID_STATUSES = ("Nueva", "Guardada", "Postulada", "Seguimiento", "Descartada")
VALID_MODALITIES = ("Part-Time", "Flexible", "Full-Time", "Contrato", "Fin de semana")
VALID_WORK_MODES = ("Remoto", "Híbrido", "En sitio")
VALID_REGIONS = ("Worldwide", "LATAM", "Norteamérica", "Europa")
VALID_TIME_WINDOWS = ("24h", "48h", "72h", "7d", "all")
VALID_LANGUAGES = ("Ambos", "ES", "EN")

VALID_COUNTRIES = (
    "Global",
    "Venezuela",
    "España",
    "Chile",
    "México",
    "Colombia",
    "Argentina",
    "Perú",
    "Estados Unidos",
    "Canadá",
    "Reino Unido",
    "Alemania",
)

VALID_US_SUBREGIONS = (
    "Este (East Coast)",
    "Oeste (West Coast)",
    "Centro (Midwest)",
    "Sur (South)",
    "California",
    "Nueva York",
    "Texas",
    "Florida",
    "Washington",
    "Illinois",
    "Massachusetts",
    "Georgia",
    "Colorado",
    "Virginia",
    "North Carolina",
)


class JobIn(BaseModel):
    """Formato común que devuelve cualquier scraper antes de guardarse."""

    title: str
    company: str = "Confidencial"
    location: str = "Worldwide"
    source_id: str
    source_name: str
    url: str
    posted_at: Optional[str] = None
    salary: str = ""
    job_type_raw: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    raw_is_remote: Optional[bool] = None
    jsonld_meta: Optional[dict] = None


class JobOut(BaseModel):
    """Vacante ya clasificada y con los campos del tracker."""

    id: str
    title: str
    company: str
    location: str
    region: str
    country: str
    language: str
    modalities: list[str]
    work_mode: str = "Remoto"
    work_mode_confidence: float = 0.5
    modality_confidence: float = 0.5
    classification_meta: dict = Field(default_factory=dict)
    content_hash: str = ""
    geo_spam_count: int = 1
    source_id: str
    source_name: str
    url: str
    salary: str
    posted_at: str
    date_estimated: bool = False
    description: str
    tags: list[str]
    status: str
    cv_used: str
    notes: str
    followup_date: str
    first_seen_at: str
    updated_at: str


class FilterRequest(BaseModel):
    """Filtros que manda la interfaz para consultar o exportar vacantes."""

    time_window: Literal["24h", "48h", "72h", "7d", "all"] = "7d"
    modalities: list[str] = Field(default_factory=list)
    work_modes: list[str] = Field(default_factory=list)
    language: Literal["Ambos", "ES", "EN"] = "Ambos"
    regions: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    us_subregions: list[str] = Field(default_factory=list)
    include_tags: list[str] = Field(default_factory=list)
    exclusive_tags: bool = False  # True = exige todas las etiquetas (AND); False = basta con una (OR)
    exclude_tags: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)
    query_text: str = ""
    hide_low_confidence: bool = False
    min_confidence: float = 0.65
    limit: int = 500


class SearchRunRequest(BaseModel):
    """Datos necesarios para lanzar una búsqueda en vivo sobre las páginas elegidas."""

    sources: list[str] = Field(default_factory=list)
    time_window: Literal["24h", "48h", "72h", "7d", "all"] = "48h"
    modalities: list[str] = Field(default_factory=list)
    work_modes: list[str] = Field(default_factory=list)
    language: Literal["Ambos", "ES", "EN"] = "Ambos"
    regions: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    us_subregions: list[str] = Field(default_factory=list)
    include_tags: list[str] = Field(default_factory=list)
    exclusive_tags: bool = False
    exclude_tags: list[str] = Field(default_factory=list)


class TrackerUpdateRequest(BaseModel):
    """Campos editables del tracker de una vacante."""

    status: Optional[str] = None
    cv_used: Optional[str] = None
    notes: Optional[str] = None
    followup_date: Optional[str] = None


class FeedbackRequest(BaseModel):
    """Corrección rápida desde la interfaz cuando una oferta viene mal etiquetada."""

    field: Literal["work_mode", "modality", "spam"]
    correct_value: str
    reason: str = ""


class PresetCreateRequest(BaseModel):
    """Configuración de búsqueda guardada con un nombre."""

    name: str = Field(..., min_length=1, max_length=80)
    config: dict


class SourceInfo(BaseModel):
    """Información de una fuente más su último estado de conexión."""

    id: str
    name: str
    category: str
    description: str
    supports_query: bool = True
    regions: list[str] = Field(default_factory=list)
    healthy: bool = True
    checked: bool = False
    status_code: Optional[int] = None
    latency_ms: Optional[int] = None
    error: str = ""
    checked_at: str = ""
