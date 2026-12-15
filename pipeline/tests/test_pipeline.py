"""Unit tests for the Clarté French A0→A2 data pipeline."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pipeline.build_packs import build_sharded_packs, rebuild_manifest
from pipeline.ingest_kaikki_fr import ingest_kaikki_stream
from pipeline.ingest_tatoeba_fr_en import enrich_seed_with_tatoeba
from pipeline.schema import (
    CURRICULUM_UNITS,
    build_article_pair,
    build_default_cloze,
    canonical_audio_key,
    dedupe_items,
    is_speakable_french_option,
    make_stable_id,
    normalize_item,
    normalize_tags,
    short_french_label,
    strip_accents,
    to_speakable_french,
    tokenize_builder,
    validate_item,
    validate_mini_story,
    validate_unit_meta,
)


class SchemaTests(unittest.TestCase):
    def test_strip_accents_and_ligatures(self) -> None:
        self.assertEqual(strip_accents("ma sœur a acheté l’œuf à Noël"), "ma soeur a achete l'oeuf a Noel")
        self.assertEqual(strip_accents("Ça va très bien"), "Ca va tres bien")

    def test_article_pair_elision_and_gender(self) -> None:
        self.assertEqual(build_article_pair("boulangerie", "f"), "la boulangerie · une boulangerie")
        self.assertEqual(build_article_pair("hôtel", "m"), "l'hôtel · un hôtel")
        self.assertEqual(build_article_pair("addition", "f"), "l'addition · une addition")
        self.assertEqual(build_article_pair("toilettes", "pl"), "les toilettes · des toilettes")

    def test_make_stable_id_deterministic(self) -> None:
        id1 = make_stable_id("u01", "Bonjour, excusez-moi !")
        id2 = make_stable_id("u01", "  bonjour,   excusez-moi ! ")
        self.assertEqual(id1, id2)

    def test_unicode_cloze_and_builder_tokens(self) -> None:
        sent = "Hier soir, j'ai acheté deux billets."
        cloze_s, cloze_a = build_default_cloze(sent, "acheté")
        self.assertEqual(cloze_a, "acheté")
        self.assertIn("___", cloze_s)
        self.assertEqual(
            tokenize_builder("Je n'ai pas pris le métro."),
            ["Je", "n'ai", "pas", "pris", "le", "métro."],
        )

    def test_normalize_and_validate_noun_card(self) -> None:
        card = normalize_item(
            {
                "french": "pharmacie",
                "english": "pharmacy",
                "kind": "noun",
                "gender": "f",
                "cefr": "A0",
                "ipa": "la faʁ.ma.si",
            },
            default_unit_id="u02-a0-gender-cafe",
        )
        self.assertIsNotNone(card)
        assert card is not None
        self.assertEqual(card["articlePair"], "la pharmacie · une pharmacie")
        self.assertEqual(card["ipa"], "/la faʁ.ma.si/")
        self.assertIn("health", card["tags"])
        self.assertEqual(validate_item(card), [])

    def test_scenario_tags_aliases_and_validation(self) -> None:
        tags = normalize_tags(["Transit", "restaurant", "transit", "smalltalk"])
        self.assertEqual(tags, ["travel", "dining", "conversation"])

        inferred = normalize_tags(None, french="Un billet de train", english="A train ticket")
        self.assertIn("travel", inferred)

        card = normalize_item({"french": "Bonjour !", "english": "Hello!"})
        assert card is not None
        bad = dict(card)
        bad["tags"] = ["invalid_tag"]
        self.assertTrue(any("tags" in e for e in validate_item(bad)))

    def test_unit_meta_and_mini_story_validation(self) -> None:
        for unit in CURRICULUM_UNITS:
            self.assertEqual(validate_unit_meta(unit), [], f"Invalid unit meta: {unit.get('id')}")
        self.assertIn("miniStory", CURRICULUM_UNITS[0])

        bad_story = {
            "id": "bad-1",
            "title": "Too Short",
            "context": "Café",
            "beats": [{"speaker": "A", "fr": "Bonjour", "en": "Hello"}],
        }
        self.assertTrue(any("beats" in e for e in validate_mini_story(bad_story)))

        no_cp_story = {
            "id": "bad-2",
            "title": "No Checkpoints",
            "context": "Café",
            "beats": [
                {"speaker": "A", "fr": "Un", "en": "One"},
                {"speaker": "B", "fr": "Deux", "en": "Two"},
                {"speaker": "A", "fr": "Trois", "en": "Three"},
                {"speaker": "B", "fr": "Quatre", "en": "Four"},
            ],
        }
        self.assertTrue(any("checkpoints" in e for e in validate_mini_story(no_cp_story)))

        bad_cp_types_story = {
            "id": "bad-3",
            "title": "Bad Checkpoint Types",
            "context": "Café",
            "beats": [
                {"speaker": "A", "fr": "Un", "en": "One"},
                {
                    "speaker": "B",
                    "fr": "Deux",
                    "en": "Two",
                    "checkpoint": {
                        "kind": "next_line",
                        "prompt": "Pick:",
                        "options": [{"bad": 1}, "Deux", "", 42],
                        "correctIndex": True,
                        "explanation": "Explained.",
                    },
                },
                {"speaker": "A", "fr": "Trois", "en": "Three"},
                {
                    "speaker": "B",
                    "fr": "Quatre",
                    "en": "Four",
                    "checkpoint": {
                        "kind": "comprehension",
                        "prompt": "Why?",
                        "options": ["A", "B", "C", "D"],
                        "correctIndex": 0,
                        "explanation": "Explained.",
                    },
                },
            ],
        }
        cp_errs = validate_mini_story(bad_cp_types_story)
        self.assertTrue(any("options must be 4 distinct non-empty strings" in e for e in cp_errs))
        self.assertTrue(any("correctIndex must be an integer 0..3" in e for e in cp_errs))

    def test_dedupe_keeps_richest_card(self) -> None:
        thin = normalize_item({"french": "Salut !", "english": "Hi!", "grammarNote": "Short."})
        rich = normalize_item({
            "french": "salut !",
            "english": "Hi!",
            "ipa": "/sa.ly/",
            "grammarNote": "Much more detailed explanation of casual greeting register with friends.",
        })
        assert thin is not None and rich is not None
        deduped = dedupe_items([thin, rich])
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0]["ipa"], "/sa.ly/")

    def test_curriculum_has_12_ordered_units(self) -> None:
        self.assertEqual(len(CURRICULUM_UNITS), 12)
        self.assertEqual([u["unitNumber"] for u in CURRICULUM_UNITS], list(range(1, 13)))


class PipelineEndToEndTests(unittest.TestCase):
    def test_kaikki_tatoeba_and_build_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            kaikki_file = tmp_path / "fr_kaikki.jsonl"
            seed_file = tmp_path / "seed.jsonl"
            tatoeba_file = tmp_path / "fra_eng.tsv"
            enriched_file = tmp_path / "enriched.jsonl"
            packs_dir = tmp_path / "packs"
            manifest_file = tmp_path / "manifest.json"

            sample_entries = [
                {
                    "word": "gare",
                    "lang": "French",
                    "lang_code": "fr",
                    "pos": "noun",
                    "tags": ["feminine"],
                    "sounds": [{"ipa": "/ɡaʁ/"}],
                    "senses": [{"glosses": ["train station"]}],
                },
                {
                    "word": "chercher",
                    "lang": "French",
                    "lang_code": "fr",
                    "pos": "verb",
                    "sounds": [{"ipa": "/ʃɛʁ.ʃe/"}],
                    "forms": [
                        {"form": "cherche", "tags": ["indicative", "present", "first-person", "singular"]},
                        {"form": "cherches", "tags": ["indicative", "present", "second-person", "singular"]},
                        {"form": "cherche", "tags": ["indicative", "present", "third-person", "singular"]},
                    ],
                    "senses": [{"glosses": ["to look for"]}],
                },
            ]
            kaikki_file.write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in sample_entries) + "\n",
                encoding="utf-8",
            )
            stats = ingest_kaikki_stream(kaikki_file, seed_file, require_ipa=True)
            self.assertEqual(stats["written"], 2)

            tatoeba_file.write_text(
                "101\tLa gare est juste en face de l'hôtel.\t202\tThe train station is right across from the hotel.\n",
                encoding="utf-8",
            )
            t_stats = enrich_seed_with_tatoeba(seed_file, tatoeba_file, enriched_file)
            self.assertEqual(t_stats["matched_items"], 1)

            records = [json.loads(line) for line in enriched_file.read_text(encoding="utf-8").splitlines() if line]
            manifest = build_sharded_packs(
                records,
                packs_dir=packs_dir,
                manifest_path=manifest_file,
                pack_prefix="test-a1",
                pack_name="Test A1 Pack",
                shard_size=10,
                make_default=True,
            )
            self.assertEqual(manifest["totalItems"], 2)
            self.assertEqual(len(manifest["packs"]), 1)
            rebuilt = rebuild_manifest(packs_dir, manifest_file)
            self.assertEqual(rebuilt["totalItems"], 2)

    def test_enrich_llm_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            seed_txt = Path(tmp) / "phrases.txt"
            out_jsonl = Path(tmp) / "out.jsonl"
            seed_txt.write_text("Bonjour !\nJe voudrais un café.\n", encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable,
                    "pipeline/enrich_llm.py",
                    "--input",
                    str(seed_txt),
                    "--output",
                    str(out_jsonl),
                    "--dry-run",
                ],
                cwd=str(Path(__file__).resolve().parents[2]),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("[DRY RUN]", proc.stdout)

    def test_non_noun_speech_default_preserves_articles_and_rejects_separators(self) -> None:
        phrase_card = normalize_item(
            {
                "french": "Je prends un café.",
                "english": "I'm having a coffee.",
                "kind": "phrase",
                "cefr": "A0",
            }
        )
        assert phrase_card is not None
        self.assertEqual(phrase_card["speechText"], "Je prends un café.")
        self.assertEqual(validate_item(phrase_card), [])

        bad_card = dict(phrase_card)
        bad_card["speechText"] = "il / elle est"
        errs = validate_item(bad_card)
        self.assertTrue(any("speechText" in e for e in errs))

        bad_dot = dict(phrase_card)
        bad_dot["speechText"] = "un café · une table"
        self.assertTrue(any("speechText" in e for e in validate_item(bad_dot)))

    def test_builder_distractors_deduplicate_against_tokens_and_plural_noun(self) -> None:
        card = normalize_item(
            {
                "french": "Les toilettes sont là-bas.",
                "english": "The restrooms are over there.",
                "kind": "phrase",
                "builderTokens": ["Les", "toilettes", "sont", "là-bas."],
                "builderDistractors": ["les", "est", "Est", "le"],
            }
        )
        assert card is not None
        self.assertEqual(card["builderDistractors"], ["est", "le"])

        noun_pl = normalize_item(
            {
                "french": "toilettes",
                "english": "restrooms",
                "kind": "noun",
                "gender": "pl",
            }
        )
        assert noun_pl is not None
        self.assertEqual(noun_pl["articlePair"], "les toilettes · des toilettes")
        self.assertEqual(noun_pl["speechText"], "les toilettes, des toilettes")
        self.assertEqual(short_french_label(noun_pl), "les toilettes")

    def test_speakable_french_and_audio_helpers(self) -> None:
        self.assertEqual(
            to_speakable_french("la boulangerie · une boulangerie"),
            "la boulangerie, une boulangerie",
        )
        self.assertEqual(
            to_speakable_french("Canadien(ne) · Américain(e)"),
            "Canadien, Canadienne, Américain",
        )
        self.assertEqual(
            to_speakable_french("il / elle / on est"),
            "il, elle, on est",
        )
        self.assertEqual(
            to_speakable_french("les‿amis · ne … pas"),
            "les amis, ne pas",
        )
        self.assertEqual(
            to_speakable_french("Bonjour, excusez-moi !"),
            "Bonjour, excusez-moi!",
        )
        self.assertEqual(
            canonical_audio_key("Bonjour, excusez-moi !"),
            "bonjour, excusez-moi!",
        )
        self.assertTrue(is_speakable_french_option("Je voudrais un café, s'il vous plaît."))
        self.assertFalse(is_speakable_french_option("Before a vowel or mute h"))
        self.assertFalse(is_speakable_french_option("parle = /paʁl/"))

    def test_kaikki_cefr_map_filtering_and_elision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            kaikki_file = tmp_path / "fr_kaikki.jsonl"
            cefr_csv = tmp_path / "flelex.csv"
            seed_file = tmp_path / "seed.jsonl"

            sample_entries = [
                {
                    "word": "aimer",
                    "lang": "French",
                    "lang_code": "fr",
                    "pos": "verb",
                    "sounds": [{"ipa": "/ɛ.me/"}],
                    "forms": [
                        {"form": "aime", "tags": ["indicative", "present", "first-person", "singular"]},
                        {"form": "aimes", "tags": ["indicative", "present", "second-person", "singular"]},
                        {"form": "aime", "tags": ["indicative", "present", "third-person", "singular"]},
                    ],
                    "senses": [{"glosses": ["to love, like"]}],
                },
                {
                    "word": "xylophone",
                    "lang": "French",
                    "lang_code": "fr",
                    "pos": "noun",
                    "tags": ["masculine"],
                    "sounds": [{"ipa": "/ɡzi.lɔ.fɔn/"}],
                    "senses": [{"glosses": ["xylophone"]}],
                },
            ]
            kaikki_file.write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in sample_entries) + "\n",
                encoding="utf-8",
            )
            cefr_csv.write_text("word,cefr\naimer,A1\nxylophone,C1\n", encoding="utf-8")

            from pipeline.ingest_kaikki_fr import load_cefr_map

            cefr_map = load_cefr_map(cefr_csv)
            stats = ingest_kaikki_stream(
                kaikki_file,
                seed_file,
                cefr_map=cefr_map,
                allowed_cefr={"A0", "A1", "A2"},
            )
            self.assertEqual(stats["written"], 1)
            row = json.loads(seed_file.read_text(encoding="utf-8").strip())
            self.assertEqual(row["cefr"], "A1")
            self.assertEqual(row["verbMini"]["forms"]["je"], "j'aime")


if __name__ == "__main__":
    unittest.main()
