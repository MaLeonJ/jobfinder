"""Bolsas globales consultadas mediante python-jobspy (LinkedIn, Indeed, Google, Glassdoor, ZipRecruiter)."""

from __future__ import annotations

import logging
import time
from typing import Optional

from app.models import JobIn
from app.scrapers.base import BaseScraper, HealthResult, SourceContext


class _JobSpyLogCapture(logging.Handler):
    """Captura errores internos que python-jobspy imprime pero no lanza como excepción (429/403/307)."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _map_locations(ctx: SourceContext) -> list[tuple[str, str]]:
    """Traduce los países/regiones seleccionados al formato que pide JobSpy."""
    pairs: list[tuple[str, str]] = []
    country_map = {
        "Estados Unidos": ("United States", "USA"),
        "Canadá": ("Canada", "Canada"),
        "España": ("Spain", "Spain"),
        "México": ("Mexico", "Mexico"),
        "Colombia": ("Colombia", "Colombia"),
        "Chile": ("Chile", "Chile"),
        "Argentina": ("Argentina", "Argentina"),
        "Perú": ("Peru", "Peru"),
        "Venezuela": ("Venezuela", "Venezuela"),
        "Reino Unido": ("United Kingdom", "UK"),
        "Alemania": ("Germany", "Germany"),
    }
    us_sub_map = {
        "Este (East Coast)": "New York, USA",
        "Oeste (West Coast)": "California, USA",
        "Centro (Midwest)": "Chicago, IL",
        "Sur (South)": "Texas, USA",
        "California": "California, USA",
        "Nueva York": "New York, USA",
        "Texas": "Texas, USA",
        "Florida": "Florida, USA",
        "Washington": "Seattle, WA",
        "Illinois": "Illinois, USA",
        "Massachusetts": "Boston, MA",
        "Georgia": "Atlanta, GA",
        "Colorado": "Denver, CO",
        "Virginia": "Virginia, USA",
        "North Carolina": "North Carolina, USA",
    }
    for c in ctx.countries:
        if c == "Estados Unidos" and ctx.us_subregions:
            for sub in ctx.us_subregions[:2]:
                pairs.append((us_sub_map.get(sub, "United States"), "USA"))
        elif c in country_map:
            pairs.append(country_map[c])
    if not pairs:
        if "Europa" in ctx.regions:
            pairs.append(("Spain", "Spain"))
        if "LATAM" in ctx.regions:
            pairs.extend([("Mexico", "Mexico"), ("Colombia", "Colombia"), ("Chile", "Chile")])
        if "Norteamérica" in ctx.regions or "Worldwide" in ctx.regions:
            pairs.append(("United States", "USA"))

    # Si no marcó país ni región, elijo destinos según el idioma o las palabras clave
    if not pairs:
        kw_blob = " ".join(ctx.keywords).lower()
        looks_spanish = ctx.language == "ES" or any(
            w in kw_blob
            for w in (
                " de ", "analista", "tecnico", "técnico", "calidad", "soporte", "ventas",
                "asistente", "programador", "desarrollador", "ingeniero", "teleoperador",
                "remoto", "atencion", "atención", "administrativo", "auxiliar",
            )
        )
        if looks_spanish:
            pairs = [("Mexico", "Mexico"), ("Colombia", "Colombia"), ("Spain", "Spain"), ("Chile", "Chile")]
        elif ctx.language == "EN":
            pairs = [("United States", "USA")]
        else:
            pairs = [("United States", "USA"), ("Mexico", "Mexico"), ("Spain", "Spain")]
    return pairs[:4]


def _map_job_type(ctx: SourceContext) -> Optional[str]:
    if len(ctx.modalities) == 1:
        m = ctx.modalities[0]
        if m in ("Part-Time", "Fin de semana"):
            return "parttime"
        if m == "Full-Time":
            return "fulltime"
        if m == "Contrato":
            return "contract"
    return None


class _JobSpyBase(BaseScraper):
    category = "Bolsas Globales (JobSpy)"
    site_key: str = ""
    regions = ["Worldwide", "Norteamérica", "LATAM", "Europa"]

    def health_check(self, timeout: float = 7.0) -> HealthResult:
        # Uso curl_cffi con huella de Chrome para evitar falsos 403 en portales con Cloudflare
        try:
            import jobspy  # noqa: F401
        except ImportError:
            return HealthResult(source_id=self.id, healthy=False, error="python-jobspy no instalado")
        if not self.health_url:
            return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=0)
        from curl_cffi import requests as c_requests

        t0 = time.perf_counter()
        try:
            r = c_requests.get(self.health_url, impersonate="chrome", timeout=timeout)
            ms = int((time.perf_counter() - t0) * 1000)
            if 200 <= r.status_code < 400:
                return HealthResult(source_id=self.id, healthy=True, status_code=r.status_code, latency_ms=ms)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                status_code=r.status_code,
                latency_ms=ms,
                error=f"HTTP {r.status_code}",
            )
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(source_id=self.id, healthy=False, latency_ms=ms, error=str(e)[:120])

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        from jobspy import scrape_jobs  # type: ignore

        queries_en = ctx.keywords[:2] if ctx.keywords else ["remote support OR developer", "part time remote"]
        queries_es = ctx.keywords[:2] if ctx.keywords else ["remoto soporte OR desarrollador", "media jornada teletrabajo"]
        locations = _map_locations(ctx)
        jtype = _map_job_type(ctx)
        hours = ctx.hours_old or 168
        es_countries = {"Spain", "Mexico", "Colombia", "Chile", "Argentina", "Peru", "Venezuela"}

        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        captured_errors: list[str] = []

        # Intercepto los errores que jobspy silencia internamente (ej. 429 en LinkedIn o 403/307 en ZipRecruiter)
        js_logger = logging.getLogger("jobspy")
        handler = _JobSpyLogCapture()
        js_logger.addHandler(handler)
        try:
            for loc, country_indeed in locations:
                # Uso términos acordes al idioma del país cuando el usuario no filtró un único idioma
                if ctx.language == "ES":
                    loc_queries = queries_es
                elif ctx.language == "EN":
                    loc_queries = queries_en
                else:
                    loc_queries = queries_es if country_indeed in es_countries else queries_en
                for term in loc_queries[:2]:
                    try:
                        # Solo fuerzo is_remote=True cuando el usuario marcó exclusivamente Remoto
                        remote_only = ctx.work_modes == ["Remoto"]
                        effective_term = term
                        # LinkedIn en python-jobspy ignora is_remote y job_type; los incorporo en search_term si aplica
                        if self.site_key == "linkedin":
                            if remote_only and "remot" not in effective_term.lower():
                                effective_term = f"{effective_term} remote"
                            if jtype == "parttime" and "part" not in effective_term.lower() and "media" not in effective_term.lower():
                                effective_term = f"{effective_term} part time"

                        kwargs: dict = dict(
                            site_name=[self.site_key],
                            search_term=effective_term,
                            location=loc,
                            results_wanted=25,
                            hours_old=hours,
                            verbose=0,
                        )
                        if self.site_key != "linkedin":
                            kwargs["is_remote"] = remote_only
                        if self.site_key in ("indeed", "glassdoor"):
                            kwargs["country_indeed"] = country_indeed
                        if self.site_key == "google":
                            rem_word = " remote" if remote_only else ""
                            kwargs["google_search_term"] = f"{term}{rem_word} {loc}"
                        if jtype and self.site_key not in ("google", "linkedin"):
                            kwargs["job_type"] = jtype

                        df = scrape_jobs(**kwargs)
                        if df is not None and not df.empty:
                            any_ok = True
                            for _, row in df.iterrows():
                                url = str(row.get("job_url") or "")
                                title = str(row.get("title") or "")
                                if not url or not title or title == "nan":
                                    continue
                                sal = ""
                                min_a = row.get("min_amount")
                                max_a = row.get("max_amount")
                                if min_a and str(min_a) != "nan":
                                    sal = f"{min_a}-{max_a} {row.get('currency') or ''}/{row.get('interval') or ''}".strip()
                                comp = str(row.get("company") or self.name)
                                if comp == "nan":
                                    comp = self.name
                                loc_val = str(row.get("location") or loc)
                                if loc_val == "nan":
                                    loc_val = loc
                                desc_val = str(row.get("description") or "")
                                if desc_val == "nan":
                                    desc_val = ""
                                # Nunca inventar job_type desde el filtro de búsqueda: solo usar el real devuelto por el portal
                                raw_jt = row.get("job_type")
                                jtype_val = "" if raw_jt is None or str(raw_jt).lower() in ("nan", "none") else str(raw_jt).strip()

                                # Leer flag estructurado is_remote devuelto por JobSpy sin perder True/False
                                raw_rem_val = row.get("is_remote")
                                raw_is_remote: Optional[bool] = None
                                if isinstance(raw_rem_val, bool):
                                    raw_is_remote = raw_rem_val
                                elif raw_rem_val is not None and str(raw_rem_val).lower() in ("true", "false"):
                                    raw_is_remote = str(raw_rem_val).lower() == "true"

                                out.append(
                                    JobIn(
                                        title=title,
                                        company=comp,
                                        location=loc_val,
                                        source_id=self.id,
                                        source_name=self.name,
                                        url=url,
                                        posted_at=str(row.get("date_posted") or ""),
                                        salary=sal,
                                        job_type_raw=jtype_val,
                                        description=desc_val,
                                        tags=[self.name, loc],
                                        raw_is_remote=raw_is_remote,
                                    )
                                )
                    except Exception as e:
                        last_err = e
                    time.sleep(0.4)
            captured_errors = list(handler.messages)
        finally:
            js_logger.removeHandler(handler)

        if not out:
            if last_err:
                raise last_err
            # Si JobSpy registró un bloqueo real (429/403/307) y devolvió 0 resultados, lo reporto como error
            for msg in captured_errors:
                low = msg.lower()
                if "429" in low:
                    raise RuntimeError("Rate limit HTTP 429 (espera unos minutos)")
                if "403" in low or "307" in low or "blocked" in low:
                    raise RuntimeError(f"Bloqueado por el portal ({msg[:60]})")
            if captured_errors and not any_ok:
                raise RuntimeError(captured_errors[0][:90])
        return out


class LinkedInJobSpyScraper(_JobSpyBase):
    id = "linkedin"
    name = "LinkedIn"
    site_key = "linkedin"
    description = "Búsqueda multi-país en LinkedIn Jobs (vía JobSpy)."
    health_url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=remote&start=0"


class IndeedJobSpyScraper(_JobSpyBase):
    id = "indeed"
    name = "Indeed"
    site_key = "indeed"
    description = "Búsqueda multi-país en Indeed (USA, LATAM, España, Europa vía JobSpy)."
    health_url = "https://apis.indeed.com/graphql"

    def health_check(self, timeout: float = 7.0) -> HealthResult:
        # Indeed exige los headers de su app móvil (indeed-app-info, indeed-co, user-agent iOS);
        # uso exactamente los mismos que utiliza python-jobspy para que la prueba sea real.
        try:
            from jobspy.indeed.constant import headers as indeed_headers  # type: ignore
        except ImportError:
            return HealthResult(source_id=self.id, healthy=False, error="python-jobspy no instalado")
        from curl_cffi import requests as c_requests

        probe_headers = {
            **indeed_headers,
            "indeed-co": "US",
            "indeed-locale": "en-US",
        }
        probe_query = 'query { jobSearch(what: "remote", limit: 1) { results { job { key } } } }'
        t0 = time.perf_counter()
        try:
            r = c_requests.post(
                self.health_url,
                headers=probe_headers,
                json={"query": probe_query},
                timeout=timeout,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            if 200 <= r.status_code < 400:
                return HealthResult(source_id=self.id, healthy=True, status_code=r.status_code, latency_ms=ms)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                status_code=r.status_code,
                latency_ms=ms,
                error=f"HTTP {r.status_code}",
            )
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(source_id=self.id, healthy=False, latency_ms=ms, error=str(e)[:120])


class GoogleJobsScraper(_JobSpyBase):
    id = "google_jobs"
    name = "Google Jobs"
    site_key = "google"
    description = "Meta-agregador de Google Jobs (vía JobSpy; sujeto a bloqueos JS/anti-bot de Google)."
    health_url = "https://www.google.com/search?q=remote+jobs"

    def health_check(self, timeout: float = 7.0) -> HealthResult:
        # Pruebo una consulta real mínima en JobSpy para evitar falsos positivos (google.com siempre da 200 HTML)
        t0 = time.perf_counter()
        try:
            from jobspy import scrape_jobs  # type: ignore

            df = scrape_jobs(
                site_name=["google"],
                google_search_term="remote developer jobs United States",
                results_wanted=1,
                verbose=0,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            if df is not None and not df.empty:
                return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=ms)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                status_code=204,
                latency_ms=ms,
                error="Google Jobs no devolvió resultados (cambio/bloqueo anti-bot)",
            )
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(source_id=self.id, healthy=False, latency_ms=ms, error=str(e)[:120])


class GlassdoorJobSpyScraper(_JobSpyBase):
    id = "glassdoor"
    name = "Glassdoor"
    site_key = "glassdoor"
    description = "Vacantes en Glassdoor con datos salariales cuando están disponibles."
    health_url = "https://www.glassdoor.com/Job/index.htm"


class ZipRecruiterJobSpyScraper(_JobSpyBase):
    id = "zip_recruiter"
    name = "ZipRecruiter"
    site_key = "zip_recruiter"
    description = "Ofertas remotas de Norteamérica en ZipRecruiter (vía JobSpy; requiere IP US/CA)."
    health_url = "https://api.ziprecruiter.com/jobs-app/jobs"
    regions = ["Norteamérica", "Worldwide"]

    def health_check(self, timeout: float = 7.0) -> HealthResult:
        # Verifico el endpoint API real que usa JobSpy (la portada da 200 aunque la API bloquee con 307/403)
        from curl_cffi import requests as c_requests

        t0 = time.perf_counter()
        try:
            r = c_requests.get(
                self.health_url,
                params={"search": "remote", "location": "United States", "days": 7},
                impersonate="chrome",
                allow_redirects=False,
                timeout=timeout,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            if r.status_code == 200:
                return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=ms)
            return HealthResult(
                source_id=self.id,
                healthy=False,
                status_code=r.status_code,
                latency_ms=ms,
                error=f"Bloqueado/Geo-restringido (HTTP {r.status_code})",
            )
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(source_id=self.id, healthy=False, latency_ms=ms, error=str(e)[:120])
