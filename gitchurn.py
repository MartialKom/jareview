"""Churn Git : nombre de modifications par fichier Java sur la dernière période.

Un fichier à forte complexité ET forte churn est statistiquement là où se
concentrent les défauts. On s'en sert pour prioriser.
"""
from __future__ import annotations

import subprocess
from collections import Counter
from pathlib import Path


def churn(repo: Path, since: str = "12 months ago") -> dict[str, int]:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), "log", f"--since={since}",
             "--name-only", "--pretty=format:"],
            text=True, stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {}
    counter: Counter[str] = Counter()
    for line in out.splitlines():
        line = line.strip()
        if line.endswith(".java"):
            counter[line] += 1
    return dict(counter)
