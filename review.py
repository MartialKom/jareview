"""Passe Claude 'conception' : SOLID + respect de l'architecture déclarée.

Sortie JSON contrainte par schéma (tool use). Chaque finding est vérifié :
sa preuve doit exister textuellement dans le fichier, sinon on rejette.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from anthropic import Anthropic

from .config import ArchitectureConfig
from .selection import FileRisk

MODEL = "claude-sonnet-5-5"  # À ajuster selon disponibilité; voir docs Anthropic.

FINDING_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "regle": {"type": "string",
                              "description": "Ex: SRP, DIP, LayerViolation, GodClass"},
                    "severite": {"type": "string",
                                 "enum": ["info", "mineure", "majeure", "critique"]},
                    "confiance": {"type": "string",
                                  "enum": ["faible", "moyenne", "haute"]},
                    "ligne_debut": {"type": "integer", "minimum": 1},
                    "ligne_fin": {"type": "integer", "minimum": 1},
                    "preuve": {"type": "string",
                               "description": "Extrait exact du code, tel qu'il apparaît."},
                    "explication": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "effort": {"type": "string", "enum": ["S", "M", "L"]},
                },
                "required": ["regle", "severite", "confiance", "ligne_debut",
                             "ligne_fin", "preuve", "explication"],
            },
        },
    },
    "required": ["findings"],
}


@dataclass
class Finding:
    source: str = "llm"
    dimension: str = "conception"
    regle: str = ""
    severite: str = ""
    confiance: str = ""
    fichier: str = ""
    ligne_debut: int = 0
    ligne_fin: int = 0
    preuve: str = ""
    explication: str = ""
    suggestion: str = ""
    effort: str = ""
    preuve_verifiee: bool = False


@dataclass
class ReviewStats:
    files_reviewed: int = 0
    findings_raw: int = 0
    findings_kept: int = 0
    findings_rejected_no_proof: int = 0
    errors: list[str] = field(default_factory=list)


def _architecture_brief(arch: ArchitectureConfig) -> str:
    lines = [f"Style déclaré: {arch.style}", "", "Couches:"]
    for name, pkgs in arch.layers.items():
        lines.append(f"  - {name}: {', '.join(pkgs)}")
    lines.append("")
    lines.append("Règles de dépendance:")
    for r in arch.rules:
        targets = ", ".join(r.may_depend_on) or "(aucune)"
        lines.append(f"  - {r.from_} -> {targets}")
    if arch.tolerated:
        lines.append("")
        lines.append("Exceptions tolérées:")
        for t in arch.tolerated:
            lines.append(f"  - {t}")
    return "\n".join(lines)


def _normalize(s: str) -> str:
    return " ".join(s.split())


def _proof_found(preuve: str, file_text: str) -> bool:
    return _normalize(preuve) in _normalize(file_text)


def _prompt(arch_brief: str) -> str:
    return f"""Tu fais une revue de code Java Spring Boot ciblée sur la conception.

Dimensions à juger, et SEULEMENT celles-ci:
1. SOLID (SRP, OCP, LSP, ISP, DIP) — avec des symptômes concrets, pas d'incantations.
2. Respect de l'architecture déclarée ci-dessous (violations de couches).
3. Signes de God Class / code procédural / responsabilités mélangées.

Règles de sortie, strictes:
- Un finding par problème concret. Pas de généralités.
- "preuve" doit être un extrait EXACT du fichier (copié tel quel, sans reformuler).
- "severite": critique seulement si cela compromet la fiabilité ou la sécurité.
  La plupart des problèmes de conception sont "mineure" ou "majeure".
- "confiance": "haute" seulement si tu peux pointer la ligne exacte sans doute.
  Si tu hésites, mets "moyenne" ou "faible".
- Si le fichier est correct, renvoie findings: [].
- N'invente aucun numéro de ligne. Si tu ne peux pas être précis, n'écris pas le finding.

Architecture déclarée:
{arch_brief}
"""


class ConceptionReview:
    def __init__(self, arch: ArchitectureConfig) -> None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY absente. Exportez votre clé API Anthropic."
            )
        self._client = Anthropic(api_key=api_key)
        self._system = _prompt(_architecture_brief(arch))

    def review_file(
        self, file_risk: FileRisk, project_path: Path, stats: ReviewStats
    ) -> list[Finding]:
        try:
            text = file_risk.path.read_text(encoding="utf-8")
        except OSError as e:
            stats.errors.append(f"Lecture échouée: {file_risk.rel_path} ({e})")
            return []

        # Numérote les lignes pour aider Claude à être précis
        numbered = "\n".join(f"{i+1:5d}  {ln}" for i, ln in enumerate(text.splitlines()))
        user_msg = (
            f"Fichier: {file_risk.rel_path}\n"
            f"Taille: {file_risk.size_loc} lignes\n\n"
            f"```java\n{numbered}\n```"
        )

        try:
            resp = self._client.messages.create(
                model=MODEL,
                max_tokens=4000,
                system=self._system,
                tools=[{
                    "name": "report_findings",
                    "description": "Rapporte les findings de conception.",
                    "input_schema": FINDING_SCHEMA,
                }],
                tool_choice={"type": "tool", "name": "report_findings"},
                messages=[{"role": "user", "content": user_msg}],
            )
        except Exception as e:  # noqa: BLE001 — on log et on continue
            stats.errors.append(f"API Claude: {file_risk.rel_path} ({e})")
            return []

        tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        if not tool_uses:
            return []
        raw_findings = tool_uses[0].input.get("findings", [])
        stats.files_reviewed += 1
        stats.findings_raw += len(raw_findings)

        kept: list[Finding] = []
        for rf in raw_findings:
            ok = _proof_found(rf.get("preuve", ""), text)
            f = Finding(
                regle=rf.get("regle", ""),
                severite=rf.get("severite", ""),
                confiance=rf.get("confiance", ""),
                fichier=file_risk.rel_path,
                ligne_debut=rf.get("ligne_debut", 0),
                ligne_fin=rf.get("ligne_fin", 0),
                preuve=rf.get("preuve", ""),
                explication=rf.get("explication", ""),
                suggestion=rf.get("suggestion", ""),
                effort=rf.get("effort", ""),
                preuve_verifiee=ok,
            )
            if not ok:
                stats.findings_rejected_no_proof += 1
                continue
            kept.append(f)
        stats.findings_kept += len(kept)
        return kept


def finding_to_dict(f: Finding) -> dict:
    return {
        "source": f.source,
        "dimension": f.dimension,
        "regle": f.regle,
        "severite": f.severite,
        "confiance": f.confiance,
        "fichier": f.fichier,
        "ligne_debut": f.ligne_debut,
        "ligne_fin": f.ligne_fin,
        "preuve": f.preuve,
        "explication": f.explication,
        "suggestion": f.suggestion,
        "effort": f.effort,
        "preuve_verifiee": f.preuve_verifiee,
    }
