from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import yaml

from codeguardian.findings.taxonomy import is_valid_category

SCHEMA = json.loads((Path(__file__).parent / "labels.schema.json").read_text())
BENCHMARKS = Path(__file__).resolve().parents[1] / "benchmarks"


@dataclass(frozen=True)
class Label:
    id: str
    file: str
    start: int
    end: int
    category: str
    severity: str
    detectable_by_static: bool = False


@dataclass
class RepoLabels:
    repo: str
    version: int
    issues: list[Label]
    alternates: list[Label] = field(default_factory=list)
    planted_secrets: list[str] = field(default_factory=list)
    twins: list[tuple[str, str]] = field(default_factory=list)


def load(path: Path) -> RepoLabels:
    data = yaml.safe_load(path.read_text())
    jsonschema.validate(data, SCHEMA)
    issues = []
    for it in data["issues"]:
        if not is_valid_category(it["category"]):
            raise ValueError(f"{path}: unknown category {it['category']}")
        if not (path.parent / it["file"]).exists():
            raise ValueError(f"{path}: {it['file']} does not exist")
        a, b = it["lines"]
        if b < a:
            raise ValueError(f"{path}: {it['id']} has an inverted line range")
        n_lines = (path.parent / it["file"]).read_text().count("\n") + 1
        if b > n_lines:
            raise ValueError(f"{path}: {it['id']} points past the end of {it['file']}")
        issues.append(
            Label(
                it["id"],
                it["file"],
                a,
                b,
                it["category"],
                it["severity"],
                it.get("detectable_by_static", False),
            )
        )
    alts = [
        Label(f"ALT-{i}", a["file"], a["lines"][0], a["lines"][1], a["category"], "low")
        for i, a in enumerate(data.get("acceptable_alternates", []))
    ]
    return RepoLabels(
        data["repo"],
        data["benchmark_version"],
        issues,
        alts,
        data.get("planted_secrets", []),
        [tuple(t) for t in data.get("twins", [])],
    )  # type: ignore[misc]


def load_all(root: Path = BENCHMARKS) -> dict[str, RepoLabels]:
    out = {}
    for p in sorted(root.glob("*/labels.yaml")):
        rl = load(p)
        out[rl.repo] = rl
    versions = {r.version for r in out.values()}
    if len(versions) > 1:
        raise ValueError(f"mixed benchmark versions: {versions}")
    return out
