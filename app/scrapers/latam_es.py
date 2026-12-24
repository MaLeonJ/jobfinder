"""Portales de LATAM y España con pool HTTP y consultas paralelas."""

from __future__ import annotations

import concurrent.futures
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from app.models import JobIn
from app.scrapers.base import BaseScraper, SourceContext, http_get


class GetOnBoardScraper(BaseScraper):
    id = "getonboard"
    name = "Get on Board"
    category = "LATAM & España"
    description = "API pública de empleo tech y remoto líder en Latinoamérica."
    health_url = "https://www.getonbrd.com/api/v0/search/jobs?query=remote&per_page=1"
    regions = ["LATAM", "Worldwide"]

    def _fetch_query(self, q: str) -> tuple[bool, list[tuple[str, JobIn]]]:
        r = http_get("https://www.getonbrd.com/api/v0/search/jobs", params={"query": q, "per_page": 40}, timeout=12)
        if r.status_code != 200:
            return False, []
        items: list[tuple[str, JobIn]] = []
        for item in r.json().get("data", []):
            jid = str(item.get("id", ""))
            if not jid:
                continue
            attrs = item.get("attributes", {})
            countries = attrs.get("countries") or []
            rm = attrs.get("remote_modality") or ""
            loc = ", ".join(countries) if countries else "LATAM"
            if rm:
                loc = f"{loc} ({rm})"
            min_s, max_s = attrs.get("min_salary"), attrs.get("max_salary")
            sal = f"${min_s}-${max_s} USD" if min_s and max_s else ""
            company = (
                ((attrs.get("company") or {}).get("data") or {})
                .get("attributes", {})
                .get("name")
                or "Get on Board"
            )
            mod = attrs.get("modality")
            mod_str = str(mod.get("data", {}).get("id", "")) if isinstance(mod, dict) else str(mod or "")
            url = (item.get("links") or {}).get("public_url") or f"https://www.getonbrd.com/jobs/{jid}"
            items.append(
                (
                    jid,
                    JobIn(
                        title=str(attrs.get("title") or ""),
                        company=str(company),
                        location=loc,
                        source_id=self.id,
                        source_name=self.name,
                        url=url,
                        posted_at=str(attrs.get("published_at") or ""),
                        salary=sal,
                        job_type_raw=f"{mod_str} {rm}".strip(),
                        description=f"{attrs.get('description', '')} {attrs.get('functions', '')}",
                        tags=["LATAM", "Tech"],
                    ),
                )
            )
        return True, items

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        queries = ctx.search_queries(
            default_en=["remote", "python", "support", "developer"],
            default_es=["remoto", "soporte", "part-time", "desarrollador"],
        )
        seen: set[str] = set()
        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(self._fetch_query, q) for q in queries]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    ok, batch = fut.result()
                    if ok:
                        any_ok = True
                        for jid, job in batch:
                            if jid not in seen:
                                seen.add(jid)
                                out.append(job)
                except Exception as e:
                    last_err = e
        if not any_ok and last_err:
            raise last_err
        return out


