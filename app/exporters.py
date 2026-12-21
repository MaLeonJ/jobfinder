"""Exportadores de resultados a CSV y Markdown (formato listo para Obsidian)."""

from __future__ import annotations

import csv
import datetime as dt
import io
from typing import Any


def export_csv(jobs: list[dict[str, Any]], include_cv: bool = False) -> str:
    """Devuelve el CSV con BOM UTF-8 para que Excel/LibreOffice lean bien las tildes."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    headers = [
        "Estado",
        "Fecha",
        "Titulo",
        "Empresa",
        "Region",
        "Pais",
        "Idioma",
        "Modalidades",
        "Fuente",
        "Salario",
    ]
    if include_cv:
        headers.append("CV_Usado")
    headers.extend(["Seguimiento", "Notas", "URL"])
    writer.writerow(headers)

    for j in jobs:
        row = [
            j.get("status", "Nueva"),
            (j.get("posted_at") or "")[:10],
            j.get("title", ""),
            j.get("company", ""),
            j.get("region", ""),
            j.get("country", ""),
            j.get("language", ""),
            ", ".join(j.get("modalities") or []),
            j.get("source_name", ""),
            j.get("salary", ""),
        ]
        if include_cv:
            row.append(j.get("cv_used", ""))
        row.extend([j.get("followup_date", ""), j.get("notes", ""), j.get("url", "")])
        writer.writerow(row)
    return "\ufeff" + buf.getvalue()


def export_markdown(jobs: list[dict[str, Any]], title: str = "Exportación de Vacantes — JobFinder") -> str:
    """Genera una nota Markdown con frontmatter y tabla compatible con Obsidian."""
    today = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "---",
        f"title: {title}",
        f"date: {dt.datetime.now().strftime('%Y-%m-%d')}",
        "tags:",
        "  - empleo",
        "  - jobfinder",
        "---",
        "",
        f"# {title}",
        "",
        f"> Generado el **{today}** — Total: **{len(jobs)} vacantes**.",
        "",
        "| Estado | Fecha | Puesto | Empresa | Región / País | Modalidad | Idioma | Fuente | Salario | Enlace |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for j in jobs:
        def esc(s: str) -> str:
            return str(s or "").replace("|", "\\|").replace("\n", " ").strip()

        date_s = (j.get("posted_at") or "")[:10]
        mods = ", ".join(j.get("modalities") or [])
        loc = f"{j.get('region', '')} ({j.get('country', '')})"
        url = j.get("url", "")
        link = f"[Abrir]({url})" if url else "-"
        lines.append(
            f"| {esc(j.get('status', 'Nueva'))} | {date_s} | {esc(j.get('title', ''))} "
            f"| {esc(j.get('company', ''))} | {esc(loc)} | {esc(mods)} "
            f"| {esc(j.get('language', ''))} | {esc(j.get('source_name', ''))} "
            f"| {esc(j.get('salary', '') or '-')} | {link} |"
        )
    return "\n".join(lines) + "\n"
