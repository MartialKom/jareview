"""Auto-détection du projet Maven pour la commande `init`.

On lit le pom.xml racine, on remonte les versions Java et Spring Boot,
on repère les packages Java majoritaires. L'utilisateur relit ensuite.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

NS = {"m": "http://maven.apache.org/POM/4.0.0"}


@dataclass
class Detection:
    project_name: str
    modules: list[str] = field(default_factory=list)
    java_version: int | None = None
    spring_boot_version: str | None = None
    top_packages: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)


def _text(root: ET.Element, xpath: str) -> str | None:
    el = root.find(xpath, NS)
    return el.text.strip() if el is not None and el.text else None


def _detect_java(root: ET.Element) -> int | None:
    for key in (
        "m:properties/m:maven.compiler.release",
        "m:properties/m:maven.compiler.source",
        "m:properties/m:java.version",
    ):
        v = _text(root, key)
        if v:
            m = re.search(r"\d+", v)
            if m:
                return int(m.group())
    return None


def _detect_spring_boot(root: ET.Element) -> str | None:
    parent_artifact = _text(root, "m:parent/m:artifactId")
    if parent_artifact == "spring-boot-starter-parent":
        v = _text(root, "m:parent/m:version")
        if v:
            return v
    # Cas BOM: dependencyManagement
    for dep in root.findall(".//m:dependency", NS):
        if _text(dep, "m:artifactId") == "spring-boot-dependencies":
            v = _text(dep, "m:version")
            if v:
                return v
    return None


def _scan_packages(src_root: Path) -> list[str]:
    """Retourne les packages Java les plus fréquents (prefix à 3 segments)."""
    counter: Counter[str] = Counter()
    for java_file in src_root.rglob("*.java"):
        try:
            for line in java_file.read_text(encoding="utf-8").splitlines():
                m = re.match(r"\s*package\s+([\w.]+)\s*;", line)
                if m:
                    pkg = m.group(1)
                    segments = pkg.split(".")
                    # On prend un préfixe raisonnable pour éviter le bruit
                    counter[".".join(segments[:3])] += 1
                    break
        except OSError:
            continue
    return [pkg for pkg, _ in counter.most_common(20)]


def _detect_capabilities(pom_text: str) -> list[str]:
    """Capacités détectées à partir des starters présents."""
    caps: list[str] = []
    checks = {
        "spring-boot-starter-web": "spring-web",
        "spring-boot-starter-webflux": "spring-webflux",
        "spring-boot-starter-data-jpa": "jpa",
        "spring-boot-starter-security": "security",
        "spring-boot-starter-data-mongodb": "mongodb",
        "spring-kafka": "messaging-kafka",
        "spring-boot-starter-amqp": "messaging-amqp",
        "spring-cloud-starter-openfeign": "http-feign",
    }
    for needle, cap in checks.items():
        if needle in pom_text:
            caps.append(cap)
    return caps


def detect(project_path: Path) -> Detection:
    pom = project_path / "pom.xml"
    pom_text = pom.read_text(encoding="utf-8")
    tree = ET.parse(pom)
    root = tree.getroot()

    name = _text(root, "m:artifactId") or project_path.name
    modules = [m.text for m in root.findall("m:modules/m:module", NS) if m.text]

    src_roots: list[Path] = []
    if modules:
        for m in modules:
            p = project_path / m / "src" / "main" / "java"
            if p.exists():
                src_roots.append(p)
    else:
        p = project_path / "src" / "main" / "java"
        if p.exists():
            src_roots.append(p)

    packages: list[str] = []
    for sr in src_roots:
        packages.extend(_scan_packages(sr))

    return Detection(
        project_name=name,
        modules=modules,
        java_version=_detect_java(root),
        spring_boot_version=_detect_spring_boot(root),
        top_packages=sorted(set(packages)),
        capabilities=_detect_capabilities(pom_text),
    )


def guess_layers(packages: list[str]) -> dict[str, list[str]]:
    """Propose un mapping couches -> packages à partir des noms détectés.

    C'est un point de départ. L'utilisateur DOIT relire.
    """
    hints = {
        "web":         ("controller", "web", "api", "rest", "resource"),
        "application": ("service", "usecase", "application"),
        "domain":      ("domain", "model"),
        "infra":       ("repository", "repo", "infra", "persistence", "entity" ,"config", "adapter"),
    }
    out: dict[str, list[str]] = {k: [] for k in hints}
    for pkg in packages:
        last = pkg.rsplit(".", 1)[-1].lower()
        for layer, needles in hints.items():
            if any(n in last for n in needles):
                out[layer].append(f"{pkg}..")
    # On supprime les couches vides pour forcer l'utilisateur à les compléter
    return {k: v for k, v in out.items() if v}
