"""Client Sonar minimal: métriques et issues pour le projet configuré.

On reste sur des endpoints stables. Si la version Sonar diffère, on le verra
dans les erreurs HTTP et on adaptera.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

METRICS = [
    "ncloc", "coverage", "bugs", "vulnerabilities", "code_smells",
    "security_hotspots", "sqale_index", "cognitive_complexity",
    "duplicated_lines_density", "complexity",
]


@dataclass
class SonarIssue:
    key: str
    rule: str
    severity: str
    component: str          # ex: "com.acme:mon-projet:src/main/java/.../Foo.java"
    file_path: str          # ex: "src/main/java/.../Foo.java"
    line: int | None
    message: str
    type: str               # BUG | VULNERABILITY | CODE_SMELL


class SonarClient:
    def __init__(self, url: str, token: str, project_key: str) -> None:
        self._base = url.rstrip("/")
        self._project = project_key
        self._client = httpx.Client(auth=(token, ""), timeout=30.0)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SonarClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def validate(self) -> bool:
        r = self._client.get(f"{self._base}/api/authentication/validate")
        r.raise_for_status()
        return bool(r.json().get("valid"))

    def measures(self) -> dict[str, float | str]:
        r = self._client.get(
            f"{self._base}/api/measures/component",
            params={"component": self._project, "metricKeys": ",".join(METRICS)},
        )
        r.raise_for_status()
        data = r.json().get("component", {})
        out: dict[str, float | str] = {}
        for m in data.get("measures", []):
            key = m["metric"]
            val = m.get("value")
            try:
                out[key] = float(val) if val is not None else None  # type: ignore[assignment]
            except (TypeError, ValueError):
                out[key] = val  # type: ignore[assignment]
        return out

    def issues(self, severities: list[str] | None = None) -> list[SonarIssue]:
        severities = severities or ["BLOCKER", "CRITICAL", "MAJOR"]
        page, page_size = 1, 500
        out: list[SonarIssue] = []
        while True:
            r = self._client.get(
                f"{self._base}/api/issues/search",
                params={
                    "componentKeys": self._project,
                    "severities": ",".join(severities),
                    "ps": page_size,
                    "p": page,
                    "resolved": "false",
                },
            )
            r.raise_for_status()
            payload: dict[str, Any] = r.json()
            for raw in payload.get("issues", []):
                component = raw.get("component", "")
                # Sonar renvoie "projectKey:chemin/relatif/Fichier.java"
                file_path = component.split(":", 1)[-1] if ":" in component else component
                out.append(SonarIssue(
                    key=raw["key"],
                    rule=raw.get("rule", ""),
                    severity=raw.get("severity", ""),
                    component=component,
                    file_path=file_path,
                    line=raw.get("line"),
                    message=raw.get("message", ""),
                    type=raw.get("type", ""),
                ))
            total = payload.get("total", 0)
            if page * page_size >= total or not payload.get("issues"):
                break
            page += 1
            # Garde-fou Sonar: pagination plafonnée à 10 000 résultats
            if page * page_size > 10000:
                break
        return out
