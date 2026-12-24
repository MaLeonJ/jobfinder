"""Pruebas del clasificador de modalidad y horario: negaciones, frases engañosas, JSON-LD y correcciones."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.classifier.jsonld import extract_jsonld_from_html
from app.db import Database
from app.filters import enrich_job
from app.main import create_app
from app.models import JobIn


def test_remote_negations_and_clause_boundaries():
    j_not_rem_en = enrich_job(
        JobIn(
            title="Software Engineer",
            company="OfficeCorp",
            location="Austin, TX",
            source_id="linkedin",
            source_name="LinkedIn",
            url="https://example.com/neg-en",
            description="This is not a remote position. Work from our Austin headquarters.",
        )
    )
    assert j_not_rem_en["work_mode"] == "En sitio"

    j_not_rem_es = enrich_job(
        JobIn(
            title="Analista de Operaciones",
            company="Empresa Local",
            location="Santiago, Chile",
            source_id="chiletrabajos",
            source_name="Chiletrabajos",
            url="https://example.com/neg-es",
            description="Modalidad presencial en sede. No es teletrabajo ni remoto.",
        )
    )
    assert j_not_rem_es["work_mode"] == "En sitio"

    # "no requiere experiencia" antes de la coma no debe negar "100% remoto"
    j_clause_safe = enrich_job(
        JobIn(
            title="Asistente Virtual",
            company="GlobalHelp",
            location="LATAM",
            source_id="computrabajo",
            source_name="Computrabajo",
            url="https://example.com/clause-safe",
            description="No requiere experiencia previa, 100% remoto desde casa.",
        )
    )
    assert j_clause_safe["work_mode"] == "Remoto"
    assert j_clause_safe["work_mode_confidence"] >= 0.80


def test_misleading_remote_phrases_and_hybrid_combinations():
    # "Robot Remote Operator" es el nombre del cargo, no trabajo desde casa
    j_robot = enrich_job(
        JobIn(
            title="Working Student Robot Remote Operator",
            company="RoboLab",
            location="Munich",
            source_id="arbeitnow",
            source_name="Arbeitnow",
            url="https://example.com/robot",
            description="Monitor and operate robotic systems from our Munich lab. On-site shifts.",
            raw_is_remote=False,
        )
    )
    assert j_robot["work_mode"] == "En sitio"

    # Orden invertido: "on-site 3 days" en Amsterdam office -> Híbrido
    j_hybrid = enrich_job(
        JobIn(
            title="IT Administrator",
            company="Stream",
            location="Amsterdam office",
            source_id="arbeitnow",
            source_name="Arbeitnow",
            url="https://example.com/stream-hybrid",
            description="IT Administrator (part-time, on-site 3 days) working from our Amsterdam office.",
        )
    )
    assert j_hybrid["work_mode"] == "Híbrido"
    assert "Part-Time" in j_hybrid["modalities"]

    # "Remote Support Engineer - Hybrid" y "Presencial y teletrabajo" -> Híbrido sin alerta
    j_rse = enrich_job(
        JobIn(
            title="Remote Support Engineer - Hybrid",
            company="Concentrix",
            location="Barcelona",
            source_id="adzuna_es",
            source_name="Adzuna España",
            url="https://example.com/rse-hybrid",
            description="As a Remote Support Engineer based on-site in Barcelona under a hybrid model.",
        )
    )
    assert j_rse["work_mode"] == "Híbrido"
    assert j_rse["classification_meta"]["contradictions"] == []

    j_pres_tele = enrich_job(
        JobIn(
            title="Agentes telefónicos Modalidad presencial y teletrabajo",
            company="GrupoExpro",
            location="Santiago, Chile",
            source_id="computrabajo",
            source_name="Computrabajo",
            url="https://example.com/pres-tele",
            description="Modalidad presencial y teletrabajo en Las Condes.",
        )
    )
    assert j_pres_tele["work_mode"] == "Híbrido"
    assert j_pres_tele["classification_meta"]["contradictions"] == []

    # Disclaimer "remote and hybrid work is not guaranteed" + is_remote=False -> En sitio (no Híbrido)
    j_not_guaranteed = enrich_job(
        JobIn(
            title="Part-time Chemical Engineering Research Assistant",
            company="Penn State University",
            location="University Park, PA, USA",
            source_id="indeed",
            source_name="Indeed",
            url="https://www.indeed.com/viewjob?jk=pennstate123",
            description=(
                "**APPLICATION INSTRUCTIONS:** " + ("=" * 400) + " "
                "**Approval of remote and hybrid work is not guaranteed regardless of work location.** "
                + ("x " * 700)
                + "Job duties will be to help make newly developed software available in Python."
            ),
            tags=["Indeed", "United States"],
            raw_is_remote=False,
        )
    )
    assert j_not_guaranteed["work_mode"] == "En sitio"
    assert "Python" in j_not_guaranteed["tags"]
    assert "United States" not in j_not_guaranteed["tags"]
    assert "====" not in j_not_guaranteed["description"]
    assert "**" not in j_not_guaranteed["description"]

    # Retiros anuales presenciales no convierten un puesto 100% remoto en presencial
    j_retreat = enrich_job(
        JobIn(
            title="Backend Engineer (Remote)",
            company="DistCorp",
            location="Worldwide",
            source_id="remotive",
            source_name="Remotive",
            url="https://example.com/retreat",
            description="Fully remote team. We meet once a year for an annual in-person retreat.",
        )
    )
    assert j_retreat["work_mode"] == "Remoto"
    assert j_retreat["classification_meta"]["contradictions"] == []


def test_part_time_and_full_time_edge_cases():
    # 24/7, 24 hours, 30 hours of PTO no deben disparar Part-Time
    j_24h = enrich_job(
        JobIn(
            title="Customer Support Engineer",
            company="CloudOps",
            location="Remote",
            source_id="remotive",
            source_name="Remotive",
            url="https://example.com/24h-fp",
            job_type_raw="full_time",
            salary="$95,000 USD/year",
            description=(
                "Full-time role. Respond to tickets within 24 hours. "
                "24/7 incident rotation. Benefits: 401(k), health insurance, paid time off (30 hours of PTO)."
            ),
        )
    )
    assert j_24h["modalities"] == ["Full-Time"]
    assert j_24h["classification_meta"]["contradictions"] == []

    # Sueldos altos en moneda local (CLP) no deben forzar Full-Time
    j_clp_pt = enrich_job(
        JobIn(
            title="Ejecutivo de Soporte Medio Tiempo",
            company="Servicios CL",
            location="Santiago, Chile",
            source_id="chiletrabajos",
            source_name="Chiletrabajos",
            url="https://example.com/clp-pt",
            salary="450.000 CLP/mes",
            description="Jornada parcial de 20 horas semanales, turno de tarde.",
        )
    )
    assert j_clp_pt["modalities"] == ["Part-Time"]
    assert j_clp_pt["classification_meta"]["contradictions"] == []

    # Periodo inicial "start out Part-Time" o descarte condicional "if you need part-time... not the right fit"
    j_ramp = enrich_job(
        JobIn(
            title="Operations Coordinator (Remote)",
            company="Norbeck",
            location="USA",
            source_id="weworkremotely",
            source_name="We Work Remotely",
            url="https://example.com/ramp",
            description="Schedule: Full-Time, Monday - Friday, 8:30 AM - 5:00 PM EST. Note: Will start out Part-Time to determine suitability.",
        )
    )
    assert "Full-Time" in j_ramp["modalities"]
    assert "Part-Time" not in j_ramp["modalities"]
    assert j_ramp["classification_meta"]["contradictions"] == []

    j_reject_pt = enrich_job(
        JobIn(
            title="Wealth Coach",
            company="Tardus",
            location="Remote",
            source_id="himalayas",
            source_name="Himalayas",
            url="https://example.com/reject-pt",
            description="Full Time | 1099. If you need a base salary, part-time hours, or leads handed to you, this is not the right fit.",
        )
    )
    assert "Full-Time" in j_reject_pt["modalities"]
    assert "Part-Time" not in j_reject_pt["modalities"]
    assert j_reject_pt["classification_meta"]["contradictions"] == []

    # Fracción de jornada ("50% of full-time workload") y salario pro-rata ("op basis van fulltime") -> Part-Time
    j_frac = enrich_job(
        JobIn(
            title="Data Engineering Tech Lead - freelance",
            company="TechB2B",
            location="Poland",
            source_id="jobicy",
            source_name="Jobicy",
            url="https://example.com/frac-pt",
            description="Part-time engagement. Work up to 50% of full-time workload depending on project needs.",
        )
    )
    assert "Part-Time" in j_frac["modalities"]
    assert "Full-Time" not in j_frac["modalities"]
    assert j_frac["classification_meta"]["contradictions"] == []

    j_dutch = enrich_job(
        JobIn(
            title="KAM Coördinator",
            company="Maas Jacobs",
            location="Nederland",
            source_id="arbeitnow",
            source_name="Arbeitnow",
            url="https://example.com/dutch-pt",
            description="Dienstverband: Parttime (24 tot 32 uur per week). Salaris: € 3.500,- (op basis van fulltime).",
        )
    )
    assert j_dutch["modalities"] == ["Part-Time"]
    assert j_dutch["classification_meta"]["contradictions"] == []

    # Futuro hipotético ("may grow into a full-time position") -> Part-Time sin alerta
    j_future = enrich_job(
        JobIn(
            title="Food Blogger / Ghost Writer (Flex-Time) (Remote/USA)",
            company="Motu Novu",
            location="Remote",
            source_id="himalayas",
            source_name="Himalayas",
            url="https://example.com/future-ft",
            description="Schedule: Flex-Time (5-15 hours/week). The role is flex-time and may grow into a full-time position.",
        )
    )
    assert "Part-Time" in j_future["modalities"]
    assert "Full-Time" not in j_future["modalities"]
    assert j_future["classification_meta"]["contradictions"] == []

    # Duales explícitas (coma o español "part time y full time") -> conserva ambas sin alerta
    for idx, text in enumerate(
        (
            "This role can be Full Time, Part Time, or LTLB.",
            "Buscamos vendedor/a part time y full time para tienda.",
            "FT/PT Remote AI Evaluator.",
        )
    ):
        j_dual = enrich_job(
            JobIn(
                title=f"Dual Role {idx}",
                company="DualCo",
                location="Worldwide",
                source_id="himalayas",
                source_name="Himalayas",
                url=f"https://example.com/dual-{idx}",
                description=text,
            )
        )
        assert "Part-Time" in j_dual["modalities"] and "Full-Time" in j_dual["modalities"]
        assert j_dual["classification_meta"]["contradictions"] == []


def test_jsonld_extraction_handles_graph_telecommute_and_malformed():
    html_remote = """
    <html><head>
      <script type="application/ld+json">{broken json</script>
      <script type="application/ld+json">
      {
        "@context": "https://schema.org",
        "@graph": [
          {"@type": "Organization", "name": "Acme"},
          {
            "@type": "JobPosting",
            "title": "Python Support Specialist",
            "jobLocationType": "TELECOMMUTE",
            "employmentType": ["PART_TIME", "CONTRACTOR"],
            "applicantLocationRequirements": {"@type": "Country", "name": "Worldwide"},
            "datePosted": "2026-12-20",
            "baseSalary": {"currency": "USD", "value": {"minValue": 25, "maxValue": 35, "unitText": "HOUR"}}
          }
        ]
      }
      </script>
    </head><body></body></html>
    """
    parsed = extract_jsonld_from_html(html_remote)
    assert parsed["found"] is True
    assert parsed["work_mode"] == "Remoto"
    assert parsed["employment_types"] == ["Part-Time", "Contrato"]
    assert "25-35 USD/hour" in parsed["salary"]

    j = enrich_job(
        JobIn(
            title="Python Support Specialist",
            company="Acme",
            location="Global",
            source_id="indeed",
            source_name="Indeed",
            url="https://example.com/jsonld-1",
            description="Support customers.",
            jsonld_meta=parsed,
        )
    )
    assert j["work_mode"] == "Remoto"
    assert j["work_mode_confidence"] >= 0.95
    assert "Part-Time" in j["modalities"]
    assert j["classification_meta"]["verified"] is True


def test_cdata_cleanup_hide_low_conf_duplicates_feedback_and_reanalyze(tmp_path: Path):
    app = create_app(tmp_path / "test_cls.db")
    db: Database = app.state.db
    client = TestClient(app)

    # Limpieza de CDATA y conteo de ofertas repetidas de la misma empresa
    jobs = [
        enrich_job(
            JobIn(
                title="<![CDATA[Sales Rep (Madrid)]]>",
                company="Agency LLC",
                location="Madrid",
                source_id="indeed",
                source_name="Indeed",
                url=f"https://example.com/dup-{i}",
                description="Great sales opportunity.",
            )
        )
        for i in range(3)
    ]
    # Oferta realmente contradictoria: título dice Remote pero el texto lo niega
    contradict = enrich_job(
        JobIn(
            title="Remote Account Manager",
            company="MixedCo",
            location="Miami, FL",
            source_id="linkedin",
            source_name="LinkedIn",
            url="https://example.com/contradict",
            description="This is not a remote role. Must relocate to Miami, on-site parking and badge access required.",
        )
    )
    assert jobs[0]["title"] == "Sales Rep (Madrid)"
    assert contradict["classification_meta"]["contradictions"]

    db.upsert_jobs(jobs + [contradict])

    res_all = client.post("/api/jobs/query", json={"time_window": "all"}).json()
    dup_item = next(x for x in res_all["jobs"] if x["url"] == "https://example.com/dup-0")
    assert dup_item["geo_spam_count"] == 3

    res_clean = client.post(
        "/api/jobs/query",
        json={"time_window": "all", "hide_low_confidence": True},
    ).json()
    assert all(x["url"] != "https://example.com/contradict" for x in res_clean["jobs"])

    # Corrección manual desde la UI y persistencia al reanalizar
    cid = contradict["id"]
    fb = client.post(
        f"/api/jobs/{cid}/feedback",
        json={"field": "work_mode", "correct_value": "En sitio", "reason": "Manual"},
    )
    assert fb.status_code == 200
    assert fb.json()["job"]["work_mode"] == "En sitio"
    assert fb.json()["job"]["work_mode_confidence"] == 1.0

    re_res = client.post("/api/reanalyze")
    assert re_res.status_code == 200
    after = db.get_job(cid)
    assert after is not None
    assert after["work_mode"] == "En sitio"
    assert after["classification_meta"]["layer"] == "user_feedback"
