#!/usr/bin/env python3
"""Validate, deduplicate, and shard Clarté French datasets into data/packs/*.json + data/manifest.json."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.schema import (
    CURRICULUM_UNITS,
    UNIT_BY_ID,
    dedupe_items,
    normalize_item,
    validate_item,
)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "pack"


def load_records(paths: list[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in paths:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as f:
            if path.name.endswith(".jsonl") or path.name.endswith(".jsonl.gz"):
                for line in f:
                    line = line.strip()
                    if line:
                        records.append(json.loads(line))
            else:
                parsed = json.loads(f.read())
                if isinstance(parsed, list):
                    records.extend(parsed)
                elif isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                    records.extend(parsed["items"])
                else:
                    raise ValueError(f"Unsupported JSON structure in {path}")
    return records


def write_pack_file(
    packs_dir: Path,
    *,
    pack_id: str,
    name: str,
    description: str,
    category: str,
    cefr: str,
    unit_number: int | None = None,
    version: str = "1.0.0",
    source: str = "Clarté Curated French",
    items: list[dict[str, Any]],
) -> Path:
    packs_dir.mkdir(parents=True, exist_ok=True)
    stamped_items = [{**item, "packId": pack_id} for item in items]
    pack_meta: dict[str, Any] = {
        "id": pack_id,
        "name": name,
        "description": description,
        "category": category,
        "cefr": cefr,
        "version": version,
        "source": source,
    }
    if unit_number is not None:
        pack_meta["unitNumber"] = unit_number

    payload = {
        "schemaVersion": 1,
        "pack": pack_meta,
        "items": stamped_items,
    }
    out_path = packs_dir / f"{pack_id}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


def rebuild_manifest(
    packs_dir: Path,
    manifest_path: Path,
    *,
    default_pack_ids: set[str] | None = None,
    web_prefix: str = "data/packs",
) -> dict[str, Any]:
    """Scan all *.json packs in packs_dir and write a fresh data/manifest.json with curriculum metadata."""
    existing_defaults: set[str] = set()
    if manifest_path.exists():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            for p in old.get("packs") or []:
                if p.get("id") and p.get("default"):
                    existing_defaults.add(str(p["id"]))
        except json.JSONDecodeError:
            pass

    if default_pack_ids is not None:
        existing_defaults.update(default_pack_ids)

    pack_entries: dict[str, dict[str, Any]] = {}
    for pfile in sorted(packs_dir.glob("*.json")):
        raw = pfile.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        meta = doc.get("pack") or {}
        items = doc.get("items") or []
        pack_id = str(meta.get("id") or pfile.stem)
        unit_meta = UNIT_BY_ID.get(pack_id)
        unit_number = meta.get("unitNumber") or (unit_meta["unitNumber"] if unit_meta else None)
        is_default = (
            pack_id in existing_defaults
            or pack_id in UNIT_BY_ID
            or pack_id.startswith("starter-")
        )
        entry: dict[str, Any] = {
            "id": pack_id,
            "name": str(meta.get("name") or (unit_meta["name"] if unit_meta else pack_id)),
            "description": str(meta.get("description") or (unit_meta["description"] if unit_meta else "")),
            "category": str(meta.get("category") or (unit_meta["category"] if unit_meta else "Everyday")),
            "cefr": str(meta.get("cefr") or (unit_meta["cefr"] if unit_meta else "A1")),
            "version": str(meta.get("version") or "1.0.0"),
            "source": str(meta.get("source") or "Clarté Curated French"),
            "file": f"{web_prefix.rstrip('/')}/{pfile.name}",
            "itemCount": len(items),
            "sizeBytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()[:16],
            "default": is_default,
        }
        if unit_number is not None:
            entry["unitNumber"] = int(unit_number)
        pack_entries[pack_id] = entry

    def sort_key(pid: str) -> tuple[int, int, str]:
        ent = pack_entries[pid]
        u_num = ent.get("unitNumber")
        if isinstance(u_num, int):
            return (0, u_num, pid)
        return (1, 999, pid)

    ordered_packs = [pack_entries[pid] for pid in sorted(pack_entries.keys(), key=sort_key)]
    manifest = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totalItems": sum(p["itemCount"] for p in ordered_packs),
        "units": CURRICULUM_UNITS,
        "packs": ordered_packs,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_sharded_packs(
    records: list[dict[str, Any]],
    *,
    packs_dir: Path,
    manifest_path: Path,
    pack_prefix: str = "custom-fr",
    pack_name: str = "French Expansion",
    description: str = "Validated A0–A2 French vocabulary and pattern cards.",
    source: str = "Wiktionary / Tatoeba",
    version: str = "1.0.0",
    shard_size: int = 200,
    make_default: bool = False,
) -> dict[str, Any]:
    normalized: list[dict[str, Any]] = []
    for raw in records:
        item = normalize_item(raw, id_prefix=pack_prefix)
        if item is not None:
            errs = validate_item(item)
            if errs:
                raise ValueError(f"Validation failed for '{item.get('french')}': {'; '.join(errs)}")
            normalized.append(item)

    deduped = dedupe_items(normalized)
    if not deduped:
        raise ValueError("No valid French records found to build packs.")

    written_ids: set[str] = set()
    total_shards = (len(deduped) + shard_size - 1) // shard_size
    for idx in range(total_shards):
        chunk = deduped[idx * shard_size : (idx + 1) * shard_size]
        pid = slugify(pack_prefix) if total_shards == 1 else f"{slugify(pack_prefix)}-{idx + 1:02d}"
        title = pack_name if total_shards == 1 else f"{pack_name} · Part {idx + 1}"
        cefrs = sorted({c["cefr"] for c in chunk})
        cefr_label = cefrs[0] if len(cefrs) == 1 else f"{cefrs[0]}–{cefrs[-1]}"
        write_pack_file(
            packs_dir,
            pack_id=pid,
            name=title,
            description=description,
            category="Everyday",
            cefr=cefr_label,
            version=version,
            source=source,
            items=chunk,
        )
        if make_default:
            written_ids.add(pid)

    return rebuild_manifest(
        packs_dir,
        manifest_path,
        default_pack_ids=written_ids if make_default else None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build sharded JSON packs and manifest for Clarté.")
    parser.add_argument("--input", nargs="*", type=Path, help="Input JSON or JSONL file(s).")
    parser.add_argument("--packs-dir", type=Path, default=Path("data/packs"), help="Output packs directory.")
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.json"), help="Manifest JSON path.")
    parser.add_argument("--pack-prefix", default="expansion-fr", help="Pack ID prefix.")
    parser.add_argument("--pack-name", default="French Expansion Pack", help="Human-readable pack name.")
    parser.add_argument("--description", default="Validated French A0–A2 study items.", help="Pack description.")
    parser.add_argument("--source", default="Wiktionary via Kaikki.org + Tatoeba", help="Dataset attribution.")
    parser.add_argument("--version", default="1.0.0", help="Pack version.")
    parser.add_argument("--shard-size", type=int, default=200, help="Max items per JSON shard.")
    parser.add_argument("--default", action="store_true", help="Mark generated pack(s) as default-installed.")
    parser.add_argument(
        "--rebuild-manifest-only",
        action="store_true",
        help="Rebuild data/manifest.json from existing data/packs/*.json files.",
    )
    args = parser.parse_args(argv)

    if args.rebuild_manifest_only:
        manifest = rebuild_manifest(args.packs_dir, args.manifest)
        print(f"Rebuilt {args.manifest} ({len(manifest['packs'])} packs, {manifest['totalItems']} total items)")
        return 0

    if not args.input:
        parser.error("Provide --input FILE [FILE ...] or --rebuild-manifest-only")

    records = load_records(args.input)
    manifest = build_sharded_packs(
        records,
        packs_dir=args.packs_dir,
        manifest_path=args.manifest,
        pack_prefix=args.pack_prefix,
        pack_name=args.pack_name,
        description=args.description,
        source=args.source,
        version=args.version,
        shard_size=args.shard_size,
        make_default=args.default,
    )
    print(f"Built packs cleanly ({len(manifest['packs'])} total packs, {manifest['totalItems']} items)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
