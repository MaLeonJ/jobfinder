"""Clase base, sesión HTTP con pool de conexiones y contexto compartido de los scrapers."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.models import JobIn

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
}


def _build_session() -> requests.Session:
    """Sesión compartida con keep-alive y reintento suave solo en fallos temporales."""
    sess = requests.Session()
    retry = Retry(
        total=1,
        backoff_factor=0.3,
        status_forcelist=(502, 503, 504),
        allowed_methods=("GET", "HEAD"),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32, max_retries=retry)
    sess.mount("https://", adapter)
    sess.mount("http://", adapter)
    sess.headers.update(DEFAULT_HEADERS)
    return sess


HTTP_SESSION = _build_session()


def http_get(url: str, *, params: Optional[dict[str, Any]] = None, timeout: float = 12.0, stream: bool = False) -> requests.Response:
    """Atajo con pool de conexiones reutilizable para evitar handshakes TLS repetidos."""
    return HTTP_SESSION.get(url, params=params, timeout=timeout, allow_redirects=True, stream=stream)


@dataclass
class SourceContext:
    """Parámetros elegidos por el usuario que reciben los scrapers con búsqueda."""

    hours_old: Optional[int] = 48
    keywords: list[str] = field(default_factory=list)
    modalities: list[str] = field(default_factory=list)
    work_modes: list[str] = field(default_factory=list)
    language: str = "Ambos"
    regions: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    us_subregions: list[str] = field(default_factory=list)
    max_per_source: int = 80

    def search_queries(self, default_en: list[str], default_es: list[str]) -> list[str]:
        """Si hay etiquetas activas las usa como búsqueda; si no, usa términos base por idioma."""
        clean_kw = [k.strip() for k in self.keywords if k and k.strip()]
        if clean_kw:
            return clean_kw[:4]
        if self.language == "ES":
            return default_es[:3]
        if self.language == "EN":
            return default_en[:3]
        return (default_en[:2] + default_es[:2])[:4]


@dataclass
class HealthResult:
    """Resultado de probar si una página responde."""

    source_id: str
    healthy: bool
    status_code: Optional[int] = None
    latency_ms: Optional[int] = None
    error: str = ""


class BaseScraper(ABC):
    """Interfaz común que implementa cada fuente encapsulada."""

    id: str = ""
    name: str = ""
    category: str = ""
    description: str = ""
    health_url: str = ""
    supports_query: bool = True
    regions: list[str] = ["Worldwide"]

    def health_check(self, timeout: float = 6.0) -> HealthResult:
        """Prueba rápida de conexión. Si hay error o bloqueo (403/429/5xx), marca la fuente como no disponible."""
        if not self.health_url:
            return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=0)
        t0 = time.perf_counter()
        try:
            r = http_get(self.health_url, timeout=timeout, stream=True)
            ms = int((time.perf_counter() - t0) * 1000)
            code = r.status_code
            r.close()
            if 200 <= code < 400:
                return HealthResult(source_id=self.id, healthy=True, status_code=code, latency_ms=ms)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                status_code=code,
                latency_ms=ms,
                error=f"HTTP {code}",
            )
        except requests.Timeout:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                latency_ms=ms,
                error="Timeout (sin respuesta)",
            )
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                latency_ms=ms,
                error=str(e)[:120],
            )

    @abstractmethod
    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        """Trae vacantes de la fuente; si falla por completo debe lanzar excepción para deshabilitarla."""
        raise NotImplementedError
