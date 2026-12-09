"""Interface en ligne de commande.

Deux sous-commandes:
  init  — auto-détecte le projet et écrit un config.yaml à relire.
  run   — lance l'audit à partir du config.yaml.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from .config import load_config
from .detect import detect, guess_layers
from .gitchurn import churn
from .report import render_report
from .review import ConceptionReview, ReviewStats, finding_to_dict
from .selection import select_files
from .sonar import SonarClient


def _cmd_init(args: argparse.Namespace) -> int:
    project = Path(args.path).resolve()
    det = detect(project)
    layers = guess_layers(det.top_packages)

    cfg = {
        "project": {"name": det.project_name, "path": str(project), "build": "maven"},
        "sonar": {
            "url": "https://sonar.example.com",
            "token_env": "SONAR_TOKEN",
            "project_key": "RENSEIGNER",
        },
        "stack": {
            "java_target": det.java_version or 21,
            "spring_boot_target": det.spring_boot_version or "3.3",
        },
        "architecture": {
            "style": "layered",
            "layers": layers or {
                "web": ["**.web..", "**.api.."],
                "application": ["**.service..", "**.usecase.."],
                "domain": ["**.domain.."],
                "infra": ["**.repository..", "**.config.."],
            },
            "rules": [
                {"from": "web",         "may_depend_on": ["application", "domain"]},
                {"from": "application", "may_depend_on": ["domain", "infra"]},
                {"from": "domain",      "may_depend_on": []},
                {"from": "infra",       "may_depend_on": ["domain"]},
            ],
            "tolerated": [],
        },
        "selection": {"max_files": 30,
                      "exclude": ["**/generated/**", "**/*Dto.java"]},
        "passes": {"conception": True, "lisibilite": False,
                   "modernisation": False, "architecture": False,
                   "frontieres": "auto"},
    }

    out = Path(args.out)
    out.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"Config écrite: {out}")
    print()
    print("Détection:")
    print(f"  Projet       : {det.project_name}")
    print(f"  Modules      : {len(det.modules)} ({', '.join(det.modules) or 'aucun'})")
    print(f"  Java         : {det.java_version or 'inconnu'}")
    print(f"  Spring Boot  : {det.spring_boot_version or 'inconnu'}")
    print(f"  Capacités    : {', '.join(det.capabilities) or 'aucune détectée'}")
    print(f"  Packages top : {len(det.top_packages)} détectés")
    print()
    print("RELISEZ et complétez le fichier avant de lancer 'run':")
    print("  - sonar.url, sonar.project_key")
    print("  - architecture.layers (couches sans package = à compléter)")
    print("  - stack.*_target si vous auditez contre une autre version")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/5] Sonar: connexion à {cfg.sonar.url}")
    with SonarClient(cfg.sonar.url, cfg.sonar.token(), cfg.sonar.project_key) as sonar:
        if not sonar.validate():
            print("  Token invalide. Abandon.", file=sys.stderr)
            return 2
        measures = sonar.measures()
        print(f"  Métriques récupérées: {len(measures)}")
        issues = sonar.issues()
        print(f"  Issues (BLOCKER/CRITICAL/MAJOR): {len(issues)}")

    print("[2/5] Git churn")
    git = churn(cfg.project.path)
    print(f"  Fichiers Java avec churn: {len(git)}")

    print("[3/5] Sélection des fichiers à revoir")
    risks = select_files(cfg.project.path, issues, git, cfg.selection)
    print(f"  Retenus: {len(risks)} (max_files={cfg.selection.max_files})")

    print("[4/5] Revue Claude — passe conception")
    stats = ReviewStats()
    findings: list = []
    if cfg.passes.conception and risks:
        reviewer = ConceptionReview(cfg.architecture)
        for i, fr in enumerate(risks, 1):
            print(f"  ({i}/{len(risks)}) {fr.rel_path}")
            for f in reviewer.review_file(fr, cfg.project.path, stats):
                findings.append(finding_to_dict(f))
    print(f"  Revus: {stats.files_reviewed} · bruts: {stats.findings_raw} · "
          f"retenus: {stats.findings_kept} · "
          f"rejetés sans preuve: {stats.findings_rejected_no_proof}")
    if stats.errors:
        print(f"  {len(stats.errors)} erreurs (voir findings.json)")

    print("[5/5] Rapport HTML")
    (out_dir / "findings.json").write_text(
        json.dumps({
            "measures": measures,
            "issues_count": len(issues),
            "findings": findings,
            "stats": {
                "files_reviewed": stats.files_reviewed,
                "findings_raw": stats.findings_raw,
                "findings_kept": stats.findings_kept,
                "findings_rejected_no_proof": stats.findings_rejected_no_proof,
                "errors": stats.errors,
            },
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    out = render_report(
        out_dir=out_dir,
        config_summary={
            "project_name": cfg.project.name,
            "java_target": cfg.stack.java_target,
            "spring_boot_target": cfg.stack.spring_boot_target,
            "arch_style": cfg.architecture.style,
        },
        sonar_measures=measures,
        sonar_issues_count=len(issues),
        file_risks_top=[{
            "rel_path": r.rel_path, "sonar_issues": r.sonar_issues,
            "churn": r.churn, "size_loc": r.size_loc, "score": r.score,
        } for r in risks],
        findings=findings,
        stats={
            "files_reviewed": stats.files_reviewed,
            "findings_kept": stats.findings_kept,
            "findings_rejected_no_proof": stats.findings_rejected_no_proof,
        },
    )
    print(f"  Rapport: {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="audit",
        description="Audit de projet Java Spring Boot (Sonar + Claude).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Générer un config.yaml à partir du projet.")
    p_init.add_argument("--path", required=True, help="Racine du projet Maven.")
    p_init.add_argument("--out", default="config.yaml")
    p_init.set_defaults(func=_cmd_init)

    p_run = sub.add_parser("run", help="Lancer l'audit.")
    p_run.add_argument("--config", default="config.yaml")
    p_run.add_argument("--out", default="audit-report")
    p_run.set_defaults(func=_cmd_run)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
