#!/usr/bin/env python3
"""Optional OpenAI-compatible batch LLM enrichment for Clarté French A0–A2 cards."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.schema import normalize_item, validate_item

SYSTEM_PROMPT = """You are an expert French teacher designing A0–A2 learning cards for English speakers.
Return a JSON object {"items": [...]} where each item upgrades the input seed into a complete Clarté card:
- "french": natural French phrase, pattern, or noun with article pair ("la boulangerie · une boulangerie")
- "english": natural English meaning
- "ipa": accurate French IPA in slashes ("/la bu.lɑ̃ʒ.ʁi/")
- "cefr": "A0", "A1", or "A2"
- "kind": "phrase", "noun", "verb", or "pattern"
- "gender": "m", "f", "pl", or null
- "pronunciationTip": concise English note on silent letters, nasal vowels, elision, or liaison
- "grammarNote": clear English explanation of the grammar rule
- "pitfall": common English-speaker mistake or false friend
- "dialogues": 1-2 short realistic French dialogues with {"context": "...", "lines": [{"speaker": "...", "fr": "...", "en": "..."}]}
- "builderPrompt": English sentence to translate via word tiles
- "builderTokens": exact ordered list of French word/elision tiles
- "builderDistractors": 2 plausible distractor tiles
- "clozeSentence": French sentence containing '___'
- "clozeAnswer": exact missing French word
- "clozeHint": short English grammar/meaning hint
- "quizPrompt": situational or grammar question in English
- "quizOptions": 4 distinct French options
- "quizCorrectIndex": integer 0..3
- "quizExplanations": 4 concise English explanations
"""


def load_seeds(path: Path) -> list[dict[str, Any]]:
    seeds: list[dict[str, Any]] = []
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".txt":
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                seeds.append({"french": line, "english": line})
        return seeds
    for line in text.splitlines():
        line = line.strip()
        if line:
            seeds.append(json.loads(line))
    return seeds


def call_chat_completions(
    batch: list[dict[str, Any]],
    *,
    api_key: str,
    base_url: str,
    model: str,
) -> list[dict[str, Any]]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"seeds": batch}, ensure_ascii=False)},
        ],
        "temperature": 0.3,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    content = body["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    return parsed.get("items") or []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Enrich French seed items into full Clarté cards via LLM API.")
    parser.add_argument("--input", required=True, type=Path, help="Input .jsonl or plain .txt seed file.")
    parser.add_argument("--output", required=True, type=Path, help="Output enriched .jsonl path.")
    parser.add_argument("--model", default="gpt-4o-mini", help="Chat completions model name.")
    parser.add_argument("--batch-size", type=int, default=5, help="Items per API request.")
    parser.add_argument("--dry-run", action="store_true", help="Preview batch count and prompt without calling API.")
    args = parser.parse_args(argv)

    seeds = load_seeds(args.input)
    batches = [seeds[i : i + args.batch_size] for i in range(0, len(seeds), args.batch_size)]

    if args.dry_run:
        print(f"[DRY RUN] Loaded {len(seeds)} seed(s) across {len(batches)} batch(es) for model '{args.model}'.")
        print(f"System prompt preview ({len(SYSTEM_PROMPT)} chars):\n{SYSTEM_PROMPT.splitlines()[0]}")
        return 0

    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
    if not api_key:
        raise SystemExit("OPENAI_API_KEY is required unless --dry-run is passed.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with args.output.open("a", encoding="utf-8") as fout:
        for batch in batches:
            enriched_raw = call_chat_completions(batch, api_key=api_key, base_url=base_url, model=args.model)
            for entry in enriched_raw:
                card = normalize_item(entry, id_prefix="llm")
                if card and not validate_item(card):
                    fout.write(json.dumps(card, ensure_ascii=False) + "\n")
                    written += 1

    print(f"Enriched and validated {written} French card(s) -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
