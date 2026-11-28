#!/usr/bin/env python3
"""Ingest Tatoeba French-English sentence pairs (.tsv / .tsv.gz) to enrich Clarté seed items.

Supported formats:
  - 4-column Tatoeba export: fra_id <TAB> fra_text <TAB> eng_id <TAB> eng_text
  - 2-column TSV export:     fra_text <TAB> eng_text
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterator, TextIO

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.schema import (
    build_default_cloze,
    normalize_apostrophes,
    strip_leading_article,
    tokenize_builder,
)


def open_text(path: Path) -> TextIO:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def iter_tatoeba_fr_en(tsv_path: Path) -> Iterator[tuple[str, str]]:
    """Yield (french_sentence, english_sentence) pairs from a Tatoeba TSV file."""
    with open_text(tsv_path) as f:
        for line in f:
            line = line.rstrip("\r\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) >= 4:
                fra, eng = parts[1].strip(), parts[3].strip()
            elif len(parts) >= 2:
                fra, eng = parts[0].strip(), parts[1].strip()
            else:
                continue
            if fra and eng:
                yield normalize_apostrophes(fra), eng


def enrich_seed_with_tatoeba(
    seed_path: Path,
    tatoeba_path: Path,
    output_path: Path,
    *,
    max_examples_per_item: int = 2,
    min_sentence_len: int = 12,
    max_sentence_len: int = 120,
) -> dict[str, int]:
    """Attach authentic French-English example sentences, builder tiles, and cloze blanks."""
    items: list[dict[str, Any]] = []
    with open_text(seed_path) as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))

    anchor_index: dict[str, list[int]] = {}
    patterns: list[re.Pattern[str]] = []
    matches: list[list[tuple[str, str]]] = [[] for _ in items]

    for idx, item in enumerate(items):
        raw_fr = str(item.get("speechText") or item.get("french") or "").strip()
        core = strip_leading_article(raw_fr)
        patterns.append(
            re.compile(
                rf"(?<![A-Za-zÀ-ÖØ-öø-ÿŒœ]){re.escape(core)}(?![A-Za-zÀ-ÖØ-öø-ÿŒœ])",
                re.IGNORECASE,
            )
        )
        words = sorted(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿŒœ]{3,}", core.lower()), key=len, reverse=True)
        anchor = words[0] if words else core.lower()
        anchor_index.setdefault(anchor, []).append(idx)

    pairs_scanned = 0
    matched_items = 0

    for fra, eng in iter_tatoeba_fr_en(tatoeba_path):
        pairs_scanned += 1
        if not (min_sentence_len <= len(fra) <= max_sentence_len):
            continue
        tokens = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿŒœ]{3,}", fra.lower()))
        candidates: set[int] = set()
        for tok in tokens:
            if tok in anchor_index:
                candidates.update(anchor_index[tok])

        for idx in candidates:
            if len(matches[idx]) >= max_examples_per_item:
                continue
            if patterns[idx].search(fra):
                if all(prev_fr != fra for prev_fr, _ in matches[idx]):
                    matches[idx].append((fra, eng))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fout:
        for idx, item in enumerate(items):
            found = matches[idx]
            if found:
                matched_items += 1
                best_fr, best_en = found[0]
                target_fr = strip_leading_article(str(item.get("speechText") or item.get("french") or ""))
                cloze_s, cloze_a = build_default_cloze(best_fr, target_fr)
                item["clozeSentence"] = cloze_s
                item["clozeAnswer"] = cloze_a
                item["clozeAccepted"] = [cloze_a]
                item["builderPrompt"] = best_en
                item["builderTokens"] = tokenize_builder(best_fr)
                item["dialogues"] = [
                    {
                        "context": f"Tatoeba FR–EN Example {i + 1}",
                        "lines": [{"speaker": "Exemple", "fr": fr_s, "en": en_s}],
                    }
                    for i, (fr_s, en_s) in enumerate(found)
                ]
            fout.write(json.dumps(item, ensure_ascii=False) + "\n")

    return {"pairs_scanned": pairs_scanned, "matched_items": matched_items, "total_items": len(items)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enrich French seed JSONL with Tatoeba FR–EN sentences.")
    parser.add_argument("--seed", required=True, type=Path, help="Input seed JSONL path.")
    parser.add_argument("--tatoeba", required=True, type=Path, help="Input Tatoeba FR–EN TSV / TSV.GZ.")
    parser.add_argument("--output", required=True, type=Path, help="Output enriched JSONL path.")
    args = parser.parse_args(argv)

    stats = enrich_seed_with_tatoeba(args.seed, args.tatoeba, args.output)
    print(
        f"Scanned {stats['pairs_scanned']} FR-EN pairs -> matched {stats['matched_items']}/{stats['total_items']} seed items"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
