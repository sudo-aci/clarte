# Clarté — French A0 → A2 Foundations & Fluency

Zero-build, offline-capable static web app ([`index.html`](index.html)) for learning French from zero (`A0`) to conversational autonomy (`A2`) with clear **English** explanations, `fr-FR` normal + slow liaison audio, gender/conjugation drills, sharded IndexedDB packs, and a zero-dependency Python 3.12 data pipeline.

## Highlights

- **12-Unit Progressive CEFR Curriculum (`A0 → A1 → A2`)**:
  - **Stage A0 (Units 1–3)**: French sound & liaison rules, the *Bonjour* reflex, `tu` vs. `vous`, masculine/feminine articles (`le/la/l'`, `un/une/des`), *être*, *avoir*, casual `on`, and `ne … pas` negation.
  - **Stage A1 (Units 4–7)**: Regular `-er` & `-ir` verbs, spoken questions (*Est-ce que / Qu'est-ce que*), *aller / venir / prendre*, mandatory contractions (`au, aux, du, des, chez`), modals (*vouloir, pouvoir, devoir, faire*), partitives (`du, de la, pas de`), possessives (`mon amie`), and reflexive routines.
  - **Stage A2 (Units 8–12)**: *Futur proche*, *venir de*, *passé composé* with both *avoir* and *être*, direct/indirect object pronouns (`le, la, les, lui, leur, y, en`), *savoir* vs. *connaître*, *imparfait* vs. *passé composé*, pharmacy/health French, `depuis` + present, connectors, comparisons (`meilleur`), polite conditionals, and *futur simple*.
- **4 Active Recall Modes**:
  1. **Sentence Builder**: Assemble French word and elision tiles from an English prompt.
  2. **Grammar & Accent Cloze**: Drill articles, contractions, and verb forms with an interactive French accent bar (`é è ê ë ç à â ù û î ï œ`) and smart accent near-miss feedback.
  3. **Ear & Liaison Lab**: Listen at `1.0x` or `0.72x` slow liaison speed before revealing written French, with both Meaning Match and Dictation modes.
  4. **Situational Turn**: 4-option conversational & grammar drills with English explanations.
- **16 Core Verb Conjugation Tables**: Built-in reference sheets across *Présent*, *Futur proche*, *Passé composé* (*avoir/être* helper), and *Imparfait* with spoken homophone notes and per-form audio.
- **Studio Neural French (`fr-FR`) Audio**: Pre-generated native French MP3 clips (`data/audio/*.mp3` + `data/audio/manifest.json`) covering every card, Match Pairs tile, dialogue line, mini-story beat, verb form, and grammar rule at both `1.0x` natural and `0.72x` pitch-preserved slow speeds, with ranked `fr-FR` Web Speech fallback for custom packs.
- **Sharded IndexedDB Storage (`ClarteDB_v1`)**: Unit packs (`data/packs/*.json`) are stored separately from your mastery progress so updating or adding packs never erases learning history.

## Running Locally

Serve the repository root with any static HTTP server:

```bash
python3 -m http.server 8080
```

## Verification & Data Pipeline

Run syntax, JSON/card schema, and unit test verification:

```bash
python3 .agents/scripts/verify_repo.py --all
```

See [`pipeline/README.md`](pipeline/README.md) for rebuilding curated units (`python3 pipeline/seed_curated_units.py`), regenerating neural French audio (`python3 pipeline/generate_audio.py`), or ingesting French Wiktionary (Kaikki.org) and Tatoeba FR–EN datasets.

## Audio Attribution

French voice audio is synthesized from the **SIWIS French Speech Synthesis Database** (*Honnet, P.-E., Lazaridis, A., Garner, P. N., & Yamagishi, J., Idiap Research Institute / University of Geneva*, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) via Piper neural TTS (`fr_FR-siwis-medium`).
