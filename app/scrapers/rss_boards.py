"""Fuentes por RSS/XML: rápidas, estables y sin bloqueos anti-bot."""

from __future__ import annotations

import concurrent.futures
import warnings
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from app.models import JobIn
from app.scrapers.base import BaseScraper, SourceContext, http_get


class WeWorkRemotelyScraper(BaseScraper):
    id = "weworkremotely"
    name = "We Work Remotely"
    category = "Feeds RSS"
    description = "Feed RSS oficial de una de las mayores bolsas remotas globales."
    health_url = "https://weworkremotely.com/remote-jobs.rss"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        r = http_get(self.health_url, timeout=14)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        out: list[JobIn] = []
        for item in root.findall(".//item")[:150]:
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not raw_title or not link:
                continue
            company, title = (
                [p.strip() for p in raw_title.split(":", 1)]
                if ":" in raw_title
                else ("We Work Remotely", raw_title)
            )
            out.append(
                JobIn(
                    title=title,
                    company=company,
                    location=(item.findtext("region") or "Worldwide").strip() or "Worldwide",
                    source_id=self.id,
                    source_name=self.name,
                    url=link,
                    posted_at=item.findtext("pubDate"),
                    job_type_raw=(item.findtext("type") or "").strip(),
                    description=item.findtext("description") or "",
                    tags=["WWR", "Remote"],
                )
            )
        return out


class NoDeskScraper(BaseScraper):
    id = "nodesk"
    name = "NoDesk"
    category = "Feeds RSS"
    description = "Empleos remotos curados en desarrollo, soporte, marketing, diseño y operaciones."
    health_url = "https://nodesk.co/remote-jobs/index.xml"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa"]

    FEED_URLS = [
        "https://nodesk.co/remote-jobs/index.xml",
        "https://nodesk.co/remote-jobs/engineering/index.xml",
        "https://nodesk.co/remote-jobs/customer-support/index.xml",
        "https://nodesk.co/remote-jobs/operations/index.xml",
        "https://nodesk.co/remote-jobs/marketing/index.xml",
        "https://nodesk.co/remote-jobs/design/index.xml",
    ]

    def _fetch_feed(self, url: str) -> list[JobIn]:
        r = http_get(url, timeout=12)
        if r.status_code != 200:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        jobs: list[JobIn] = []
        for item in soup.find_all("item")[:50]:
            t_el = item.find("title")
            l_el = item.find("link") or item.find("guid")
            p_el = item.find("pubdate")
            d_el = item.find("description")
            title = t_el.get_text(" ", strip=True) if t_el else ""
            link = l_el.get_text(strip=True) if l_el else ""
            if not link and l_el and l_el.next_sibling:
                link = str(l_el.next_sibling).strip()
            if not title or not link:
                continue
            jobs.append(
                JobIn(
                    title=title,
                    company="NoDesk",
                    location="Worldwide (Remote)",
                    source_id=self.id,
                    source_name=self.name,
                    url=link,
                    posted_at=p_el.get_text(strip=True) if p_el else None,
                    description=d_el.get_text(" ", strip=True) if d_el else "",
                    tags=["NoDesk"],
                )
            )
        return jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        seen: set[str] = set()
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(self._fetch_feed, u) for u in self.FEED_URLS]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    batch = fut.result()
                    if batch:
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


