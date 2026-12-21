"""Vacantes directas desde sistemas ATS públicos (Greenhouse, Lever y Ashby) en paralelo."""

from __future__ import annotations

import concurrent.futures

from app.models import JobIn
from app.scrapers.base import BaseScraper, SourceContext, http_get


class GreenhouseATSScraper(BaseScraper):
    id = "greenhouse_ats"
    name = "Greenhouse (ATS Directo)"
    category = "ATS Directos (Sin Intermediarios)"
    description = "Vacantes directas desde boards JSON públicos de empresas remotas (GitLab, B12, Wikimedia, Canonical, etc.)."
    health_url = "https://boards-api.greenhouse.io/v1/boards/gitlab/jobs"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    BOARDS: list[tuple[str, str]] = [
        ("gitlab", "GitLab"),
        ("b12", "B12"),
        ("wikimedia", "Wikimedia Foundation"),
        ("canonical", "Canonical"),
        ("remotecom", "Remote.com"),
        ("mozilla", "Mozilla"),
        ("datadog", "Datadog"),
        ("cloudflare", "Cloudflare"),
    ]

    def _fetch_board(self, slug: str, company: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "false"}, timeout=9)
        if r.status_code != 200:
            return False, []
        jobs: list[JobIn] = []
        for item in r.json().get("jobs", [])[:35]:
            loc = (item.get("location") or {}).get("name") or "Remote"
            url = item.get("absolute_url") or ""
            title = item.get("title") or ""
            if not url or not title:
                continue
            depts = [d.get("name", "") for d in (item.get("departments") or []) if d.get("name")]
            jobs.append(
                JobIn(
                    title=title,
                    company=company,
                    location=loc,
                    source_id=self.id,
                    source_name=f"Greenhouse ({company})",
                    url=url,
                    posted_at=item.get("updated_at"),
                    description=f"{title} — {company} — {loc} — {', '.join(depts)}",
                    tags=["Greenhouse", "Direct"] + depts[:3],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(self._fetch_board, slug, comp) for slug, comp in self.BOARDS]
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


class LeverATSScraper(BaseScraper):
    id = "lever_ats"
    name = "Lever (ATS Directo)"
    category = "ATS Directos (Sin Intermediarios)"
    description = "API pública JSON de Lever para carreras directas en empresas remotas y tech."
    health_url = "https://api.lever.co/v0/postings/spotify?mode=json&limit=1"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    BOARDS: list[tuple[str, str]] = [
        ("spotify", "Spotify"),
        ("plaid", "Plaid"),
        ("vimeo", "Vimeo"),
        ("netflix", "Netflix"),
        ("palantir", "Palantir"),
    ]

    def _fetch_board(self, slug: str, company: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=9)
        if r.status_code != 200:
            return False, []
        items = r.json()
        if not isinstance(items, list):
            return False, []
        jobs: list[JobIn] = []
        for item in items[:30]:
            cats = item.get("categories") or {}
            loc = cats.get("location") or "Remote"
            commitment = cats.get("commitment") or ""
            team = cats.get("team") or ""
            url = item.get("hostedUrl") or ""
            title = item.get("text") or ""
            if not url or not title:
                continue
            jobs.append(
                JobIn(
                    title=title,
                    company=company,
                    location=loc,
                    source_id=self.id,
                    source_name=f"Lever ({company})",
                    url=url,
                    posted_at=str(item.get("createdAt") or ""),
                    job_type_raw=commitment,
                    description=f"{item.get('descriptionPlain', '')[:900]} {team}",
                    tags=["Lever", "Direct", team] if team else ["Lever", "Direct"],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            futs = [ex.submit(self._fetch_board, slug, comp) for slug, comp in self.BOARDS]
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


class AshbyATSScraper(BaseScraper):
    id = "ashby_ats"
    name = "Ashby (ATS Directo)"
    category = "ATS Directos (Sin Intermediarios)"
    description = "API pública de Ashby HQ con vacantes directas de startups remotas y de IA."
    health_url = "https://api.ashbyhq.com/posting-api/job-board/linear"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    BOARDS: list[tuple[str, str]] = [
        ("linear", "Linear"),
        ("notion", "Notion"),
        ("vercel", "Vercel"),
        ("supabase", "Supabase"),
        ("deel", "Deel"),
        ("posthog", "PostHog"),
    ]

    def _fetch_board(self, slug: str, company: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=9)
        if r.status_code != 200:
            return False, []
        jobs: list[JobIn] = []
        for item in r.json().get("jobs", [])[:35]:
            url = item.get("jobUrl") or item.get("applyUrl") or ""
            title = item.get("title") or ""
            if not url or not title:
                continue
            loc = item.get("location") or ("Remote" if item.get("isRemote") else "Global")
            if item.get("isRemote") and "remote" not in loc.lower():
                loc = f"{loc} (Remote)"
            dept = item.get("department") or ""
            emp = item.get("employmentType") or ""
            jobs.append(
                JobIn(
                    title=title,
                    company=company,
                    location=loc,
                    source_id=self.id,
                    source_name=f"Ashby ({company})",
                    url=url,
                    posted_at=item.get("publishedAt"),
                    job_type_raw=emp,
                    description=f"{title} — {company} — {dept} — {loc}",
                    tags=["Ashby", "Direct", dept] if dept else ["Ashby", "Direct"],
                )
            )
        return True, jobs

    def fetch(self, ctx: SourceContext) -> list[JobIn]:
        out: list[JobIn] = []
        any_ok = False
        last_err: Exception | None = None
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(self._fetch_board, slug, comp) for slug, comp in self.BOARDS]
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
