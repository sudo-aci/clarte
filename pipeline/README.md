# Clarté Data Pipeline (French A0 → A2)

Zero-dependency Python 3.12 pipeline for turning curated French units or open-license datasets (**French Wiktionary via Kaikki.org**, **Tatoeba FR–EN**, **FLELex CEFR CSVs**) into validated, sharded JSON packs under `data/packs/` and registering them in `data/manifest.json` for Clarté's IndexedDB pack loader (`ClarteDB_v1`).

## Pipeline Overview

```text
Open Datasets (French Kaikki JSONL / FLELex CEFR CSV / Tatoeba FR-EN TSV / Curated Units)
  │
  ├─ 1. pipeline/ingest_kaikki_fr.py     (extract French nouns + gender/articles, verbs, IPA, English glosses)
  ├─ 2. pipeline/ingest_tatoeba_fr_en.py (attach authentic FR-EN sentences, builder tiles & cloze blanks)
  ├─ 3. pipeline/enrich_llm.py           (optional: upgrade seeds -> grammar notes, pronunciation cues, quizzes)
  ├─ 4. pipeline/build_packs.py          (validate, dedupe, shard into data/packs/*.json + rebuild manifest)
  └─ 5. pipeline/generate_audio.py       (synthesize studio fr-FR MP3 clips + data/audio/manifest.json via Piper SIWIS)
```

## Quick Start

### Rebuild curated 12-unit A0→A2 packs & manifest

```bash
python3 pipeline/seed_curated_units.py
```

### Generate Studio Neural French (`fr-FR`) Audio Clips

Clarté ships pre-generated 22.05 kHz neural `fr-FR` MP3 clips (`data/audio/*.mp3` + `data/audio/manifest.json`) synthesized with [Piper](https://github.com/rhasspy/piper) using the **SIWIS French Speech Synthesis** voice (`fr_FR-siwis-medium`, Honnet et al., Idiap / Univ. of Geneva, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) and `ffmpeg` fade-in/fade-out/silence padding:

```bash
python3 pipeline/generate_audio.py \
  --piper-bin /path/to/piper \
  --model /path/to/fr_FR-siwis-medium.onnx
```

### Extract French entries from Kaikki.org (Wiktionary)

```bash
python3 pipeline/ingest_kaikki_fr.py \
  --input /path/to/kaikki.org-dictionary-French.jsonl.gz \
  --output /tmp/fr_seed.jsonl \
  --require-ipa \
  --limit 1000
```

### Enrich with Tatoeba FR–EN sentence pairs

```bash
python3 pipeline/ingest_tatoeba_fr_en.py \
  --seed /tmp/fr_seed.jsonl \
  --tatoeba /path/to/fra-eng.tsv \
  --output /tmp/fr_tatoeba.jsonl
```

### Shard into JSON packs & update `data/manifest.json`

```bash
python3 pipeline/build_packs.py \
  --input /tmp/fr_tatoeba.jsonl \
  --pack-prefix wiktionary-a1a2 \
  --pack-name "Wiktionary Everyday French (A1–A2)" \
  --shard-size 200
```

### Run Pipeline Unit Tests

```bash
python3 -m unittest discover -s pipeline/tests -v
```
