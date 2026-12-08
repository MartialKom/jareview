"""Chargement et validation du config.yaml.

Un outil générique repose sur une config stricte. On échoue tôt et
clairement plutôt que de produire un rapport faux.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class SonarConfig(BaseModel):
    url: str
    token_env: str = Field(
        default="SONAR_TOKEN",
        description="Nom de la variable d'env qui contient le token. "
                    "Le token lui-même n'est jamais dans le fichier.",
    )
    project_key: str

    def token(self) -> str:
        tok = os.environ.get(self.token_env)
        if not tok:
            raise RuntimeError(
                f"Variable d'environnement {self.token_env} absente. "
                f"Exportez le token Sonar avant de lancer l'outil."
            )
        return tok


class StackConfig(BaseModel):
    java_target: int
    spring_boot_target: str  # ex: "3.3" — on garde string, les minor comptent

    @field_validator("java_target")
    @classmethod
    def _java_reasonable(cls, v: int) -> int:
        if v < 8 or v > 30:
            raise ValueError(f"java_target={v} hors plage plausible (8..30)")
        return v


class LayerRule(BaseModel):
    from_: str = Field(alias="from")
    may_depend_on: list[str]

    model_config = {"populate_by_name": True}


class ArchitectureConfig(BaseModel):
    style: str = "layered"  # libellé libre
    layers: dict[str, list[str]]  # nom_couche -> patterns de packages
    rules: list[LayerRule]
    tolerated: list[str] = []

    @model_validator(mode="after")
    def _rules_reference_known_layers(self) -> "ArchitectureConfig":
        known = set(self.layers.keys())
        for r in self.rules:
            if r.from_ not in known:
                raise ValueError(f"Règle: couche source '{r.from_}' inconnue")
            for t in r.may_depend_on:
                if t not in known:
                    raise ValueError(
                        f"Règle {r.from_}->...: couche cible '{t}' inconnue"
                    )
        return self


class SelectionConfig(BaseModel):
    max_files: int = 30
    exclude: list[str] = []


class PassesConfig(BaseModel):
    conception: bool = True
    # Les autres passes viendront. On les déclare pour que la config
    # ne soit pas invalidée quand on les activera.
    lisibilite: bool = False
    modernisation: bool = False
    architecture: bool = False
    frontieres: Literal["auto", "on", "off"] = "auto"


class ProjectConfig(BaseModel):
    name: str
    path: Path
    build: Literal["maven"] = "maven"

    @field_validator("path")
    @classmethod
    def _path_exists(cls, v: Path) -> Path:
        if not v.exists():
            raise ValueError(f"project.path introuvable: {v}")
        if not (v / "pom.xml").exists():
            raise ValueError(f"Pas de pom.xml dans {v} — projet Maven attendu")
        return v.resolve()


class Config(BaseModel):
    project: ProjectConfig
    sonar: SonarConfig
    stack: StackConfig
    architecture: ArchitectureConfig
    selection: SelectionConfig = SelectionConfig()
    passes: PassesConfig = PassesConfig()


def load_config(path: str | Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Config.model_validate(raw)
