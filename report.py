"""Génération du rapport HTML. Chart.js inclus en local (téléchargé une fois)."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES_DIR = Path(__file__).parent.parent / "report" / "templates"
ASSETS_DIR = Path(__file__).parent.parent / "report" / "assets"


def render_report(
    out_dir: Path,
    config_summary: dict[str, Any],
    sonar_measures: dict[str, Any],
    sonar_issues_count: int,
    file_risks_top: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    stats: dict[str, Any],
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "assets").mkdir(exist_ok=True)

    # Copie des assets locaux (Chart.js)
    chart_js = ASSETS_DIR / "chart.min.js"
    if chart_js.exists():
        (out_dir / "assets" / "chart.min.js").write_bytes(chart_js.read_bytes())

    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html"]),
    )

    by_severity = Counter(f["severite"] for f in findings)
    by_rule = Counter(f["regle"] for f in findings).most_common(10)
    by_file = Counter(f["fichier"] for f in findings).most_common(10)

    html = env.get_template("report.html.j2").render(
        generated_at=datetime.now(timezone.utc).isoformat(),
        config=config_summary,
        sonar_measures=sonar_measures,
        sonar_issues_count=sonar_issues_count,
        file_risks=file_risks_top,
        findings=findings,
        stats=stats,
        charts={
            "by_severity": json.dumps(dict(by_severity)),
            "by_rule": json.dumps(by_rule),
            "by_file": json.dumps(by_file),
        },
    )
    out = out_dir / "index.html"
    out.write_text(html, encoding="utf-8")
    return out
