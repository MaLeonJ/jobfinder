"""Datos de ejemplo para probar filtros y el tracker sin tener que scrapear primero."""

from __future__ import annotations

import datetime as dt

from app.db import Database
from app.filters import enrich_job
from app.models import JobIn


def load_demo_jobs(db: Database) -> int:
    now = dt.datetime.now(dt.timezone.utc)
    samples = [
        JobIn(
            title="Junior Python Automation Developer (Part-Time)",
            company="Northstar Labs (Demo)",
            location="Worldwide (Remote)",
            source_id="remotive",
            source_name="Remotive",
            url="https://example.com/demo/python-automation-pt",
            posted_at=(now - dt.timedelta(hours=6)).isoformat(),
            salary="$18-$24/hr",
            job_type_raw="part-time flexible",
            description="Build internal Python scripts, Telegram bots, REST API integrations, and SQLite/PostgreSQL ETL pipelines. Async-friendly 15-20 hrs/week.",
            tags=["Python", "Automation", "SQL", "Demo"],
        ),
        JobIn(
            title="Ejecutivo de Ventas Online — Media Jornada Remoto",
            company="Comercial Andina (Demo)",
            location="Chile / LATAM (Remoto)",
            source_id="computrabajo",
            source_name="Computrabajo (Chile)",
            url="https://example.com/demo/ventas-online-cl",
            posted_at=(now - dt.timedelta(hours=14)).isoformat(),
            salary="$550 USD/mes",
            job_type_raw="media jornada",
            description="Buscamos especialista en ventas online con atención por chat y WhatsApp. Modalidad 100% teletrabajo, horario flexible de media jornada.",
            tags=["Ventas", "Online", "Remoto", "Demo"],
        ),
        JobIn(
            title="Ejecutivo de Ventas Telefónicas Presencial",
            company="Grupo Centro (Demo)",
            location="España (Madrid)",
            source_id="adzuna_es",
            source_name="Adzuna España",
            url="https://example.com/demo/ventas-es",
            posted_at=(now - dt.timedelta(hours=20)).isoformat(),
            salary="1.100 EUR/mes",
            job_type_raw="jornada completa",
            description="Puesto de ventas B2B con cartera de clientes en España. Contrato indefinido.",
            tags=["Ventas", "España", "Demo"],
        ),
        JobIn(
            title="Weekend Technical Support & QA Specialist (Bilingual ES/EN)",
            company="CloudDesk Ops (Demo)",
            location="LATAM / North America (Remote)",
            source_id="himalayas",
            source_name="Himalayas",
            url="https://example.com/demo/weekend-support-qa",
            posted_at=(now - dt.timedelta(hours=30)).isoformat(),
            salary="$16/hr",
            job_type_raw="weekend part-time",
            description="Provide Saturday and Sunday ticket support, reproduce bugs in web apps, and document QA test cases in English and Spanish.",
            tags=["Support", "QA", "Weekend", "Bilingual", "Demo"],
        ),
        JobIn(
            title="AI Code Evaluator — Python & SQL (Flexible Contract)",
            company="Alignment Studio (Demo)",
            location="Worldwide",
            source_id="weworkremotely",
            source_name="We Work Remotely",
            url="https://example.com/demo/ai-code-evaluator",
            posted_at=(now - dt.timedelta(hours=52)).isoformat(),
            salary="$25-$35/hr",
            job_type_raw="contract flexible",
            description="Evaluate LLM-generated Python and SQL solutions. Flexible async schedule, work at your own pace from anywhere.",
            tags=["Python", "SQL", "AI", "Contract", "Demo"],
        ),
        JobIn(
            title="Soporte WordPress y Mantenimiento Web Junior",
            company="Agencia Iberia Digital (Demo)",
            location="España (Teletrabajo)",
            source_id="getonboard",
            source_name="Get on Board",
            url="https://example.com/demo/wordpress-junior-es",
            posted_at=(now - dt.timedelta(days=4)).isoformat(),
            salary="900-1.100 EUR/mes",
            job_type_raw="part-time",
            description="Mantenimiento de sitios WordPress, resolución de tickets HTML/CSS/PHP y soporte técnico a clientes en español e inglés.",
            tags=["WordPress", "PHP", "Soporte", "Demo"],
        ),
    ]
    enriched = [enrich_job(s) for s in samples]
    inserted, _ = db.upsert_jobs(enriched)
    return inserted