class RWFAScraper(BaseScraper):
    id = "rwfa"
    name = "RealWorkFromAnywhere"
    category = "Feeds RSS"
    description = "Vacantes 100% sin restricción geográfica (Work From Anywhere)."
    health_url = "https://www.realworkfromanywhere.com/rss.xml"
    supports_query = False
    regions = ["Worldwide"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        r = http_get(self.health_url, timeout=14)
        r.raise_for_status()
        # Uso BeautifulSoup porque a veces este RSS trae entidades HTML sin escapar que rompen ElementTree
        soup = BeautifulSoup(r.text, "html.parser")
        out: list[JobIn] = []
        for item in soup.find_all("item")[:150]:
            title_el = item.find("title")
            link_el = item.find("link") or item.find("guid")
            pub_el = item.find("pubdate")
            desc_el = item.find("description")
            title = title_el.get_text(strip=True) if title_el else ""
            if title.startswith("<![CDATA[") and title.endswith("]]>"):
                title = title[9:-3].strip()
            link = link_el.get_text(strip=True) if link_el else ""
            if not link and link_el and link_el.next_sibling:
                link = str(link_el.next_sibling).strip()
            if not title or not link:
                continue
            desc = desc_el.get_text(" ", strip=True) if desc_el else ""
            if desc.startswith("<![CDATA[") and desc.endswith("]]>"):
                desc = desc[9:-3].strip()
            out.append(
                JobIn(
                    title=title,
                    company="RealWorkFromAnywhere",
                    location="Worldwide (Anywhere)",
                    source_id=self.id,
                    source_name=self.name,
                    url=link,
                    posted_at=pub_el.get_text(strip=True) if pub_el else None,
                    description=desc,
                    tags=["Anywhere", "Remote"],
                )
            )
        return out


class PythonOrgScraper(BaseScraper):
    id = "python_org"
    name = "Python.org Jobs"
    category = "Feeds RSS"
    description = "Bolsa oficial de la Python Software Foundation (roles Python/Django/Data)."
    health_url = "https://www.python.org/jobs/feed/rss/"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        r = http_get(self.health_url, timeout=14)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        out: list[JobIn] = []
        for item in root.findall(".//item")[:100]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not title or not link:
                continue
            desc = item.findtext("description") or ""
            loc = "Worldwide (Remote)" if "remote" in f"{title} {desc}".lower() else "Global"
            out.append(
                JobIn(
                    title=title,
                    company="Python.org",
                    location=loc,
                    source_id=self.id,
                    source_name=self.name,
                    url=link,
                    posted_at=item.findtext("pubDate"),
                    description=desc,
                    tags=["Python"],
                )
            )
        return out


class BerlinStartupJobsScraper(BaseScraper):
    id = "berlin_startup"
    name = "Berlin Startup Jobs"
    category = "Feeds RSS"
    description = "Startups tecnológicas europeas (muchas con modalidad remota EU/Global)."
    health_url = "https://berlinstartupjobs.com/feed/"
    supports_query = False
    regions = ["Europa", "Worldwide"]

    def _fetch_page(self, page: int) -> list[JobIn]:
        url = self.health_url if page == 1 else f"{self.health_url}?paged={page}"
        r = http_get(url, timeout=12)
        if r.status_code != 200:
            return []
        # BeautifulSoup evita fallos por entidades HTML sin escapar en páginas 2+
        soup = BeautifulSoup(r.text, "html.parser")
        jobs: list[JobIn] = []
        for item in soup.find_all("item")[:40]:
            t_el = item.find("title")
            l_el = item.find("link") or item.find("guid")
            p_el = item.find("pubdate")
            d_el = item.find("description")
            raw_title = t_el.get_text(" ", strip=True) if t_el else ""
            link = l_el.get_text(strip=True) if l_el else ""
            if not link and l_el and l_el.next_sibling:
                link = str(l_el.next_sibling).strip()
            if not raw_title or not link:
                continue
            parts = [p.strip() for p in raw_title.split("//", 1)]
            title = parts[0]
            company = parts[1] if len(parts) > 1 else "Startup EU"
            cats = [c.get_text(strip=True) for c in item.find_all("category") if c.get_text(strip=True)]
            desc = d_el.get_text(" ", strip=True) if d_el else ""
            jobs.append(
                JobIn(
                    title=title,
                    company=company,
                    location="Berlin, Alemania",
                    source_id=self.id,
                    source_name=self.name,
                    url=link,
                    posted_at=p_el.get_text(strip=True) if p_el else None,
                    description=f"{desc} {' '.join(cats)}".strip(),
                    tags=cats[:6],
                )
            )
        return jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        seen: set[str] = set()
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(self._fetch_page, p) for p in (1, 2, 3, 4)]
            for fut in concurrent.futures.as_completed(futs):
                try:
                    batch = fut.result()
                    if batch:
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


class RemoteJobsEuroScraper(BaseScraper):
    id = "euro_remote"
    name = "Jobspresso"
    category = "Feeds RSS"
    description = "Feed RSS de Jobspresso con ofertas remotas en tech, marketing y soporte."
    health_url = "https://jobspresso.co/feed/?post_type=job_listing"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        r = http_get(self.health_url, timeout=14)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        out: list[JobIn] = []
        for item in root.findall(".//item")[:100]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not title or not link:
                continue
            out.append(
                JobIn(
                    title=title,
                    company="Jobspresso",
                    location="Worldwide (Remote)",
                    source_id=self.id,
                    source_name="Jobspresso",
                    url=link,
                    posted_at=item.findtext("pubDate"),
                    description=item.findtext("description") or "",
                    tags=["Jobspresso", "Remote"],
                )
            )
        return out
