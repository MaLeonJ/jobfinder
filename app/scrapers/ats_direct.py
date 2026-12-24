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
        ("canonical", "Canonical"),
        ("wikimedia", "Wikimedia Foundation"),
        ("mozilla", "Mozilla"),
        ("datadog", "Datadog"),
        ("cloudflare", "Cloudflare"),
        ("vercel", "Vercel"),
        ("stripe", "Stripe"),
        ("dropbox", "Dropbox"),
        ("elastic", "Elastic"),
        ("duolingo", "Duolingo"),
        ("b12", "B12"),
    ]

    def _fetch_board(self, slug: str, company: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "false"}, timeout=9)
        if r.status_code != 200:
            return False, []
        raw_items = r.json().get("jobs", [])
        raw_items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        jobs: list[JobIn] = []
        for item in raw_items[:25]:
            loc = (item.get("location") or {}).get("name") or "Global"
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
    health_url = "https://api.lever.co/v0/postings/palantir?mode=json&limit=1"
    supports_query = False
    regions = ["Worldwide", "Norteamérica", "Europa", "LATAM"]

    BOARDS: list[tuple[str, str]] = [
        ("palantir", "Palantir"),
        ("zoox", "Zoox"),
        ("crypto", "Crypto.com"),
        ("ro", "Ro"),
        ("coupa", "Coupa"),
        ("outreach", "Outreach"),
        ("wealthfront", "Wealthfront"),
    ]

    def _fetch_board(self, slug: str, company: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=9)
        if r.status_code != 200:
            return False, []
        items = r.json()
        if not isinstance(items, list):
            return False, []
        items.sort(key=lambda x: int(x.get("createdAt") or 0), reverse=True)
        jobs: list[JobIn] = []
        for item in items[:25]:
            cats = item.get("categories") or {}
            loc = cats.get("location") or "Global"
            commitment = cats.get("commitment") or ""
            team = cats.get("team") or ""
            wp = str(item.get("workplaceType") or "").strip().lower()
            raw_is_remote = True if wp == "remote" else (False if wp == "onsite" else None)
            if wp == "hybrid" and "hybrid" not in loc.lower():
                loc = f"{loc} (Hybrid)"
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
                    description=f"{item.get('descriptionPlain', '')[:2200]} {team}",
                    tags=["Lever", "Direct", team] if team else ["Lever", "Direct"],
                    raw_is_remote=raw_is_remote,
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
        ("supabase", "Supabase"),
        ("posthog", "PostHog"),
        ("openai", "OpenAI"),
        ("perplexity", "Perplexity"),
        ("cohere", "Cohere"),
        ("elevenlabs", "ElevenLabs"),
        ("replit", "Replit"),
        ("kraken.com", "Kraken"),
        ("modal", "Modal"),
    ]

    def _fetch_board(self, slug: str, company: str) -> tuple[bool, list[JobIn]]:
        r = http_get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=9)
        if r.status_code != 200:
            return False, []
        raw_items = r.json().get("jobs", [])
        raw_items.sort(key=lambda x: str(x.get("publishedAt") or ""), reverse=True)
        jobs: list[JobIn] = []
        for item in raw_items[:25]:
            url = item.get("jobUrl") or item.get("applyUrl") or ""
            title = item.get("title") or ""
            if not url or not title:
                continue
            is_rem_flag = item.get("isRemote")
            wp = str(item.get("workplaceType") or "").strip().lower()
            raw_is_remote = True if (is_rem_flag is True or wp == "remote") else (False if (is_rem_flag is False or wp == "onsite") else None)
            loc = item.get("location") or ("Remote" if raw_is_remote else "Global")
            if wp == "hybrid" and "hybrid" not in loc.lower():
                loc = f"{loc} (Hybrid)"
            dept = item.get("department") or ""
            emp = item.get("employmentType") or ""
            desc_plain = str(item.get("descriptionPlain") or "")[:2000]
            desc = desc_plain if desc_plain else f"{title} — {company} — {dept} — {loc}"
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
                    description=desc,
                    tags=["Ashby", "Direct", dept] if dept else ["Ashby", "Direct"],
                    raw_is_remote=raw_is_remote,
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
