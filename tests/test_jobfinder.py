"""Pruebas de filtros AND/OR/NOT, deduplicación en SQLite, fuentes caídas y exportación."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import Database
from app.exporters import export_csv, export_markdown
from app.filters import enrich_job, matches_filter
from app.main import create_app
from app.models import FilterRequest, JobIn
from app.seed import load_demo_jobs


def _sample_jobs() -> list[dict]:
    now = dt.datetime.now(dt.timezone.utc)
    raws = [
        JobIn(
            title="Ejecutivo de Ventas Online — Media Jornada",
            company="Comercial Sur",
            location="Chile (Remoto)",
            source_id="computrabajo",
            source_name="Computrabajo (Chile)",
            url="https://example.com/1",
            posted_at=(now - dt.timedelta(hours=10)).isoformat(),
            job_type_raw="media jornada",
            description="Puesto de ventas online 100% remoto con horario flexible.",
        ),
        JobIn(
            title="Asesor de Ventas Presencial",
            company="Tienda Local",
            location="España (Madrid)",
            source_id="adzuna_es",
            source_name="Adzuna España",
            url="https://example.com/2",
            posted_at=(now - dt.timedelta(hours=36)).isoformat(),
            job_type_raw="full-time",
            description="Ventas corporativas presenciales en oficina.",
        ),
        JobIn(
            title="Junior Python Developer (Weekend & Flexible)",
            company="Acme Global",
            location="Worldwide",
            source_id="remotive",
            source_name="Remotive",
            url="https://example.com/3",
            posted_at=(now - dt.timedelta(hours=60)).isoformat(),
            job_type_raw="weekend contract",
            description="Python developer building automation scripts and REST APIs. Online async work.",
        ),
        JobIn(
            title="Senior Data Engineer",
            company="NorthCorp",
            location="United States (Remote)",
            source_id="himalayas",
            source_name="Himalayas",
            url="https://example.com/4",
            posted_at=(now - dt.timedelta(days=5)).isoformat(),
            job_type_raw="full-time",
            description="Big data pipelines in USA.",
        ),
    ]
    return [enrich_job(r) for r in raws]


def test_exclusive_and_vs_inclusive_or_tags():
    jobs = _sample_jobs()

    # Con la checkbox excluyente activa (AND), solo debe pasar la que tenga "ventas" Y "online"
    flt_and = FilterRequest(
        time_window="7d",
        include_tags=["ventas", "online"],
        exclusive_tags=True,
    )
    matched_and = [j["url"] for j in jobs if matches_filter(j, flt_and)]
    assert matched_and == ["https://example.com/1"]

    # Sin la checkbox (OR), pasan las que tengan cualquiera de las dos
    flt_or = FilterRequest(
        time_window="7d",
        include_tags=["ventas", "online"],
        exclusive_tags=False,
    )
    matched_or = [j["url"] for j in jobs if matches_filter(j, flt_or)]
    assert set(matched_or) == {
        "https://example.com/1",
        "https://example.com/2",
        "https://example.com/3",
    }


def test_multiword_tag_and_exclude_not():
    jobs = _sample_jobs()
    flt = FilterRequest(
        time_window="7d",
        include_tags=["python developer"],
        exclusive_tags=True,
    )
    assert [j["url"] for j in jobs if matches_filter(j, flt)] == ["https://example.com/3"]

    flt_not = FilterRequest(
        time_window="7d",
        include_tags=["ventas"],
        exclude_tags=["presencial"],
    )
    assert [j["url"] for j in jobs if matches_filter(j, flt_not)] == ["https://example.com/1"]

    # Compruebo límites de palabra para que "java" no matchee "javascript" ni "qa" matchee "square"
    js_job = enrich_job(
        JobIn(
            title="Senior JavaScript Frontend Engineer",
            company="Square Inc",
            location="Worldwide",
            source_id="remotive",
            source_name="Remotive",
            url="https://example.com/js",
            description="React, TypeScript and JavaScript development.",
        )
    )
    assert not matches_filter(js_job, FilterRequest(time_window="7d", include_tags=["java"]))
    assert not matches_filter(js_job, FilterRequest(time_window="7d", include_tags=["qa"]))
    assert matches_filter(js_job, FilterRequest(time_window="7d", include_tags=["javascript"]))


def test_time_windows_modalities_regions_and_languages():
    jobs = _sample_jobs()

    assert len([j for j in jobs if matches_filter(j, FilterRequest(time_window="24h"))]) == 1
    assert len([j for j in jobs if matches_filter(j, FilterRequest(time_window="48h"))]) == 2
    assert len([j for j in jobs if matches_filter(j, FilterRequest(time_window="72h"))]) == 3
    assert len([j for j in jobs if matches_filter(j, FilterRequest(time_window="7d"))]) == 4

    wk = [j for j in jobs if matches_filter(j, FilterRequest(time_window="7d", modalities=["Fin de semana"]))]
    assert len(wk) == 1 and wk[0]["url"] == "https://example.com/3"

    wl = [j for j in jobs if matches_filter(j, FilterRequest(time_window="7d", regions=["Worldwide", "LATAM"]))]
    assert {j["url"] for j in wl} == {"https://example.com/1", "https://example.com/3"}

    es = [j for j in jobs if matches_filter(j, FilterRequest(time_window="7d", language="ES"))]
    assert {j["url"] for j in es} == {"https://example.com/1", "https://example.com/2"}

    # Verifico que las fechas corruptas tipo salario ("8500 EUR") nunca produzcan el año 8500
    bad_date_job = enrich_job(
        JobIn(
            title="Soporte Remoto",
            company="Test ES",
            location="España",
            source_id="adzuna_es",
            source_name="Adzuna España",
            url="https://example.com/bad-date",
            posted_at="Soporte remoto salario 8500 EUR media jornada teletrabajo",
            description="Soporte remoto salario 8500 EUR",
        )
    )
    assert bad_date_job["posted_at"].startswith("202")
    assert bad_date_job["posted_at"].endswith("Z")
    assert bad_date_job["date_estimated"] is True

    # Verifico fechas escritas con meses en español (ej. Chiletrabajos: "15 de Diciembre de 2026")
    es_date_job = enrich_job(
        JobIn(
            title="Analista de Calidad",
            company="Empresa CL",
            location="Chile",
            source_id="chiletrabajos",
            source_name="Chiletrabajos",
            url="https://example.com/es-date",
            posted_at="15 de Diciembre de 2026",
            description="Analista de calidad en Santiago, 15 de Diciembre de 2026.",
        )
    )
    assert es_date_job["posted_at"] == "2026-12-15T00:00:00Z"
    assert es_date_job["date_estimated"] is False

    # Invariante matemática: todo lo que sale en 24h TIENE que salir también en 48h, 72h y 7d
    u24 = {j["url"] for j in jobs if matches_filter(j, FilterRequest(time_window="24h"))}
    u48 = {j["url"] for j in jobs if matches_filter(j, FilterRequest(time_window="48h"))}
    u72 = {j["url"] for j in jobs if matches_filter(j, FilterRequest(time_window="72h"))}
    u7d = {j["url"] for j in jobs if matches_filter(j, FilterRequest(time_window="7d"))}
    assert u24 <= u48 <= u72 <= u7d


def test_work_mode_detection_from_description():
    # Aunque el título y la ubicación NO digan "remoto", debe detectarlo leyendo la descripción
    j_remote = enrich_job(
        JobIn(
            title="Soporte Técnico Nivel 1",
            company="Tech Iberia",
            location="Madrid, España",
            source_id="infoempleo",
            source_name="InfoEmpleo",
            url="https://example.com/wm-remote",
            description="Ofrecemos modalidad 100% teletrabajo desde casa con equipo incluido.",
        )
    )
    j_hybrid = enrich_job(
        JobIn(
            title="Analista de Datos",
            company="Finanzas Sur",
            location="Santiago, Chile",
            source_id="chiletrabajos",
            source_name="Chiletrabajos",
            url="https://example.com/wm-hybrid",
            description="Esquema híbrido con 2 días en oficina y 3 en casa.",
        )
    )
    j_onsite = enrich_job(
        JobIn(
            title="Operador de Sistemas",
            company="Banco Local",
            location="Caracas, Venezuela",
            source_id="computrabajo",
            source_name="Computrabajo",
            url="https://example.com/wm-onsite",
            description="Trabajo presencial en sede principal de lunes a viernes.",
        )
    )
    assert j_remote["work_mode"] == "Remoto"
    assert j_hybrid["work_mode"] == "Híbrido"
    assert j_onsite["work_mode"] == "En sitio"

    pool = [j_remote, j_hybrid, j_onsite]
    assert [j["url"] for j in pool if matches_filter(j, FilterRequest(time_window="7d", work_modes=["Remoto"]))] == ["https://example.com/wm-remote"]
    assert [j["url"] for j in pool if matches_filter(j, FilterRequest(time_window="7d", work_modes=["Híbrido"]))] == ["https://example.com/wm-hybrid"]
    assert [j["url"] for j in pool if matches_filter(j, FilterRequest(time_window="7d", work_modes=["En sitio"]))] == ["https://example.com/wm-onsite"]


def test_tech_symbols_aliases_ranking_and_us_subregions():
    from app.filters import filter_jobs_batch

    j_cs = enrich_job(
        JobIn(
            title="Senior C# / .NET Backend Developer",
            company="FinTech US",
            location="San Francisco, CA, USA",
            source_id="linkedin",
            source_name="LinkedIn",
            url="https://example.com/csharp",
            description="Build microservices in C# and ASP.NET Core.",
        )
    )
    j_cs_alias = enrich_job(
        JobIn(
            title="Backend Software Engineer",
            company="East Corp",
            location="New York, NY",
            source_id="linkedin",
            source_name="LinkedIn",
            url="https://example.com/csharp-desc",
            description="Experience with CSharp and SQL Server required.",
        )
    )
    j_cpp = enrich_job(
        JobIn(
            title="C++ Systems Engineer",
            company="Robotics Lab",
            location="Austin, TX",
            source_id="linkedin",
            source_name="LinkedIn",
            url="https://example.com/cpp",
            description="Low-latency C++ and Linux programming.",
        )
    )
    j_c_only = enrich_job(
        JobIn(
            title="Embedded C Firmware Engineer",
            company="ChipCo",
            location="Boston, MA",
            source_id="linkedin",
            source_name="LinkedIn",
            url="https://example.com/c-only",
            description="Firmware development in ANSI C for microcontrollers.",
        )
    )

    assert "C#" in j_cs["tags"] and ".NET" in j_cs["tags"]
    assert "C++" in j_cpp["tags"] and "Linux" in j_cpp["tags"]

    pool = [j_cs_alias, j_cpp, j_c_only, j_cs]

    # Buscar C# encuentra ambos de C# (y pone primero el que lo tiene en el título), sin mezclar C++ ni C
    res_cs = filter_jobs_batch(pool, FilterRequest(time_window="7d", include_tags=["c#"]))
    assert [j["url"] for j in res_cs] == ["https://example.com/csharp", "https://example.com/csharp-desc"]

    # Buscar C++ solo devuelve C++ (incluso buscando su alias "cpp")
    res_cpp = filter_jobs_batch(pool, FilterRequest(time_window="7d", include_tags=["cpp"]))
    assert [j["url"] for j in res_cpp] == ["https://example.com/cpp"]

    # Buscar "c" no se confunde con C++ ni con C#
    res_c = filter_jobs_batch(pool, FilterRequest(time_window="7d", include_tags=["c"]))
    assert [j["url"] for j in res_c] == ["https://example.com/c-only"]

    # Sub-región de Estados Unidos: California vs Este (East Coast) vs Texas
    res_ca = filter_jobs_batch(
        pool,
        FilterRequest(time_window="7d", countries=["Estados Unidos"], us_subregions=["California"]),
    )
    assert [j["url"] for j in res_ca] == ["https://example.com/csharp"]

    res_east = filter_jobs_batch(
        pool,
        FilterRequest(time_window="7d", countries=["Estados Unidos"], us_subregions=["Este (East Coast)"]),
    )
    assert {j["url"] for j in res_east} == {"https://example.com/csharp-desc", "https://example.com/c-only"}


def test_db_deduplication_preserves_tracker(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    jobs = _sample_jobs()
    ins1, upd1 = db.upsert_jobs(jobs)
    assert ins1 == 4 and upd1 == 0

    # Al guardar sin fecha explícita debe asignar automáticamente la fecha de hoy
    jid0 = jobs[0]["id"]
    saved_auto = db.update_tracker(jid0, status="Guardada", notes="Interesante")
    assert saved_auto is not None
    assert saved_auto["followup_date"] == dt.date.today().isoformat()

    jid = jobs[1]["id"]
    db.update_tracker(jid, status="Postulada", cv_used="CV_Backend", notes="Enviada", followup_date="2026-12-24")

    # Al volver a guardar las mismas vacantes, el estado y las notas del tracker deben quedar intactos
    ins2, upd2 = db.upsert_jobs(jobs)
    assert ins2 == 0 and upd2 == 4
    saved = db.get_job(jid)
    assert saved is not None
    assert saved["status"] == "Postulada"
    assert saved["cv_used"] == "CV_Backend"
    assert saved["notes"] == "Enviada"
    assert saved["followup_date"] == "2026-12-24"


def test_api_endpoints_health_and_exporters(tmp_path: Path):
    app = create_app(tmp_path / "api.db")
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    sources_res = client.get("/api/sources").json()
    assert len(sources_res["sources"]) >= 25

    # Simulo una fuente caída y confirmo que el endpoint de búsqueda no deja correrla
    app.state.db.save_source_health("remotive", healthy=False, status_code=503, error="Service Unavailable")
    src_after = {s["id"]: s for s in client.get("/api/sources").json()["sources"]}
    assert src_after["remotive"]["healthy"] is False
    assert "503" in str(src_after["remotive"]["status_code"])

    bad_run = client.post("/api/search/run", json={"sources": ["remotive"]})
    assert bad_run.status_code == 400

    load_demo_jobs(app.state.db)
    q = client.post(
        "/api/jobs/query",
        json={"time_window": "7d", "include_tags": ["ventas", "online"], "exclusive_tags": True},
    )
    assert q.status_code == 200
    assert q.json()["matched"] == 1

    csv_text = export_csv(q.json()["jobs"])
    md_text = export_markdown(q.json()["jobs"])
    assert "Ventas Online" in csv_text
    assert "| Estado | Fecha |" in md_text


def test_compute_job_id_preserves_identity_query_params():
    from app.filters import compute_job_id

    # Indeed (?jk=), Glassdoor (?jl=) y Hacker News (?id=) deben generar IDs distintos por oferta
    assert compute_job_id("https://www.indeed.com/viewjob?jk=aaa111", "Dev", "A") != compute_job_id(
        "https://www.indeed.com/viewjob?jk=bbb222", "Dev", "B"
    )
    # Parámetros de tracking se siguen ignorando sin duplicar la misma vacante
    assert compute_job_id(
        "https://www.indeed.com/viewjob?jk=aaa111&utm_source=email&vjs=3", "Dev", "A"
    ) == compute_job_id("https://www.indeed.com/viewjob?jk=aaa111", "Dev", "A")

    assert compute_job_id("https://www.glassdoor.com/job-listing/j?jl=1001", "Dev", "A") != compute_job_id(
        "https://www.glassdoor.com/job-listing/j?jl=1002", "Dev", "B"
    )
    assert compute_job_id("https://news.ycombinator.com/item?id=50841946", "Dev", "A") != compute_job_id(
        "https://news.ycombinator.com/item?id=50737649", "Dev", "B"
    )

    # Compatibilidad con URLs existentes donde el ID ya está en el path
    assert compute_job_id(
        "https://boards.greenhouse.io/cloudflare/jobs/6557318?gh_jid=6557318", "Dev", "CF"
    ) == compute_job_id("https://boards.greenhouse.io/cloudflare/jobs/6557318", "Dev", "CF")
    assert compute_job_id(
        "https://weworkremotely.com/remote-jobs/test-role?utm_source=rss", "Dev", "WWR"
    ) == compute_job_id("https://weworkremotely.com/remote-jobs/test-role", "Dev", "WWR")
    # Greenhouse embebido sin ID en el path sí distingue por ?gh_jid=
    assert compute_job_id("https://acme.com/careers?gh_jid=111", "Dev", "Acme") != compute_job_id(
        "https://acme.com/careers?gh_jid=222", "Dev", "Acme"
    )
