"""Rebuild tests/reference/*.json from upstream standard repositories.

The tests check every OCSF, OpenTelemetry and Elastic ECS name this repo
uses against these snapshots, so a mapping cannot point at a class, activity
or field that does not exist in the version it claims to target.

Usage (clone the sources first, at the versions below):

    git clone --depth 1 --branch v1.10.0 https://github.com/ocsf/ocsf-schema
    git clone --depth 1 --branch v0.1.0 https://github.com/open-telemetry/semantic-conventions-genai
    git clone --depth 1 --branch v1.37.0 https://github.com/open-telemetry/semantic-conventions
    git clone --depth 1 --branch v8.17.0 https://github.com/elastic/ecs
    python scripts/vendor_reference.py OCSF_DIR GENAI_DIR SEMCONV_DIR ECS_DIR

Needs PyYAML. The tests themselves only read the JSON output.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import yaml

OUT = Path(__file__).resolve().parents[1] / "tests" / "reference"


def _commit(repo: Path) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_includes(repo: Path, attrs: dict) -> dict:
    out = {}
    for name, spec in attrs.items():
        if name == "$include":
            for inc in spec:
                out.update(_resolve_includes(repo, _load(repo / inc).get("attributes", {})))
        else:
            out[name] = spec
    return out


def _enum(repo: Path, dictionary: dict, attr: str) -> dict:
    """An enum's values: the dictionary's, plus base_event's where the base
    event narrows or extends them (OCSF 1.10 moved status_id's 1/2 there)."""
    values = {k: v["caption"] for k, v in dictionary[attr].get("enum", {}).items()}
    base = _load(repo / "events" / "base_event.json")["attributes"].get(attr, {})
    values.update({k: v["caption"] for k, v in base.get("enum", {}).items()})
    return dict(sorted(values.items(), key=lambda kv: int(kv[0])))


def ocsf(repo: Path) -> dict:
    version = _load(repo / "version.json")["version"]
    categories = _load(repo / "categories.json")["attributes"]
    dictionary = _load(repo / "dictionary.json")["attributes"]

    events = {}
    for path in (repo / "events").rglob("*.json"):
        d = _load(path)
        events[d["name"]] = (path, d)

    def activities(name: str) -> dict:
        path, d = events[name]
        attrs = _resolve_includes(repo, d.get("attributes", {}))
        enum = attrs.get("activity_id", {}).get("enum")
        if enum:
            return {k: v["caption"] for k, v in enum.items()}
        parent = d.get("extends")
        return activities(parent) if parent in events else {}

    classes = {}
    for name, (path, d) in events.items():
        if "uid" not in d:
            continue
        category = categories[d["category"]]["uid"] if "category" in d else None
        if category is None:
            category = categories[path.parent.name]["uid"]
        classes[str(category * 1000 + d["uid"])] = {
            "name": d["caption"],
            "activities": {k: v for k, v in activities(name).items() if k not in ("0", "99")},
            "deprecated": bool(d.get("@deprecated")),
        }

    objects = {}
    for path in (repo / "objects").rglob("*.json"):
        d = _load(path)
        objects[d["name"]] = d

    def object_attrs(name: str) -> dict:
        d = objects[name]
        attrs = _resolve_includes(repo, d.get("attributes", {}))
        parent = d.get("extends")
        if parent in objects:
            attrs = {**object_attrs(parent), **attrs}
        return attrs

    def type_of(attr: str) -> str | None:
        t = dictionary.get(attr, {}).get("type")
        return t if t in objects else None

    obj_out = {}
    for name in objects:
        if name.startswith("_"):
            continue
        obj_out[name] = {a: type_of(a) for a in object_attrs(name)}

    return {
        "source": f"https://github.com/ocsf/ocsf-schema @ {_commit(repo)}",
        "version": version,
        "classes": dict(sorted(classes.items(), key=lambda kv: int(kv[0]))),
        "attributes": {a: type_of(a) for a in sorted(dictionary)},
        "enums": {a: _enum(repo, dictionary, a) for a in ("severity_id", "status_id", "confidentiality_id")},
        "objects": dict(sorted(obj_out.items())),
    }


def _semconv_attrs(repo: Path) -> tuple[set[str], dict[str, list[str]]]:
    keys: set[str] = set()
    enums: dict[str, list[str]] = {}
    for path in (repo / "model").rglob("*.yaml"):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            continue
        entries = []
        for group in doc.get("groups") or []:
            if group.get("type") == "attribute_group" or group.get("id", "").startswith("registry."):
                entries += [(a, a.get("deprecated")) for a in group.get("attributes") or []]
        for item in doc.get("attributes") or []:
            entries.append((item, item.get("deprecated")))
        for a, deprecated in entries:
            key = a.get("id") or a.get("key")
            if not key or deprecated:
                continue
            keys.add(key)
            t = a.get("type")
            if isinstance(t, dict) and "members" in t:
                enums[key] = [m["value"] for m in t["members"] if not m.get("deprecated")]
    return keys, enums


def otel(genai: Path, semconv: Path) -> dict:
    gk, ge = _semconv_attrs(genai)
    sk, _ = _semconv_attrs(semconv)
    return {
        "source": [
            f"https://github.com/open-telemetry/semantic-conventions-genai @ {_commit(genai)}",
            f"https://github.com/open-telemetry/semantic-conventions @ {_commit(semconv)}",
        ],
        "attributes": sorted(gk | sk),
        "gen_ai.operation.name": ge["gen_ai.operation.name"],
        "mcp.method.name": ge["mcp.method.name"],
    }


def ecs(repo: Path) -> dict:
    with (repo / "generated" / "csv" / "fields.csv").open(encoding="utf-8") as fh:
        fields = sorted({row["Field"] for row in csv.DictReader(fh)})
    version = (repo / "version").read_text(encoding="utf-8").strip()
    return {
        "source": f"https://github.com/elastic/ecs @ {_commit(repo)}",
        "version": version,
        "fields": fields,
    }


def main() -> None:
    ocsf_dir, genai_dir, semconv_dir, ecs_dir = map(Path, sys.argv[1:5])
    OUT.mkdir(parents=True, exist_ok=True)
    for name, doc in [
        ("ocsf.json", ocsf(ocsf_dir)),
        ("otel.json", otel(genai_dir, semconv_dir)),
        ("ecs.json", ecs(ecs_dir)),
    ]:
        (OUT / name).write_text(json.dumps(doc, indent=1, sort_keys=False) + "\n", encoding="utf-8")
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
