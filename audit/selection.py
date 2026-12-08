"""Sélection des fichiers à envoyer en revue Claude.

On ne revoit pas tout : on classe par risque (issues Sonar + churn Git +
taille), on filtre par exclusions, et on garde le top N.
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path

from .config import SelectionConfig
from .sonar import SonarIssue


@dataclass
class FileRisk:
    path: Path             # chemin absolu
    rel_path: str          # chemin relatif à project.path
    sonar_issues: int
    churn: int
    size_loc: int
    score: float


def _loc(path: Path) -> int:
    try:
        return sum(1 for _ in path.open("r", encoding="utf-8", errors="ignore"))
    except OSError:
        return 0


def _excluded(rel_path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel_path, p) for p in patterns)


def select_files(
    project_path: Path,
    sonar_issues: list[SonarIssue],
    git_churn: dict[str, int],
    cfg: SelectionConfig,
) -> list[FileRisk]:
    # Index issues par chemin relatif
    issues_by_file: dict[str, int] = {}
    for issue in sonar_issues:
        issues_by_file[issue.file_path] = issues_by_file.get(issue.file_path, 0) + 1

    risks: list[FileRisk] = []
    for java in project_path.rglob("*.java"):
        rel = str(java.relative_to(project_path)).replace("\\", "/")
        if "/test/" in rel or rel.startswith("test/"):
            continue
        if _excluded(rel, cfg.exclude):
            continue

        sonar_n = issues_by_file.get(rel, 0)
        churn_n = git_churn.get(rel, 0)
        loc = _loc(java)

        # Score simple et transparent. On pondère pour que Sonar et churn
        # dominent la taille. L'utilisateur peut contester : le score et ses
        # composantes apparaissent dans le rapport.
        score = sonar_n * 3.0 + churn_n * 1.5 + (loc / 100.0)
        if score <= 0:
            continue

        risks.append(FileRisk(
            path=java, rel_path=rel,
            sonar_issues=sonar_n, churn=churn_n, size_loc=loc, score=score,
        ))

    risks.sort(key=lambda r: r.score, reverse=True)
    return risks[: cfg.max_files]
