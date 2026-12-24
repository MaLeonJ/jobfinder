"""Capa SQLite optimizada con índices, PRAGMAs rápidos y consultas empujadas a SQL."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from app.classifier import classify_job, compute_content_hash, normalize_company
from app.filters import (
    CDATA_RE,
    CompiledFilter,
    WINDOW_HOURS,
    build_search_blob,
    clean_html,
    detect_region_and_country,
    detect_work_mode,
    extract_auto_tags,
    parse_any_date,
    parse_any_date_with_flag,
    to_utc_iso,
)
from app.models import FilterRequest, VALID_MODALITIES, VALID_STATUSES, VALID_WORK_MODES

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "jobfinder.db"


class Database:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        # Ajustes de rendimiento seguros en modo WAL para consultas y escrituras locales rápidas
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA cache_size=-16000;")
        conn.execute("PRAGMA mmap_size=67108864;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT NOT NULL,
                    region TEXT NOT NULL,
                    country TEXT NOT NULL,
                    language TEXT NOT NULL,
                    modalities_json TEXT NOT NULL,
                    work_mode TEXT NOT NULL DEFAULT 'Remoto',
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    salary TEXT DEFAULT '',
                    posted_at TEXT NOT NULL,
                    date_estimated INTEGER NOT NULL DEFAULT 0,
                    description TEXT DEFAULT '',
                    tags_json TEXT DEFAULT '[]',
                    search_blob TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'Nueva',
                    cv_used TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    followup_date TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_posted ON jobs(posted_at DESC);
                CREATE INDEX IF NOT EXISTS idx_jobs_status_posted ON jobs(status, posted_at DESC);
                CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source_id);
                CREATE INDEX IF NOT EXISTS idx_jobs_lang ON jobs(language);
                CREATE INDEX IF NOT EXISTS idx_jobs_region ON jobs(region);

                CREATE TABLE IF NOT EXISTS source_health (
                    source_id TEXT PRIMARY KEY,
                    healthy INTEGER NOT NULL DEFAULT 1,
                    status_code INTEGER,
                    latency_ms INTEGER,
                    error TEXT DEFAULT '',
                    checked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    config_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT DEFAULT '',
                    sources_json TEXT NOT NULL,
                    total_raw INTEGER DEFAULT 0,
                    total_new INTEGER DEFAULT 0,
                    errors_json TEXT DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'running'
                );

                CREATE TABLE IF NOT EXISTS company_stats (
                    company_norm TEXT PRIMARY KEY,
                    total_jobs INTEGER NOT NULL DEFAULT 0,
                    remote_count INTEGER NOT NULL DEFAULT 0,
                    hybrid_count INTEGER NOT NULL DEFAULT 0,
                    onsite_count INTEGER NOT NULL DEFAULT 0,
                    part_time_count INTEGER NOT NULL DEFAULT 0,
                    full_time_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    field TEXT NOT NULL,
                    old_value TEXT DEFAULT '',
                    correct_value TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )

            # Migración automática de columnas nuevas sin tocar las notas ni el estado del tracker
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            if "search_blob" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN search_blob TEXT DEFAULT ''")
            if "work_mode" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN work_mode TEXT NOT NULL DEFAULT ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_work_mode ON jobs(work_mode)")
            if "date_estimated" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN date_estimated INTEGER NOT NULL DEFAULT 0")
            if "work_mode_confidence" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN work_mode_confidence REAL NOT NULL DEFAULT 0.5")
            if "modality_confidence" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN modality_confidence REAL NOT NULL DEFAULT 0.5")
            if "classification_meta" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN classification_meta TEXT NOT NULL DEFAULT '{}'")
            if "content_hash" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_wm_conf ON jobs(work_mode, work_mode_confidence)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_content_hash ON jobs(content_hash)")

            # Relleno work_mode analizando título, ubicación y descripción de vacantes ya guardadas
            missing_wm = conn.execute(
                "SELECT id, title, location, description, source_id FROM jobs WHERE work_mode IS NULL OR work_mode = ''"
            ).fetchall()
            if missing_wm:
                conn.executemany(
                    "UPDATE jobs SET work_mode = ? WHERE id = ?",
                    [
                        (
                            detect_work_mode(r["title"], r["location"], r["description"] or "", r["source_id"]),
                            r["id"],
                        )
                        for r in missing_wm
                    ],
                )

            missing = conn.execute(
                "SELECT id, title, company, location, description, tags_json FROM jobs WHERE search_blob IS NULL OR search_blob = ''"
            ).fetchall()
            if missing:
                conn.executemany(
                    "UPDATE jobs SET search_blob = ? WHERE id = ?",
                    [
                        (
                            build_search_blob(
                                r["title"],
                                r["company"],
                                r["location"],
                                r["description"] or "",
                                json.loads(r["tags_json"] or "[]"),
                            ),
                            r["id"],
                        )
                        for r in missing
                    ],
                )

            # Normalizo cualquier posted_at viejo o corrupto (ej. años 8500/0900 o formato sin 'Z')
            bad_dates = conn.execute(
                "SELECT id, posted_at, first_seen_at FROM jobs WHERE length(posted_at) != 20 OR posted_at NOT LIKE '%Z'"
            ).fetchall()
            if bad_dates:
                fixed_rows = []
                for r in bad_dates:
                    p = r["posted_at"] or ""
                    # Si el año era imposible (futuro > 2027 o < 2018), uso first_seen_at
                    dt_parsed = parse_any_date(p)
                    if p[:4].isdigit() and (int(p[:4]) > 2027 or int(p[:4]) < 2018):
                        dt_parsed = parse_any_date(r["first_seen_at"])
                    fixed_rows.append((to_utc_iso(dt_parsed), r["id"]))
                conn.executemany("UPDATE jobs SET posted_at = ? WHERE id = ?", fixed_rows)

    @staticmethod
    def _row_to_job(row: sqlite3.Row, include_blob: bool = False, geo_spam_count: int = 1) -> dict[str, Any]:
        keys = set(row.keys())
        meta_raw = row["classification_meta"] if "classification_meta" in keys else "{}"
        try:
            cls_meta = json.loads(meta_raw or "{}")
            if not isinstance(cls_meta, dict):
                cls_meta = {}
        except Exception:
            cls_meta = {}

        out = {
            "id": row["id"],
            "title": row["title"],
            "company": row["company"],
            "location": row["location"],
            "region": row["region"],
            "country": row["country"],
            "language": row["language"],
            "modalities": json.loads(row["modalities_json"] or "[]"),
            "work_mode": row["work_mode"] or "Remoto",
            "work_mode_confidence": float(row["work_mode_confidence"]) if "work_mode_confidence" in keys and row["work_mode_confidence"] is not None else 0.5,
            "modality_confidence": float(row["modality_confidence"]) if "modality_confidence" in keys and row["modality_confidence"] is not None else 0.5,
            "classification_meta": cls_meta,
            "content_hash": (row["content_hash"] or "") if "content_hash" in keys else "",
            "geo_spam_count": geo_spam_count,
            "source_id": row["source_id"],
            "source_name": row["source_name"],
            "url": row["url"],
            "salary": row["salary"] or "",
            "posted_at": row["posted_at"],
            "date_estimated": bool(row["date_estimated"]) if "date_estimated" in keys else False,
            "description": row["description"] or "",
            "tags": json.loads(row["tags_json"] or "[]"),
            "status": row["status"],
            "cv_used": row["cv_used"] or "",
            "notes": row["notes"] or "",
            "followup_date": row["followup_date"] or "",
            "first_seen_at": row["first_seen_at"],
            "updated_at": row["updated_at"],
        }
        if include_blob:
            out["search_blob"] = row["search_blob"] or ""
        return out

    def get_company_prior(self, company: str) -> Optional[dict[str, Any]]:
        norm = normalize_company(company)
        if not norm or norm == "desconocida":
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM company_stats WHERE company_norm = ?", (norm,)).fetchone()
        return dict(row) if row else None

    def get_company_priors_map(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM company_stats WHERE total_jobs >= 3").fetchall()
        return {r["company_norm"]: dict(r) for r in rows}

    def _rebuild_company_stats_conn(self, conn: sqlite3.Connection) -> None:
        now_iso = to_utc_iso(dt.datetime.now(dt.timezone.utc))
        rows = conn.execute("SELECT company, work_mode, modalities_json FROM jobs").fetchall()
        agg: dict[str, list[int]] = {}
        for r in rows:
            cn = normalize_company(r["company"])
            if not cn or cn == "desconocida":
                continue
            slot = agg.setdefault(cn, [0, 0, 0, 0, 0, 0])
            slot[0] += 1
            wm = r["work_mode"] or ""
            if wm == "Remoto":
                slot[1] += 1
            elif wm == "Híbrido":
                slot[2] += 1
            else:
                slot[3] += 1
            mods = json.loads(r["modalities_json"] or "[]")
            if "Part-Time" in mods:
                slot[4] += 1
            if "Full-Time" in mods:
                slot[5] += 1
        conn.execute("DELETE FROM company_stats")
        if agg:
            conn.executemany(
                """
                INSERT INTO company_stats (
                    company_norm, total_jobs, remote_count, hybrid_count,
                    onsite_count, part_time_count, full_time_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [(cn, *vals, now_iso) for cn, vals in agg.items()],
            )

    def upsert_jobs(self, enriched_jobs: list[dict[str, Any]]) -> tuple[int, int]:
        """Inserta vacantes nuevas en lote o refresca descripción/salario sin pisar el tracker."""
        if not enriched_jobs:
            return (0, 0)

        # Deduplico en memoria dentro del mismo lote por si la fuente repitió URLs
        deduped: dict[str, dict[str, Any]] = {}
        for j in enriched_jobs:
            deduped[j["id"]] = j
        items = list(deduped.values())
        ids = list(deduped.keys())

        with self._connect() as conn:
            existing_map: dict[str, tuple[str, str]] = {}
            for i in range(0, len(ids), 400):
                chunk = ids[i : i + 400]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT id, description, salary FROM jobs WHERE id IN ({placeholders})",
                    chunk,
                ).fetchall()
                for r in rows:
                    existing_map[r["id"]] = (r["description"] or "", r["salary"] or "")

            to_insert: list[tuple[Any, ...]] = []
            to_update: list[tuple[Any, ...]] = []

            for j in items:
                blob = j.get("search_blob") or build_search_blob(
                    j["title"], j["company"], j["location"], j["description"], j.get("tags") or []
                )
                chash = j.get("content_hash") or compute_content_hash(j["company"], j["title"])
                cls_meta_json = json.dumps(j.get("classification_meta") or {}, ensure_ascii=False)
                prev = existing_map.get(j["id"])
                if prev is None:
                    to_insert.append(
                        (
                            j["id"],
                            j["title"],
                            j["company"],
                            j["location"],
                            j["region"],
                            j["country"],
                            j["language"],
                            json.dumps(j["modalities"], ensure_ascii=False),
                            j.get("work_mode") or "Remoto",
                            float(j.get("work_mode_confidence", 0.5)),
                            float(j.get("modality_confidence", 0.5)),
                            cls_meta_json,
                            chash,
                            j["source_id"],
                            j["source_name"],
                            j["url"],
                            j["salary"],
                            j["posted_at"],
                            1 if j.get("date_estimated") else 0,
                            j["description"],
                            json.dumps(j["tags"], ensure_ascii=False),
                            blob,
                            j["first_seen_at"],
                            j["updated_at"],
                        )
                    )
                else:
                    prev_desc, prev_sal = prev
                    best_desc = j["description"] if len(j["description"]) > len(prev_desc) else prev_desc
                    best_sal = j["salary"] or prev_sal
                    to_update.append((best_sal, best_desc, blob, chash, j["updated_at"], j["id"]))

            if to_insert:
                conn.executemany(
                    """
                    INSERT INTO jobs (
                        id, title, company, location, region, country, language,
                        modalities_json, work_mode, work_mode_confidence, modality_confidence,
                        classification_meta, content_hash, source_id, source_name, url, salary,
                        posted_at, date_estimated, description, tags_json, search_blob,
                        status, cv_used, notes, followup_date, first_seen_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Nueva', '', '', '', ?, ?)
                    """,
                    to_insert,
                )
                self._rebuild_company_stats_conn(conn)
            if to_update:
                conn.executemany(
                    "UPDATE jobs SET salary = ?, description = ?, search_blob = ?, content_hash = ?, updated_at = ? WHERE id = ?",
                    to_update,
                )

        return (len(to_insert), len(to_update))

    def get_all_jobs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY posted_at DESC, first_seen_at DESC"
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def query_jobs_fast(self, flt: FilterRequest) -> tuple[int, list[dict[str, Any]]]:
        """Empuja los filtros indexados directo a SQLite y aplica etiquetas sobre el índice precalculado."""
        now = dt.datetime.now(dt.timezone.utc)
        where_parts: list[str] = []
        params: list[Any] = []

        hours = WINDOW_HOURS.get(flt.time_window)
        if hours is not None:
            cutoff_iso = to_utc_iso(now - dt.timedelta(hours=hours))
            where_parts.append("posted_at >= ?")
            params.append(cutoff_iso)

        if flt.statuses:
            ph = ",".join("?" for _ in flt.statuses)
            where_parts.append(f"status IN ({ph})")
            params.extend(flt.statuses)

        if flt.sources:
            ph = ",".join("?" for _ in flt.sources)
            where_parts.append(f"source_id IN ({ph})")
            params.extend(flt.sources)

        if flt.language == "ES":
            where_parts.append("language IN ('ES', 'Bilingüe')")
        elif flt.language == "EN":
            where_parts.append("language IN ('EN', 'Bilingüe')")

        if flt.regions and not flt.countries:
            ph = ",".join("?" for _ in flt.regions)
            where_parts.append(f"region IN ({ph})")
            params.extend(flt.regions)

        if flt.work_modes:
            ph = ",".join("?" for _ in flt.work_modes)
            where_parts.append(f"work_mode IN ({ph})")
            params.extend(flt.work_modes)

        cf = CompiledFilter(flt, now_utc=now)

        # En modo excluyente, empujo los términos (y sus aliases técnicos) directo a SQLite en C
        if cf.include_terms and cf.exclusive_tags:
            for ct in cf.include_terms:
                if not ct.part_regexes:
                    or_clauses = " OR ".join("search_blob LIKE ?" for _ in ct.alias_needles)
                    where_parts.append(f"({or_clauses})")
                    params.extend(f"%{a}%" for a in ct.alias_needles)
        elif cf.query_term and not cf.query_term.part_regexes:
            or_clauses = " OR ".join("search_blob LIKE ?" for _ in cf.query_term.alias_needles)
            where_parts.append(f"({or_clauses})")
            params.extend(f"%{a}%" for a in cf.query_term.alias_needles)

        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        sql = f"SELECT * FROM jobs {where_sql} ORDER BY posted_at DESC, first_seen_at DESC"

        with self._connect() as conn:
            total_in_db = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            rows = conn.execute(sql, params).fetchall()
            geo_counts = {
                r["content_hash"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT content_hash, COUNT(*) AS cnt FROM jobs WHERE content_hash != '' GROUP BY content_hash HAVING cnt >= 3"
                ).fetchall()
            }

        matched: list[dict[str, Any]] = []
        has_text_checks = bool(cf.query_term or cf.include_terms or cf.exclude_terms)
        for r in rows:
            if has_text_checks:
                blob = r["search_blob"] or ""
                if not cf.matches_text_only(blob):
                    continue
            chash = r["content_hash"] if "content_hash" in r.keys() else ""
            j = self._row_to_job(r, include_blob=True, geo_spam_count=geo_counts.get(chash or "", 1))
            if cf.matches(j):
                j.pop("search_blob", None)
                matched.append(j)

        # Cuando hay palabras clave activas, subo primero las vacantes donde coinciden en el título/etiquetas
        if cf.include_terms or cf.query_term:
            matched.sort(key=lambda j: (cf.score_relevance(j), j.get("posted_at", "")), reverse=True)
        return (int(total_in_db), matched)

    def reanalyze_all_jobs(self, force_verified: bool = False) -> dict[str, Any]:
        """Reanaliza todas las vacantes guardadas, limpia textos heredados y actualiza estadísticas por empresa."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, company, location, description, salary, tags_json, source_id,
                       work_mode, modalities_json, classification_meta, posted_at, first_seen_at
                FROM jobs
                """
            ).fetchall()

            changed_work_mode = 0
            changed_modality = 0
            cleaned_legacy = 0
            updates = []

            for r in rows:
                try:
                    prev_meta = json.loads(r["classification_meta"] or "{}")
                except Exception:
                    prev_meta = {}
                # Respeto correcciones manuales y ofertas ya verificadas desde su página
                if not force_verified and prev_meta.get("layer") in ("user_feedback", "verified_jsonld"):
                    continue

                title = CDATA_RE.sub(r"\1", r["title"] or "").strip()
                desc = clean_html(r["description"] or "", max_len=2400)
                loc = r["location"] or ""
                src = r["source_id"] or ""

                # Limpio ubicaciones que antes venían fijas como remoto y tarjetas pegadas de InfoEmpleo
                if src == "chiletrabajos" and loc == "Chile (Remoto)":
                    loc = "Chile"
                    cleaned_legacy += 1
                elif src == "berlin_startup" and loc == "Europa (Alemania / Remoto)":
                    loc = "Berlin, Alemania"
                    cleaned_legacy += 1
                elif src == "infoempleo" and desc:
                    import re
                    m_next = re.search(
                        r"\bHace\s+\d+\s+(?:minutos?|horas?|d[ií]as?|semanas?)(?:\s*\(Actualizada\))?\s+(?:Destacada\s+|Nueva\s+)?[A-ZÁÉÍÓÚÑ]",
                        desc,
                    )
                    if m_next:
                        # Corto justo donde termina el texto de esta oferta (después de "Hace X horas")
                        m_cut = re.search(
                            r"\bHace\s+\d+\s+(?:minutos?|horas?|d[ií]as?|semanas?)(?:\s*\(Actualizada\))?",
                            desc,
                        )
                        desc = desc[: m_cut.end()].strip() if m_cut else desc[: m_next.start()].strip()
                        cleaned_legacy += 1

                raw_tags = json.loads(r["tags_json"] or "[]")
                new_tags = extract_auto_tags(title, desc, raw_tags)
                region, country = detect_region_and_country(loc, desc, src)
                prev_reasons = prev_meta.get("reasons") or []
                raw_is_remote = None
                if any("Marcado como remoto por el portal" in str(x) for x in prev_reasons):
                    raw_is_remote = True
                elif any("Marcado como presencial por el portal" in str(x) for x in prev_reasons):
                    raw_is_remote = False
                cls = classify_job(
                    title=title,
                    location=loc,
                    description=desc,
                    source_id=src,
                    salary=r["salary"] or "",
                    raw_is_remote=raw_is_remote,
                )
                chash = compute_content_hash(r["company"], title)
                blob = build_search_blob(title, r["company"], loc, desc, new_tags)

                posted_iso = r["posted_at"]
                first_seen = r["first_seen_at"] or ""
                date_est = 0
                if posted_iso[:16] == first_seen[:16]:
                    alt_dt, alt_est = parse_any_date_with_flag(desc)
                    if not alt_est:
                        posted_iso = to_utc_iso(alt_dt)
                        date_est = 0
                    else:
                        date_est = 1

                if cls.work_mode != (r["work_mode"] or ""):
                    changed_work_mode += 1
                prev_mods = json.loads(r["modalities_json"] or "[]")
                if cls.modalities != prev_mods:
                    changed_modality += 1

                updates.append(
                    (
                        title,
                        loc,
                        region,
                        country,
                        cls.work_mode,
                        cls.work_mode_confidence,
                        json.dumps(cls.modalities, ensure_ascii=False),
                        cls.modality_confidence,
                        json.dumps(cls.to_meta(), ensure_ascii=False),
                        chash,
                        posted_iso,
                        date_est,
                        desc,
                        json.dumps(new_tags, ensure_ascii=False),
                        blob,
                        r["id"],
                    )
                )

            if updates:
                conn.executemany(
                    """
                    UPDATE jobs
                    SET title = ?, location = ?, region = ?, country = ?,
                        work_mode = ?, work_mode_confidence = ?,
                        modalities_json = ?, modality_confidence = ?,
                        classification_meta = ?, content_hash = ?,
                        posted_at = ?, date_estimated = ?,
                        description = ?, tags_json = ?, search_blob = ?
                    WHERE id = ?
                    """,
                    updates,
                )
            self._rebuild_company_stats_conn(conn)

        return {
            "total_processed": len(updates),
            "changed_work_mode": changed_work_mode,
            "changed_modality": changed_modality,
            "cleaned_legacy_locations": cleaned_legacy,
        }

    def apply_verified_job(self, job_id: str, verified_data: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Actualiza la oferta tras revisar directamente su página web."""
        now_iso = to_utc_iso(dt.datetime.now(dt.timezone.utc))
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return None

            new_desc = verified_data.get("description") or row["description"] or ""
            new_loc = verified_data.get("location") or row["location"]
            new_sal = verified_data.get("salary") or row["salary"] or ""
            new_wm = verified_data.get("work_mode") or row["work_mode"]
            new_wm_conf = float(verified_data.get("work_mode_confidence", row["work_mode_confidence"] or 0.5))
            new_mods = verified_data.get("modalities") or json.loads(row["modalities_json"] or "[]")
            new_mod_conf = float(verified_data.get("modality_confidence", row["modality_confidence"] or 0.5))
            new_meta = verified_data.get("classification_meta") or {}

            region, country = detect_region_and_country(new_loc, new_desc, row["source_id"])
            raw_tags = json.loads(row["tags_json"] or "[]")
            new_tags = extract_auto_tags(row["title"], new_desc, raw_tags)
            blob = build_search_blob(row["title"], row["company"], new_loc, new_desc, new_tags)

            posted_iso = row["posted_at"]
            date_est = int(row["date_estimated"] or 0)
            if verified_data.get("posted_at_raw"):
                pdt, pest = parse_any_date_with_flag(verified_data["posted_at_raw"])
                if not pest:
                    posted_iso = to_utc_iso(pdt)
                    date_est = 0

            conn.execute(
                """
                UPDATE jobs
                SET location = ?, region = ?, country = ?, salary = ?, description = ?,
                    work_mode = ?, work_mode_confidence = ?,
                    modalities_json = ?, modality_confidence = ?,
                    classification_meta = ?, posted_at = ?, date_estimated = ?,
                    tags_json = ?, search_blob = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_loc,
                    region,
                    country,
                    new_sal,
                    new_desc,
                    new_wm,
                    new_wm_conf,
                    json.dumps(new_mods, ensure_ascii=False),
                    new_mod_conf,
                    json.dumps(new_meta, ensure_ascii=False),
                    posted_iso,
                    date_est,
                    json.dumps(new_tags, ensure_ascii=False),
                    blob,
                    now_iso,
                    job_id,
                ),
            )
            self._rebuild_company_stats_conn(conn)
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated) if updated else None

    def save_user_feedback(
        self,
        job_id: str,
        field: str,
        correct_value: str,
        reason: str = "",
    ) -> Optional[dict[str, Any]]:
        """Guarda una corrección manual, actualiza la oferta al instante y recalcula las estadísticas por empresa."""
        now_iso = to_utc_iso(dt.datetime.now(dt.timezone.utc))
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                return None

            try:
                meta = json.loads(row["classification_meta"] or "{}")
            except Exception:
                meta = {}
            meta["layer"] = "user_feedback"
            meta["verified"] = True
            meta["contradictions"] = []
            reasons = list(meta.get("reasons") or [])

            old_value = ""
            if field == "work_mode":
                if correct_value not in VALID_WORK_MODES:
                    raise ValueError(f"Modalidad inválida: {correct_value}")
                old_value = row["work_mode"] or ""
                reasons.insert(0, f"Corregido por usuario: {correct_value}")
                meta["reasons"] = reasons[:8]
                conn.execute(
                    """
                    UPDATE jobs
                    SET work_mode = ?, work_mode_confidence = 1.0,
                        classification_meta = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (correct_value, json.dumps(meta, ensure_ascii=False), now_iso, job_id),
                )
            elif field == "modality":
                if correct_value not in VALID_MODALITIES:
                    raise ValueError(f"Horario inválido: {correct_value}")
                prev_mods = json.loads(row["modalities_json"] or "[]")
                old_value = ", ".join(prev_mods)
                # Reemplazo PT/FT conflictivo por la elección del usuario conservando secundarias válidas
                new_mods = [correct_value] + [
                    m for m in prev_mods if m not in ("Part-Time", "Full-Time", correct_value)
                ]
                reasons.insert(0, f"Horario corregido por usuario: {correct_value}")
                meta["reasons"] = reasons[:8]
                conn.execute(
                    """
                    UPDATE jobs
                    SET modalities_json = ?, modality_confidence = 1.0,
                        classification_meta = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(new_mods, ensure_ascii=False), json.dumps(meta, ensure_ascii=False), now_iso, job_id),
                )
            elif field == "spam":
                old_value = row["status"] or ""
                reasons.insert(0, f"Reportado como spam/agencia: {reason or correct_value}")
                meta["reasons"] = reasons[:8]
                meta["spam_flagged"] = True
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'Descartada', classification_meta = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(meta, ensure_ascii=False), now_iso, job_id),
                )
            else:
                raise ValueError(f"Campo de feedback inválido: {field}")

            conn.execute(
                """
                INSERT INTO user_feedback (job_id, field, old_value, correct_value, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job_id, field, old_value, correct_value, reason[:160], now_iso),
            )
            self._rebuild_company_stats_conn(conn)
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(updated) if updated else None

    def get_feedback_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM user_feedback").fetchone()[0])

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def update_tracker(
        self,
        job_id: str,
        status: Optional[str] = None,
        cv_used: Optional[str] = None,
        notes: Optional[str] = None,
        followup_date: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute("SELECT followup_date FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if existing is None:
                return None

            updates: list[str] = []
            params: list[Any] = []

            if status is not None:
                if status not in VALID_STATUSES:
                    raise ValueError(f"Estado inválido: {status}")
                updates.append("status = ?")
                params.append(status)
                # Al guardar o postular, si no tenía fecha de seguimiento pongo la fecha de hoy
                if status in ("Guardada", "Postulada") and followup_date is None and not existing["followup_date"]:
                    followup_date = dt.date.today().isoformat()
            if cv_used is not None:
                updates.append("cv_used = ?")
                params.append(cv_used)
            if notes is not None:
                updates.append("notes = ?")
                params.append(notes)
            if followup_date is not None:
                updates.append("followup_date = ?")
                params.append(followup_date)

            if updates:
                updates.append("updated_at = ?")
                params.append(now_iso)
                params.append(job_id)
                conn.execute(f"UPDATE jobs SET {', '.join(updates)} WHERE id = ?", params)

            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            by_status = {
                r["status"]: r["cnt"]
                for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status").fetchall()
            }
            by_source = {
                r["source_id"]: r["cnt"]
                for r in conn.execute("SELECT source_id, COUNT(*) AS cnt FROM jobs GROUP BY source_id").fetchall()
            }
        return {
            "total": total,
            "by_status": {s: by_status.get(s, 0) for s in VALID_STATUSES},
            "by_source": by_source,
        }

    def save_source_health(
        self,
        source_id: str,
        healthy: bool,
        status_code: Optional[int] = None,
        latency_ms: Optional[int] = None,
        error: str = "",
    ) -> None:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO source_health (source_id, healthy, status_code, latency_ms, error, checked_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    healthy = excluded.healthy,
                    status_code = excluded.status_code,
                    latency_ms = excluded.latency_ms,
                    error = excluded.error,
                    checked_at = excluded.checked_at
                """,
                (source_id, 1 if healthy else 0, status_code, latency_ms, error[:200], now_iso),
            )

    def get_all_source_health(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM source_health").fetchall()
        return {
            r["source_id"]: {
                "healthy": bool(r["healthy"]),
                "status_code": r["status_code"],
                "latency_ms": r["latency_ms"],
                "error": r["error"] or "",
                "checked_at": r["checked_at"] or "",
            }
            for r in rows
        }

    def list_presets(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM presets ORDER BY created_at DESC").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "config": json.loads(r["config_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def save_preset(self, name: str, config: dict[str, Any]) -> dict[str, Any]:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO presets (name, config_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    config_json = excluded.config_json,
                    created_at = excluded.created_at
                """,
                (name.strip(), json.dumps(config, ensure_ascii=False), now_iso),
            )
            row = conn.execute("SELECT * FROM presets WHERE name = ?", (name.strip(),)).fetchone()
        return {
            "id": row["id"],
            "name": row["name"],
            "config": json.loads(row["config_json"]),
            "created_at": row["created_at"],
        }

    def delete_preset(self, preset_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM presets WHERE id = ?", (preset_id,))
            return cur.rowcount > 0

    def create_run(self, sources: list[str]) -> int:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO runs (started_at, sources_json, status) VALUES (?, ?, 'running')",
                (now_iso, json.dumps(sources)),
            )
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, total_raw: int, total_new: int, errors: dict[str, str]) -> None:
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET finished_at = ?, total_raw = ?, total_new = ?, errors_json = ?, status = 'completed'
                WHERE id = ?
                """,
                (now_iso, total_raw, total_new, json.dumps(errors, ensure_ascii=False), run_id),
            )

    def list_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [
            {
                "id": r["id"],
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
                "sources": json.loads(r["sources_json"]),
                "total_raw": r["total_raw"],
                "total_new": r["total_new"],
                "errors": json.loads(r["errors_json"] or "{}"),
                "status": r["status"],
            }
            for r in rows
        ]
