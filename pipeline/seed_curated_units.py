#!/usr/bin/env python3
"""Build all 12 curated A0→A2 French unit packs into data/packs/*.json and data/manifest.json."""

from __future__ import annotations

from pathlib import Path
import sys

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.build_packs import rebuild_manifest, write_pack_file
from pipeline.curated_a0 import UNITS_A0
from pipeline.curated_a1 import UNITS_A1
from pipeline.curated_a2 import UNITS_A2
from pipeline.schema import CURRICULUM_UNITS, normalize_item, validate_item


def build_curated_units(repo_root: Path | None = None) -> dict:
    root = repo_root or Path(__file__).resolve().parent.parent
    packs_dir = root / "data" / "packs"
    manifest_path = root / "data" / "manifest.json"

    all_units = {**UNITS_A0, **UNITS_A1, **UNITS_A2}

    for unit_meta in CURRICULUM_UNITS:
        uid = unit_meta["id"]
        raw_cards = all_units.get(uid) or []
        if not raw_cards:
            raise ValueError(f"Missing curated cards for unit '{uid}'")

        normalized = []
        for raw in raw_cards:
            card = normalize_item(
                raw,
                default_unit_id=uid,
                default_cefr=unit_meta["cefr"],
                id_prefix=uid[:3],
                pack_id=uid,
            )
            if card is None:
                raise ValueError(f"Failed to normalize card in {uid}: {raw}")
            errors = validate_item(card)
            if errors:
                raise ValueError(f"Invalid card {card.get('id')} in {uid}: {'; '.join(errors)}")
            normalized.append(card)

        write_pack_file(
            packs_dir,
            pack_id=uid,
            name=unit_meta["name"],
            description=unit_meta["description"],
            category=unit_meta["category"],
            cefr=unit_meta["cefr"],
            unit_number=unit_meta["unitNumber"],
            version="1.0.0",
            source="Clarté Curated Curriculum",
            items=normalized,
        )

    return rebuild_manifest(
        packs_dir,
        manifest_path,
        default_pack_ids={u["id"] for u in CURRICULUM_UNITS},
    )


def main() -> int:
    manifest = build_curated_units()
    print(
        f"Generated {len(manifest['packs'])} curated French unit packs ({manifest['totalItems']} total cards)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
