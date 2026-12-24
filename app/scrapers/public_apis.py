"""APIs públicas en JSON (sin clave API) y comunidades como Hacker News y Reddit."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import html
import os
import re
import time
import xml.etree.ElementTree as ET

from curl_cffi import requests as c_requests

from app.filters import parse_any_date
from app.models import JobIn
from app.scrapers.base import BaseScraper, HealthResult, SourceContext, http_get


class RemotiveScraper(BaseScraper):
    id = "remotive"
    name = "Remotive"
    category = "APIs Remotas (JSON)"
    description = "Empleos remotos globales en tecnología, soporte, producto y diseño."
    health_url = "https://remotive.com/api/remote-jobs?limit=1"
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        params = {"limit": 120}
        if len(ctx.keywords) == 1:
            params["search"] = ctx.keywords[0]
        r = http_get("https://remotive.com/api/remote-jobs", params=params, timeout=14)
        r.raise_for_status()
        out: list[JobIn] = []
        for item in r.json().get("jobs", []):
            url = item.get("url", "")
            title = item.get("title", "")
            if not url or not title:
                continue
            out.append(
                JobIn(
                    title=title,
                    company=item.get("company_name") or "Remotive",
                    location=item.get("candidate_required_location") or "Worldwide",
                    source_id=self.id,
                    source_name=self.name,
                    url=url,
                    posted_at=item.get("publication_date"),
                    salary=item.get("salary") or "",
                    job_type_raw=item.get("job_type") or "",
                    description=item.get("description") or "",
                    tags=item.get("tags") or [],
                )
            )
        return out


class HimalayasScraper(BaseScraper):
    id = "himalayas"
    name = "Himalayas"
    category = "APIs Remotas (JSON)"
    description = "API pública moderna de empleos remotos con zonas horarias y restricciones."
    health_url = "https://himalayas.app/jobs/api?limit=1"
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        cutoff = (
            dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=ctx.hours_old)
            if ctx.hours_old
            else None
        )
        for offset in (0, 50, 100):
            r = http_get("https://himalayas.app/jobs/api", params={"limit": 50, "offset": offset}, timeout=14)
            r.raise_for_status()
            batch = r.json().get("jobs", [])
            if not batch:
                break
            oldest = None
            for item in batch:
                pub = item.get("pubDate")
                pdt = parse_any_date(pub)
                if oldest is None or pdt < oldest:
                    oldest = pdt
                locs = item.get("locationRestrictions") or []
                loc_str = ", ".join(locs) if locs else "Worldwide"
                url = item.get("applicationLink") or item.get("guid") or ""
                title = item.get("title") or ""
                if not url or not title:
                    continue
                cats = item.get("categories") or []
                emp = item.get("employmentType") or ""
                out.append(
                    JobIn(
                        title=title,
                        company=item.get("companyName") or "Himalayas",
                        location=loc_str,
                        source_id=self.id,
                        source_name=self.name,
                        url=url,
                        posted_at=str(pub or ""),
                        job_type_raw=f"{emp} {' '.join(cats)}".strip(),
                        description=f"{item.get('excerpt', '')} {item.get('description', '')}",
                        tags=cats,
                    )
                )
            # Si este bloque ya pasó el corte temporal, dejo de pedir más páginas
            if cutoff and oldest and oldest < cutoff:
                break
        return out


class JobicyScraper(BaseScraper):
    id = "jobicy"
    name = "Jobicy"
    category = "APIs Remotas (JSON)"
    description = "Bolsa remota mundial con soporte para búsqueda por etiqueta y región."
    health_url = "https://jobicy.com/api/v2/remote-jobs?count=1"
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def _fetch_params(self, params: dict) -> tuple[bool, list[JobIn]]:
        r = http_get("https://jobicy.com/api/v2/remote-jobs", params=params, timeout=12)
        if r.status_code != 200:
            return False, []
        jobs: list[JobIn] = []
        for item in r.json().get("jobs", []):
            jtype = item.get("jobType") or ""
            if isinstance(jtype, list):
                jtype = ", ".join(jtype)
            url = item.get("url") or ""
            title = item.get("jobTitle") or ""
            if not url or not title:
                continue
            sal = ""
            if item.get("annualSalaryMin") and item.get("annualSalaryMax"):
                sal = f"{item['annualSalaryMin']}-{item['annualSalaryMax']} {item.get('salaryCurrency', 'USD')}/yr"
            jobs.append(
                JobIn(
                    title=title,
                    company=item.get("companyName") or "Jobicy",
                    location=item.get("jobGeo") or "Worldwide",
                    source_id=self.id,
                    source_name=self.name,
                    url=url,
                    posted_at=item.get("pubDate"),
                    salary=sal,
                    job_type_raw=str(jtype),
                    description=f"{item.get('jobExcerpt', '')} {item.get('jobDescription', '')}",
                    tags=item.get("jobIndustry") or [],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        param_sets: list[dict] = [{"count": 50}]
        for kw in ctx.keywords[:3]:
            param_sets.append({"count": 50, "tag": kw})
        if not ctx.keywords:
            param_sets.extend([{"count": 50, "tag": "part-time"}, {"count": 50, "tag": "support"}])

        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(self._fetch_params, p) for p in param_sets]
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


class RemoteOKScraper(BaseScraper):
    id = "remoteok"
    name = "RemoteOK"
    category = "APIs Remotas (JSON)"
    description = "API pública de trabajos remotos tech, ventas, soporte y diseño."
    health_url = "https://remoteok.com/api"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        r = http_get("https://remoteok.com/api", timeout=14)
        r.raise_for_status()
        data = r.json()
        out: list[JobIn] = []
        # El primer elemento del JSON de RemoteOK es solo un aviso legal
        for item in data[1:180]:
            if not isinstance(item, dict) or not item.get("position"):
                continue
            url = item.get("url") or item.get("apply_url") or ""
            if not url:
                continue
            tags = item.get("tags") or []
            sal = ""
            if item.get("salary_min") and item.get("salary_max"):
                sal = f"${item['salary_min']}-${item['salary_max']}/yr"
            out.append(
                JobIn(
                    title=item.get("position", ""),
                    company=item.get("company") or "RemoteOK",
                    location=item.get("location") or "Worldwide",
                    source_id=self.id,
                    source_name=self.name,
                    url=url,
                    posted_at=str(item.get("epoch") or item.get("date") or ""),
                    salary=sal,
                    job_type_raw=" ".join(tags),
                    description=f"{' '.join(tags)} {item.get('description', '')}",
                    tags=tags,
                )
            )
        return out


class WorkingNomadsScraper(BaseScraper):
    id = "workingnomads"
    name = "Working Nomads"
    category = "APIs Remotas (JSON)"
    description = "Agregador remoto con categorías de desarrollo, admin, ventas y educación."
    health_url = "https://www.workingnomads.com/api/exposed_jobs/"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        r = http_get("https://www.workingnomads.com/api/exposed_jobs/", timeout=14)
        r.raise_for_status()
        out: list[JobIn] = []
        for item in r.json()[:200]:
            url = item.get("url") or ""
            title = item.get("title") or ""
            if not url or not title:
                continue
            raw_tags = [t.strip() for t in str(item.get("tags") or "").split(",") if t.strip()]
            out.append(
                JobIn(
                    title=title,
                    company=item.get("company_name") or "Working Nomads",
                    location=item.get("location") or "Worldwide",
                    source_id=self.id,
                    source_name=self.name,
                    url=url,
                    posted_at=item.get("pub_date"),
                    job_type_raw=item.get("category_name") or "",
                    description=f"{item.get('tags', '')} {item.get('description', '')}",
                    tags=raw_tags,
                )
            )
        return out


class ArbeitnowScraper(BaseScraper):
    id = "arbeitnow"
    name = "Arbeitnow"
    category = "APIs Remotas (JSON)"
    description = "Indexa vacantes ATS de Europa y remoto global (sin clave API), sin duplicados geo-spam."
    health_url = "https://www.arbeitnow.com/api/job-board-api?page=1"
    supports_query = False
    regions = ["Europa", "Worldwide"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        remote_only = ctx.work_modes == ["Remoto"]
        # Deduplico clones geo-spam (misma empresa + mismo título repetido por ciudad) priorizando remote=True
        by_key: dict[tuple[str, str], JobIn] = {}
        for page in (1, 2):
            r = http_get("https://www.arbeitnow.com/api/job-board-api", params={"page": page}, timeout=12)
            r.raise_for_status()
            for item in r.json().get("data", []):
                url = item.get("url") or ""
                title = (item.get("title") or "").strip()
                if not url or not title:
                    continue
                rem_flag = item.get("remote")
                raw_is_remote = bool(rem_flag) if isinstance(rem_flag, bool) else None
                if remote_only and raw_is_remote is False:
                    continue
                company = (item.get("company_name") or "Arbeitnow").strip()
                loc = item.get("location") or "Europe"
                job = JobIn(
                    title=title,
                    company=company,
                    location=loc,
                    source_id=self.id,
                    source_name=self.name,
                    url=url,
                    posted_at=str(item.get("created_at") or ""),
                    job_type_raw=" ".join(item.get("job_types") or []),
                    description=item.get("description") or "",
                    tags=item.get("tags") or [],
                    raw_is_remote=raw_is_remote,
                )
                dedup_key = (company.lower(), re.sub(r"\s+", " ", title.lower()))
                prev = by_key.get(dedup_key)
                if prev is None or (job.raw_is_remote is True and prev.raw_is_remote is not True):
                    by_key[dedup_key] = job

        # Priorizo ofertas remotas y limito a 100 únicas por corrida para mantener distribución balanceada
        ordered = sorted(by_key.values(), key=lambda j: (0 if j.raw_is_remote is True else 1))
        return ordered[:100]


class TheMuseScraper(BaseScraper):
    id = "themuse"
    name = "The Muse"
    category = "APIs Remotas (JSON)"
    description = "API pública de The Muse (actualmente cerrada/404 sin clave de socio)."
    health_url = "https://www.themuse.com/api/public/jobs?page=1&location=Flexible%20%2F%20Remote"
    regions = ["Norteamérica", "Worldwide", "Europa"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        for page in (1, 2):
            r = http_get(
                "https://www.themuse.com/api/public/jobs",
                params={"page": page, "location": "Flexible / Remote"},
                timeout=12,
            )
            r.raise_for_status()
            for item in r.json().get("results", []):
                url = (item.get("refs") or {}).get("landing_page") or ""
                title = item.get("name") or ""
                if not url or not title:
                    continue
                locs = [l.get("name", "") for l in (item.get("locations") or []) if l.get("name")]
                cats = [c.get("name", "") for c in (item.get("categories") or []) if c.get("name")]
                lvls = [l.get("name", "") for l in (item.get("levels") or []) if l.get("name")]
                out.append(
                    JobIn(
                        title=title,
                        company=(item.get("company") or {}).get("name") or "The Muse",
                        location=", ".join(locs) or "Flexible / Remote",
                        source_id=self.id,
                        source_name=self.name,
                        url=url,
                        posted_at=item.get("publication_date"),
                        job_type_raw=" ".join(lvls + cats),
                        description=item.get("contents") or "",
                        tags=cats + lvls,
                    )
                )
        return out


class HNHiringScraper(BaseScraper):
    id = "hn_hiring"
    name = "Hacker News (Who's Hiring)"
    category = "Comunidades"
    description = "Ofertas directas de startups y equipos de ingeniería desde el hilo mensual oficial de HN."
    health_url = "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=1"
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        # Filtrar por author_whoishiring garantiza el hilo oficial mensual (no posts aleatorios de otros usuarios)
        r = http_get(
            "https://hn.algolia.com/api/v1/search_by_date",
            params={"tags": "story,author_whoishiring", "hitsPerPage": 6},
            timeout=12,
        )
        r.raise_for_status()
        hits = r.json().get("hits", [])
        story_id = None
        for h in hits:
            if "who is hiring" in (h.get("title") or "").lower():
                story_id = h.get("objectID")
                break
        if not story_id:
            return []

        out: list[JobIn] = []
        seen_ids: set[str] = set()
        # Pagino hasta 3 páginas (300 comentarios) para cubrir el hilo mensual completo
        for page in range(3):
            rc = http_get(
                "https://hn.algolia.com/api/v1/search_by_date",
                params={"tags": f"comment,story_{story_id}", "hitsPerPage": 100, "page": page},
                timeout=12,
            )
            rc.raise_for_status()
            data = rc.json()
            batch = data.get("hits", [])
            if not batch:
                break
            for c in batch:
                if c.get("parent_id") and str(c.get("parent_id")) != str(story_id):
                    continue
                cid = str(c.get("objectID") or "")
                if not cid or cid in seen_ids:
                    continue
                seen_ids.add(cid)
                raw_txt = c.get("comment_text") or ""
                if len(raw_txt) < 40:
                    continue
                first_raw = re.sub(r"<[^>]+>", " ", raw_txt.split("<p>")[0])
                first_line = re.sub(r"\s+", " ", html.unescape(first_raw)).strip()
                parts = [p.strip() for p in first_line.split("|") if p.strip()]
                company = parts[0][:60] if parts else f"HN ({c.get('author', 'user')})"
                title = parts[1][:110] if len(parts) > 1 else first_line[:110]
                loc = " | ".join(parts[2:4])[:80] if len(parts) > 2 else "Remote / HN"
                out.append(
                    JobIn(
                        title=title or "Tech Role (HN)",
                        company=company,
                        location=loc,
                        source_id=self.id,
                        source_name=self.name,
                        url=f"https://news.ycombinator.com/item?id={cid}",
                        posted_at=c.get("created_at"),
                        description=raw_txt,
                        tags=["Hacker News", "Direct"],
                    )
                )
            if page + 1 >= int(data.get("nbPages") or 1):
                break
        return out


class RedditArcticShiftScraper(BaseScraper):
    id = "reddit"
    name = "Reddit (Hiring Subreddits)"
    category = "Comunidades"
    description = "Escanea 16 subreddits vía OAuth (REDDIT_CLIENT_ID/SECRET), ArcticShift o fallback RSS multireddit."
    health_url = "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=forhire&limit=1"
    regions = ["Worldwide", "LATAM", "Norteamérica", "Europa"]

    SUBREDDITS = [
        "forhire",
        "hiring",
        "VirtualAssistant",
        "RemoteJobs",
        "WorkOnline",
        "PythonJobs",
        "jobbit",
        "remotejs",
        "remotework",
        "Freelance_forhire",
        "vzla",
        "empleos_AR",
        "devsarg",
        "chileIT",
        "taquerosprogramadores",
        "ColombiaEmpleo",
    ]
    LATAM_SUBS = {"vzla", "empleos_AR", "devsarg", "chileIT", "taquerosprogramadores", "ColombiaEmpleo"}

    FOR_HIRE_RE = re.compile(
        r"^\s*\[?\s*for\s*hire\s*\]?|looking\s+for\s+(a\s+)?(job|work)|busco\s+(trabajo|empleo)|me\s+ofrezco|hire\s+me",
        re.I,
    )
    HIRING_RE = re.compile(
        r"\[\s*hiring\s*\]|\[\s*task\s*\]|\bhiring\b|\bvacante|\bcontratando|\bse\s+busca|\bbuscamos|\bremote\s+job",
        re.I,
    )
    SPAM_RE = re.compile(r"onlyfans|\bof\s+chatter|\bnsfw\b|karma\s+farm|rent\s+your\s+account", re.I)

    def _get_oauth_token(self, timeout: float = 6.0) -> str | None:
        cid = os.environ.get("REDDIT_CLIENT_ID", "").strip()
        secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
        if not cid or not secret:
            return None
        r = c_requests.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=(cid, secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": "linux:jobfinder:2.0"},
            timeout=timeout,
        )
        if r.status_code == 200:
            return r.json().get("access_token")
        return None

    def _probe_arctic(self, timeout: float = 6.0) -> tuple[bool, int | None, str]:
        try:
            # allow_redirects=False evita quedarse colgado en loops 301 cuando ArcticShift está caído
            r = c_requests.get(self.health_url, allow_redirects=False, timeout=timeout)
            if r.status_code == 200:
                return True, 200, ""
            return False, r.status_code, f"ArcticShift HTTP {r.status_code}"
        except Exception as e:
            return False, None, f"ArcticShift: {str(e)[:80]}"

    def _probe_rss(self, timeout: float = 6.0) -> tuple[bool, int | None, str]:
        try:
            r = http_get(
                "https://www.reddit.com/r/RemoteJobs+forhire/new.rss",
                params={"limit": 5},
                timeout=timeout,
            )
            if r.status_code == 200 and "<feed" in r.text[:250]:
                return True, 200, ""
            return False, r.status_code, f"Reddit RSS HTTP {r.status_code}"
        except Exception as e:
            return False, None, f"Reddit RSS: {str(e)[:80]}"

    def health_check(self, timeout: float = 6.0) -> HealthResult:
        t0 = time.perf_counter()
        try:
            if os.environ.get("REDDIT_CLIENT_ID") and os.environ.get("REDDIT_CLIENT_SECRET"):
                tok = self._get_oauth_token(timeout=timeout)
                ms = int((time.perf_counter() - t0) * 1000)
                if tok:
                    return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=ms)
                return HealthResult(source_id=self.id, healthy=False, status_code=401, latency_ms=ms, error="OAuth inválido")

            ok_a, code_a, err_a = self._probe_arctic(timeout=timeout)
            if ok_a:
                ms = int((time.perf_counter() - t0) * 1000)
                return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=ms)

            ok_r, code_r, err_r = self._probe_rss(timeout=timeout)
            ms = int((time.perf_counter() - t0) * 1000)
            if ok_r:
                return HealthResult(source_id=self.id, healthy=True, status_code=200, latency_ms=ms)

            return HealthResult(
                source_id=self.id,
                healthy=False,
                status_code=code_a or code_r,
                latency_ms=ms,
                error=f"{err_a}; {err_r} (configura REDDIT_CLIENT_ID/SECRET)"[:140],
            )
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return HealthResult(source_id=self.id, healthy=False, latency_ms=ms, error=str(e)[:120])

    def _filter_posts(self, sub: str, posts: list[dict], after_utc: int) -> list[JobIn]:
        jobs: list[JobIn] = []
        for p in posts:
            created = p.get("created_utc")
            if created and float(created) < after_utc:
                continue
            title = (p.get("title") or "").strip()
            body = (p.get("selftext") or "").strip()
            if not title or self.FOR_HIRE_RE.search(title) or self.SPAM_RE.search(f"{title} {body}"):
                continue
            if not self.HIRING_RE.search(f"{title} {body[:400]}"):
                continue
            permalink = p.get("permalink") or f"/r/{sub}/comments/{p.get('id', '')}/"
            url = permalink if permalink.startswith("http") else f"https://www.reddit.com{permalink}"
            posted_iso = (
                dt.datetime.fromtimestamp(float(created), tz=dt.timezone.utc).isoformat()
                if created
                else p.get("posted_iso")
            )
            jobs.append(
                JobIn(
                    title=title[:140],
                    company=f"r/{sub} (u/{p.get('author', 'reddit')})",
                    location="LATAM" if sub in self.LATAM_SUBS else "Worldwide",
                    source_id=self.id,
                    source_name=self.name,
                    url=url,
                    posted_at=posted_iso,
                    description=body[:1400],
                    tags=[f"r/{sub}", "Reddit"],
                )
            )
        return jobs

    def _fetch_multireddit_rss(self, after_utc: int) -> tuple[bool, list[JobIn]]:
        """Fallback en solo 2 peticiones Atom RSS agrupadas para evitar rate-limits."""
        groups = [
            [s for s in self.SUBREDDITS if s not in self.LATAM_SUBS],
            [s for s in self.SUBREDDITS if s in self.LATAM_SUBS],
        ]
        ns = {"a": "http://www.w3.org/2005/Atom"}
        any_ok = False
        out: list[JobIn] = []
        for idx, subs in enumerate(groups):
            if idx > 0:
                time.sleep(1.0)
            url = f"https://www.reddit.com/r/{'+'.join(subs)}/new.rss"
            r = http_get(url, params={"limit": 100}, timeout=10)
            if r.status_code != 200 or "<feed" not in r.text[:250]:
                continue
            any_ok = True
            root = ET.fromstring(r.content)
            for entry in root.findall("a:entry", ns):
                title = (entry.findtext("a:title", "", ns) or "").strip()
                link_el = entry.find("a:link", ns)
                href = link_el.attrib.get("href", "") if link_el is not None else ""
                m_sub = re.search(r"/r/([^/]+)/", href)
                sub = m_sub.group(1) if m_sub else subs[0]
                author_el = entry.find("a:author/a:name", ns)
                author = (author_el.text or "reddit").lstrip("/u/") if author_el is not None else "reddit"
                updated = entry.findtext("a:updated", "", ns) or ""
                content = entry.findtext("a:content", "", ns) or ""
                created_utc = None
                if updated:
                    try:
                        created_utc = parse_any_date(updated).timestamp()
                    except Exception:
                        created_utc = None
                out.extend(
                    self._filter_posts(
                        sub,
                        [
                            {
                                "title": title,
                                "selftext": re.sub(r"<[^>]+>", " ", html.unescape(content)),
                                "author": author,
                                "permalink": href,
                                "created_utc": created_utc,
                                "posted_iso": updated,
                            }
                        ],
                        after_utc,
                    )
                )
        return any_ok, out

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        hours = ctx.hours_old or 168
        after_utc = int(time.time()) - hours * 3600
        tok = self._get_oauth_token()
        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None

        # Si no hay OAuth, verifico rápido si ArcticShift responde antes de disparar 16 hilos
        use_arctic = False
        if not tok:
            ok_a, _, err_a = self._probe_arctic(timeout=5.0)
            use_arctic = ok_a
            if not ok_a:
                ok_rss, rss_jobs = self._fetch_multireddit_rss(after_utc)
                if ok_rss:
                    return rss_jobs
                raise RuntimeError(f"{err_a}; fallback RSS sin acceso (configura REDDIT_CLIENT_ID/SECRET)")

        def _fetch_sub(sub: str) -> tuple[bool, list[JobIn]]:
            if tok:
                r = c_requests.get(
                    f"https://oauth.reddit.com/r/{sub}/new",
                    params={"limit": 35},
                    headers={"Authorization": f"bearer {tok}", "User-Agent": "linux:jobfinder:2.0"},
                    timeout=9,
                )
                if r.status_code != 200:
                    return False, []
                posts = [c.get("data", {}) for c in r.json().get("data", {}).get("children", [])]
                return True, self._filter_posts(sub, posts, after_utc)

            if not use_arctic:
                return False, []
            r = c_requests.get(
                "https://arctic-shift.photon-reddit.com/api/posts/search",
                params={"subreddit": sub, "after": after_utc, "limit": 40, "sort": "desc"},
                allow_redirects=False,
                timeout=9,
            )
            if r.status_code != 200:
                return False, []
            return True, self._filter_posts(sub, r.json().get("data", []), after_utc)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(_fetch_sub, s) for s in self.SUBREDDITS]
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