class ComputrabajoScraper(BaseScraper):
    id = "computrabajo"
    name = "Computrabajo (LATAM)"
    category = "LATAM & España"
    description = "Portal hispano multi-país en LATAM (VE, CL, CO, MX, AR, PE)."
    health_url = "https://cl.computrabajo.com/trabajo-de-remoto?pubdate=3"
    regions = ["LATAM"]

    COUNTRY_DOMAINS = {
        "Venezuela": "https://ve.computrabajo.com",
        "Chile": "https://cl.computrabajo.com",
        "Colombia": "https://co.computrabajo.com",
        "México": "https://mx.computrabajo.com",
        "Argentina": "https://ar.computrabajo.com",
        "Perú": "https://pe.computrabajo.com",
    }

    def _slugify(self, text: str) -> str:
        from app.filters import strip_accents
        import re
        s = re.sub(r"[^a-z0-9]+", "-", strip_accents(text)).strip("-")
        return s or "remoto"

    def _fetch_one(self, country: str, base: str, pubdate: str, q: str, remote_only: bool) -> tuple[bool, list[JobIn]]:
        slug = self._slugify(q)
        # Uso la ruta real de búsqueda por cargo en Computrabajo (/trabajo-de-<cargo>);
        # si el usuario pidió solo Remoto, combino con filtro de teletrabajo.
        if remote_only and slug != "remoto":
            url = f"{base}/trabajo-de-{slug}?pubdate={pubdate}&q={quote_plus(q + ' remoto')}"
        else:
            url = f"{base}/trabajo-de-{slug}?pubdate={pubdate}"
        r = http_get(url, timeout=10)
        if r.status_code != 200:
            return False, []
        soup = BeautifulSoup(r.text, "html.parser")
        jobs: list[JobIn] = []
        for art in soup.select("article.box_offer")[:25]:
            a = art.select_one("a.js-o-link")
            if not a or not a.has_attr("href"):
                continue
            title = a.get_text(" ", strip=True)
            href = urljoin(base, a["href"].split("#")[0])
            comp_el = art.select_one("a.fc_base.t_ellipsis") or art.select_one("p.fs16.fc_base")
            company = comp_el.get_text(" ", strip=True) if comp_el else f"Computrabajo {country}"
            loc_el = art.select_one("p.fs16.fc_base.mt5 span") or art.select_one("p.fs16.fc_base.mt5")
            loc_raw = loc_el.get_text(" ", strip=True) if loc_el else ""
            loc_str = f"{loc_raw}, {country}" if loc_raw and country.lower() not in loc_raw.lower() else (loc_raw or country)
            date_el = art.select_one("p.fs13.fc_aux")
            date_txt = date_el.get_text(" ", strip=True) if date_el else ""
            card_txt = art.get_text(" ", strip=True)
            jobs.append(
                JobIn(
                    title=title,
                    company=company[:60],
                    location=loc_str[:80],
                    source_id=self.id,
                    source_name=f"Computrabajo ({country})",
                    url=href,
                    posted_at=date_txt,
                    description=card_txt,
                    tags=[country, "Computrabajo"],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        selected = [c for c in ctx.countries if c in self.COUNTRY_DOMAINS]
        if not selected:
            selected = ["Venezuela", "Colombia", "México", "Chile", "Argentina", "Perú"]

        pubdate = "1" if (ctx.hours_old and ctx.hours_old <= 24) else ("3" if (ctx.hours_old and ctx.hours_old <= 72) else "7")
        remote_only = ctx.work_modes == ["Remoto"]
        queries = ctx.keywords[:2] if ctx.keywords else (["remoto", "part time"] if remote_only else ["remoto", "analista"])
        tasks = [(c, self.COUNTRY_DOMAINS[c], pubdate, q, remote_only) for c in selected[:7] for q in queries]

        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=7) as ex:
            futs = [ex.submit(self._fetch_one, *t) for t in tasks]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    ok, batch = fut.result()
                    if ok:
                        any_ok = True
                        out.extend(batch)
                except Exception as e:
                    last_err = e

        if not any_ok and last_err:
            raise last_err
        return out


class ChiletrabajosScraper(BaseScraper):
    id = "chiletrabajos"
    name = "Chiletrabajos"
    category = "LATAM & España"
    description = "Bolsa de empleo chilena con ofertas remotas y media jornada."
    health_url = "https://www.chiletrabajos.cl/encuentra-un-empleo?2=remoto"
    regions = ["LATAM"]

    def _fetch_page(self, q: str, page: int) -> tuple[bool, list[JobIn]]:
        base = "https://www.chiletrabajos.cl/encuentra-un-empleo"
        url = f"{base}?2={quote_plus(q)}" if page == 1 else f"{base}/pagina/{page}?2={quote_plus(q)}"
        r = http_get(url, timeout=10)
        if r.status_code != 200:
            return False, []
        soup = BeautifulSoup(r.text, "html.parser")
        jobs: list[JobIn] = []
        for it in soup.select("div.job-item")[:35]:
            a = it.select_one("h2.title a")
            if not a or not a.has_attr("href"):
                continue
            metas = [m.get_text(" ", strip=True) for m in it.select("h3.meta")]
            dt_txt = metas[1] if len(metas) > 1 else ""
            meta0_parts = [p.strip() for p in (metas[0].split(",") if metas else []) if p.strip()]
            company = meta0_parts[0][:50] if meta0_parts else "Chiletrabajos"
            city = meta0_parts[1][:45] if len(meta0_parts) > 1 else ""
            loc_str = f"{city}, Chile" if city and "chile" not in city.lower() else (city or "Chile")
            jobs.append(
                JobIn(
                    title=a.get_text(" ", strip=True),
                    company=company,
                    location=loc_str,
                    source_id=self.id,
                    source_name=self.name,
                    url=a["href"],
                    posted_at=dt_txt,
                    description=it.get_text(" ", strip=True),
                    tags=["Chile"],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        queries = ctx.keywords[:2] if ctx.keywords else ["remoto", "part time remoto", "teletrabajo"]
        tasks = [(q, p) for q in queries for p in (1, 2)]
        out: list[JobIn] = []
        seen: set[str] = set()
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(self._fetch_page, q, p) for q, p in tasks]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    ok, batch = fut.result()
                    if ok:
                        any_ok = True
                        for j in batch:
                            if j.url not in seen:
                                seen.add(j.url)
                                out.append(j)
                except Exception as e:
                    last_err = e
        if not any_ok and last_err:
            raise last_err
        return out


class AdzunaESScraper(BaseScraper):
    id = "adzuna_es"
    name = "Adzuna España"
    category = "LATAM & España"
    description = "Agregador español (reúne InfoJobs, Adecco, Randstad, InfoEmpleo, etc.)."
    health_url = "https://www.adzuna.es/search?q=teletrabajo"
    regions = ["Europa"]

    def _fetch_query(self, q: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://www.adzuna.es/search?q={quote_plus(q)}&p=1", timeout=12)
        if r.status_code != 200:
            return False, []
        soup = BeautifulSoup(r.text, "html.parser")
        jobs: list[JobIn] = []
        for art in soup.select("article")[:30]:
            h2a = art.select_one("h2 a")
            if not h2a:
                lnks = [
                    a for a in art.select("a[href*='/land/ad/'], a[href*='/details/']")
                    if a.get_text(strip=True) and "detalles" not in a.get_text(strip=True).lower()
                ]
                h2a = lnks[0] if lnks else None
            if not h2a:
                continue
            title = h2a.get_text(" ", strip=True)
            href = urljoin("https://www.adzuna.es", h2a.get("href", ""))
            comp_el = art.select_one(".ui-company, [data-aid='company']")
            loc_el = art.select_one(".ui-location, [data-aid='location']")
            company = comp_el.get_text(" ", strip=True)[:50] if comp_el else "Adzuna España"
            loc = loc_el.get_text(" ", strip=True)[:50] if loc_el else "España"
            desc = art.get_text(" ", strip=True)
            jobs.append(
                JobIn(
                    title=title,
                    company=company or "Adzuna España",
                    location=f"{loc} (España)" if "españa" not in loc.lower() else loc,
                    source_id=self.id,
                    source_name=self.name,
                    url=href,
                    posted_at=desc,
                    description=desc,
                    tags=["España", "Adzuna"],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        pt_suffix = " media jornada" if "Part-Time" in ctx.modalities else ""
        rem_suffix = " teletrabajo" if ctx.work_modes == ["Remoto"] else ""
        queries = (
            [f"{k}{pt_suffix}{rem_suffix}".strip() for k in ctx.keywords[:4]]
            if ctx.keywords
            else [
                "teletrabajo media jornada",
                "teleoperador teletrabajo",
                "remoto soporte",
                "desarrollador teletrabajo",
            ]
        )
        out: list[JobIn] = []
        seen: set[str] = set()
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(self._fetch_query, q) for q in queries]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    ok, batch = fut.result()
                    if ok:
                        any_ok = True
                        for j in batch:
                            if j.url not in seen:
                                seen.add(j.url)
                                out.append(j)
                except Exception as e:
                    last_err = e
        if not any_ok and last_err:
            raise last_err
        return out


class JobsoraESScraper(BaseScraper):
    id = "jobsora_es"
    name = "Jobsora España"
    category = "LATAM & España"
    description = "Agregador de ofertas laborales remotas y parciales en España."
    health_url = "https://es.jobsora.com/empleos-teletrabajo"
    regions = ["Europa"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        pt_slug = "-media-jornada" if "Part-Time" in ctx.modalities else ""
        slugs = (
            [f"empleos-{quote_plus(k.lower().replace(' ', '-'))}{pt_slug}" for k in ctx.keywords[:2]]
            if ctx.keywords
            else ["empleos-teletrabajo-media-jornada", "empleos-teleoperador-teletrabajo", "empleos-soporte-remoto"]
        )
        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        for slug in slugs:
            try:
                r = http_get(f"https://es.jobsora.com/{slug}", timeout=12)
                if r.status_code != 200:
                    continue
                any_ok = True
                soup = BeautifulSoup(r.text, "html.parser")
                for card in soup.select("article")[:25]:
                    a = card.select_one("a[href*='/oferta-'], h2 a, h3 a")
                    if not a:
                        continue
                    title = a.get_text(" ", strip=True)
                    href = urljoin("https://es.jobsora.com", a.get("href", ""))
                    txt = card.get_text(" ", strip=True)
                    comp_el = card.select_one(".c-job-item__info-item, .company")
                    company = comp_el.get_text(" ", strip=True)[:50] if comp_el else "Jobsora España"
                    out.append(
                        JobIn(
                            title=title,
                            company=company,
                            location="España",
                            source_id=self.id,
                            source_name=self.name,
                            url=href,
                            posted_at=txt,
                            description=txt,
                            tags=["España", "Jobsora"],
                        )
                    )
            except Exception as e:
                last_err = e
        if not any_ok and last_err:
            raise last_err
        return out


class InfoEmpleoScraper(BaseScraper):
    id = "infoempleo"
    name = "InfoEmpleo"
    category = "LATAM & España"
    description = "Portal español directo con ofertas de teletrabajo y media jornada."
    health_url = "https://www.infoempleo.com/trabajo/teletrabajo/"
    regions = ["Europa"]

    def _fetch_url(self, url: str) -> tuple[bool, list[JobIn]]:
        import re

        r = http_get(url, timeout=12)
        if r.status_code != 200:
            return False, []
        soup = BeautifulSoup(r.text, "html.parser")
        jobs: list[JobIn] = []
        for card in soup.select("li.offerblock")[:30]:
            a = card.select_one("h2 a, a[href*='/ofertasdetrabajo/']")
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            href = urljoin("https://www.infoempleo.com", a.get("href", ""))
            comp_el = card.select_one("p.block.ellipsis, .company")
            company = comp_el.get_text(" ", strip=True)[:50] if comp_el else "InfoEmpleo"
            raw_txt = card.get_text(" ", strip=True)
            m_next = re.search(
                r"\bHace\s+\d+\s+(?:minutos?|horas?|d[ií]as?|semanas?)(?:\s*\(Actualizada\))?\b",
                raw_txt,
                re.I,
            )
            txt = raw_txt[: m_next.end()].strip() if m_next else raw_txt
            jobs.append(
                JobIn(
                    title=title,
                    company=company,
                    location="España",
                    source_id=self.id,
                    source_name=self.name,
                    url=href,
                    posted_at=txt,
                    description=txt,
                    tags=["España", "InfoEmpleo"],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        urls = [
            "https://www.infoempleo.com/trabajo/teletrabajo/",
            "https://www.infoempleo.com/trabajo/teletrabajo/?pagina=2",
            "https://www.infoempleo.com/trabajo/teletrabajo/?pagina=3",
        ]
        for kw in ctx.keywords[:2]:
            urls.append(f"https://www.infoempleo.com/trabajo/en_espana/?search={quote_plus(kw + ' teletrabajo')}")
        out: list[JobIn] = []
        seen: set[str] = set()
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(self._fetch_url, u) for u in urls]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    ok, batch = fut.result()
                    if ok:
                        any_ok = True
                        for j in batch:
                            if j.url not in seen:
                                seen.add(j.url)
                                out.append(j)
                except Exception as e:
                    last_err = e
        if not any_ok and last_err:
            raise last_err
        return out
