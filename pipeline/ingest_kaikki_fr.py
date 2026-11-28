#!/usr/bin/env python3
"""Stream French Kaikki.org Wiktextract JSONL (.jsonl / .jsonl.gz) into Clarté seed JSONL.

Download source (CC BY-SA):
  https://kaikki.org/dictionary/French/index.html
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
from pathlib import Path
from typing import Any, TextIO

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.schema import build_article_pair, needs_elision, normalize_item

SUPPORTED_POS = {"noun", "verb", "phrase", "proverb", "intj", "adv", "adj", "prep_phrase"}


def open_text(path: Path) -> TextIO:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def load_cefr_map(csv_path: Path | None) -> dict[str, str]:
    """Load an optional French lemma -> CEFR (A0/A1/A2) CSV mapping (e.g. FLELex)."""
    if not csv_path:
        return {}
    mapping: dict[str, str] = {}
    with open_text(csv_path) as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return {}
        fields = {name.lower().strip(): name for name in reader.fieldnames}
        word_col = next((fields[k] for k in ("word", "lemma", "french", "headword", "ortho") if k in fields), None)
        cefr_col = next((fields[k] for k in ("cefr", "level", "cefr_level") if k in fields), None)
        if not word_col or not cefr_col:
            raise ValueError(f"Could not detect French word/CEFR columns in {csv_path}")
        for row in reader:
            lemma = (row.get(word_col) or "").strip().lower()
            level = (row.get(cefr_col) or "").strip().upper()
            if lemma and level:
                mapping[lemma] = level
    return mapping


def extract_ipa(entry: dict[str, Any]) -> str:
    for sound in entry.get("sounds") or []:
        if isinstance(sound, dict):
            ipa = str(sound.get("ipa") or "").strip()
            if ipa:
                return ipa
    return ""


def extract_gender(entry: dict[str, Any]) -> str | None:
    tags = {str(t).lower() for t in (entry.get("tags") or [])}
    for ht in entry.get("head_templates") or []:
        if isinstance(ht, dict):
            for arg_val in (ht.get("args") or {}).values():
                tags.add(str(arg_val).lower())
    for sense in entry.get("senses") or []:
        if isinstance(sense, dict):
            tags.update(str(t).lower() for t in (sense.get("tags") or []))

    if tags & {"feminine", "f"} and not (tags & {"masculine", "m"}):
        return "f"
    if tags & {"masculine", "m"}:
        return "m"
    if "plural" in tags or "plural-only" in tags:
        return "pl"
    return None


def extract_english_gloss_and_example(entry: dict[str, Any]) -> tuple[str, str, str]:
    for sense in entry.get("senses") or []:
        if not isinstance(sense, dict):
            continue
        glosses = sense.get("glosses") or []
        gloss = str(glosses[0]).strip() if glosses else ""
        if not gloss:
            continue
        ex_fr = ""
        ex_en = ""
        for ex in sense.get("examples") or []:
            if isinstance(ex, dict) and ex.get("text"):
                ex_fr = str(ex["text"]).strip()
                ex_en = str(ex.get("english") or ex.get("translation") or gloss).strip()
                break
        return gloss, ex_fr, ex_en
    return "", "", ""


def extract_verb_mini(entry: dict[str, Any], gloss: str) -> dict[str, Any] | None:
    word = str(entry.get("word") or "").strip()
    forms = entry.get("forms") or []
    present: dict[str, str] = {}
    pronoun_map = {
        ("first-person", "singular"): ("je", "je"),
        ("second-person", "singular"): ("tu", "tu"),
        ("third-person", "singular"): ("il/elle/on", "il/on"),
        ("first-person", "plural"): ("nous", "nous"),
        ("second-person", "plural"): ("vous", "vous"),
        ("third-person", "plural"): ("ils/elles", "ils"),
    }
    for f_obj in forms:
        if not isinstance(f_obj, dict):
            continue
        tags = {str(t).lower() for t in (f_obj.get("tags") or [])}
        form_str = str(f_obj.get("form") or "").strip()
        if not form_str or "indicative" not in tags or "present" not in tags:
            continue
        for req_tags, (slot, pron) in pronoun_map.items():
            if all(t in tags for t in req_tags) and slot not in present:
                if pron == "je" and needs_elision(form_str):
                    present[slot] = f"j'{form_str}"
                else:
                    present[slot] = f"{pron} {form_str}"
    if len(present) >= 3:
        return {
            "infinitive": word,
            "gloss": gloss,
            "tense": "Présent",
            "forms": present,
        }
    return None


def ingest_kaikki_stream(
    input_path: Path,
    output_path: Path,
    *,
    cefr_map: dict[str, str] | None = None,
    allowed_cefr: set[str] | None = None,
    require_ipa: bool = False,
    limit: int = 1000,
) -> dict[str, int]:
    cefr_lookup = cefr_map or {}
    scanned = 0
    written = 0
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open_text(input_path) as fin, output_path.open("w", encoding="utf-8") as fout:
        for line in fin:
            if written >= limit:
                break
            line = line.strip()
            if not line:
                continue
            scanned += 1
            entry = json.loads(line)
            lang_code = str(entry.get("lang_code") or "").lower()
            lang_name = str(entry.get("lang") or "").lower()
            if lang_code and lang_code != "fr" and lang_name != "french":
                continue

            pos = str(entry.get("pos") or "").lower()
            if pos not in SUPPORTED_POS:
                continue

            word = str(entry.get("word") or "").strip()
            if not word:
                continue

            mapped_cefr = cefr_lookup.get(word.lower())
            if allowed_cefr:
                if cefr_lookup and mapped_cefr not in allowed_cefr:
                    continue
                cefr = mapped_cefr or "A1"
                if cefr not in allowed_cefr:
                    continue
            else:
                cefr = mapped_cefr or "A1"

            ipa = extract_ipa(entry)
            if require_ipa and not ipa:
                continue

            gloss, ex_fr, ex_en = extract_english_gloss_and_example(entry)
            if not gloss:
                continue

            kind = "noun" if pos == "noun" else ("verb" if pos == "verb" else "phrase")
            gender = extract_gender(entry) if kind == "noun" else None
            if kind == "noun" and gender is None:
                gender = "m"

            article_pair = build_article_pair(word, gender) if kind == "noun" else None
            display_french = article_pair or word
            dialogues = []
            if ex_fr:
                dialogues.append({
                    "context": "Wiktionary Example",
                    "lines": [{"speaker": "Exemple", "fr": ex_fr, "en": ex_en or gloss}],
                })

            raw_card: dict[str, Any] = {
                "french": display_french,
                "english": gloss,
                "ipa": ipa,
                "kind": kind,
                "gender": gender,
                "articlePair": article_pair,
                "cefr": cefr if cefr in {"A0", "A1", "A2"} else "A1",
                "dialogues": dialogues,
                "verbMini": extract_verb_mini(entry, gloss) if kind == "verb" else None,
                "source": "Wiktionary via Kaikki.org (CC BY-SA)",
            }
            item = normalize_item(raw_card, id_prefix="kaikki")
            if item:
                fout.write(json.dumps(item, ensure_ascii=False) + "\n")
                written += 1

    return {"scanned": scanned, "written": written}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract French A0–A2 seed cards from Kaikki JSONL.")
    parser.add_argument("--input", required=True, type=Path, help="Path to French Kaikki JSONL / JSONL.GZ.")
    parser.add_argument("--output", required=True, type=Path, help="Output seed JSONL path.")
    parser.add_argument("--cefr-csv", type=Path, help="Optional CSV mapping French lemmas to CEFR levels.")
    parser.add_argument("--cefr", default="A0,A1,A2", help="Comma-separated CEFR levels to keep.")
    parser.add_argument("--require-ipa", action="store_true", help="Skip entries lacking IPA transcriptions.")
    parser.add_argument("--limit", type=int, default=1000, help="Max seed cards to emit.")
    args = parser.parse_args(argv)

    cefr_map = load_cefr_map(args.cefr_csv)
    allowed = {lvl.strip().upper() for lvl in args.cefr.split(",") if lvl.strip()} if args.cefr_csv else None
    stats = ingest_kaikki_stream(
        args.input,
        args.output,
        cefr_map=cefr_map,
        allowed_cefr=allowed,
        require_ipa=args.require_ipa,
        limit=args.limit,
    )
    print(f"Scanned {stats['scanned']} entries -> wrote {stats['written']} French seed items to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
