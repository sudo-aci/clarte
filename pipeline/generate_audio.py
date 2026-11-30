#!/usr/bin/env python3
"""Pre-generate studio-quality native French (fr-FR) MP3 clips and data/audio/manifest.json.

Uses Piper neural TTS (`fr_FR-siwis-medium`, CC-BY-4.0) + ffmpeg fade-in/fade-out/silence
padding so every curriculum phrase, Match Pairs tile, dialogue line, mini-story beat, verb
conjugation, and grammar cheat-sheet example plays with authentic French prosody and zero
end-of-clip audio spikes on any browser or operating system.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import html as html_lib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.schema import (  # noqa: E402
    canonical_audio_key,
    is_speakable_french_option,
    short_french_label,
    to_speakable_french,
)

VOICE_ID = "fr_FR-siwis-medium"
VOICE_LICENSE = "CC-BY-4.0"
VOICE_ATTRIBUTION = (
    "SIWIS French Speech Synthesis Database (Honnet et al., Idiap / Univ. of Geneva, CC BY 4.0) "
    "synthesized via Piper neural TTS"
)

NODE_EXTRACT_SNIPPET = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const m = html.match(/<script>([\s\S]*?)<\/script>/);
if (!m) process.exit(1);
const code = m[1];
const start = code.indexOf('const DEFAULT_UNITS =');
const end = code.indexOf('// ==================== INDEXEDDB STORAGE ENGINE');
if (start < 0 || end < 0) process.exit(1);
const slice = code.slice(start, end) + '\n;({ DEFAULT_UNITS, EMERGENCY_FALLBACK_CARDS, CORE_VERBS, GRAMMAR_CHEATSHEETS });';
const out = vm.runInNewContext(slice, {});
process.stdout.write(JSON.stringify(out));
"""


def clip_filename_for_key(key: str) -> str:
    """Return deterministic 12-hex SHA-1 MP3 filename for a canonical audio key."""
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    return f"{digest}.mp3"


def _add_phrase(phrases: dict[str, str], raw: Any) -> None:
    if not isinstance(raw, str):
        return
    cleaned = to_speakable_french(raw)
    if not cleaned:
        return
    key = canonical_audio_key(cleaned)
    if key and key not in phrases:
        phrases[key] = cleaned


def _collect_unit_phrases(phrases: dict[str, str], unit: dict[str, Any]) -> None:
    for ex in unit.get("examples") or []:
        if isinstance(ex, dict):
            _add_phrase(phrases, ex.get("fr"))
    story = unit.get("miniStory")
    if isinstance(story, dict):
        for beat in story.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            _add_phrase(phrases, beat.get("fr"))
            cp = beat.get("checkpoint")
            if isinstance(cp, dict) and cp.get("kind") == "next_line":
                opts = cp.get("options") or []
                cidx = cp.get("correctIndex", 0)
                if isinstance(cidx, int) and 0 <= cidx < len(opts):
                    _add_phrase(phrases, opts[cidx])


def _collect_item_phrases(phrases: dict[str, str], item: dict[str, Any]) -> None:
    _add_phrase(phrases, item.get("speechText"))
    _add_phrase(phrases, short_french_label(item))

    vm = item.get("verbMini")
    if isinstance(vm, dict) and isinstance(vm.get("forms"), dict):
        for form in vm["forms"].values():
            _add_phrase(phrases, form)

    for dlg in item.get("dialogues") or []:
        if isinstance(dlg, dict):
            for line in dlg.get("lines") or []:
                if isinstance(line, dict):
                    _add_phrase(phrases, line.get("fr"))

    tokens = item.get("builderTokens")
    if isinstance(tokens, list) and tokens:
        _add_phrase(phrases, " ".join(str(t) for t in tokens if str(t).strip()))

    cloze_sent = str(item.get("clozeSentence") or "")
    cloze_ans = str(item.get("clozeAnswer") or "")
    if "___" in cloze_sent and cloze_ans:
        _add_phrase(phrases, cloze_sent.replace("___", cloze_ans))

    quiz_opts = item.get("quizOptions")
    quiz_idx = item.get("quizCorrectIndex", 0)
    if isinstance(quiz_opts, list) and isinstance(quiz_idx, int) and 0 <= quiz_idx < len(quiz_opts):
        correct_opt = str(quiz_opts[quiz_idx] or "")
        if is_speakable_french_option(correct_opt):
            _add_phrase(phrases, correct_opt)


def _extract_index_html_embedded(index_path: Path) -> dict[str, Any]:
    node_bin = shutil.which("node")
    if not node_bin:
        return {}
    proc = subprocess.run(
        [node_bin, "-e", NODE_EXTRACT_SNIPPET, str(index_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def collect_all_speakable_phrases(repo_root: Path = REPO_ROOT) -> dict[str, str]:
    """Return mapping of canonical_audio_key -> speakable French text across the entire app."""
    phrases: dict[str, str] = {}

    manifest_path = repo_root / "data" / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for unit in manifest.get("units") or []:
            if isinstance(unit, dict):
                _collect_unit_phrases(phrases, unit)

    packs_dir = repo_root / "data" / "packs"
    if packs_dir.is_dir():
        for pack_path in sorted(packs_dir.glob("*.json")):
            pack = json.loads(pack_path.read_text(encoding="utf-8"))
            for item in pack.get("items") or []:
                if isinstance(item, dict):
                    _collect_item_phrases(phrases, item)

    index_path = repo_root / "index.html"
    if index_path.is_file():
        html_text = index_path.read_text(encoding="utf-8")
        # Static HTML data-speak="..." attributes (e.g. Settings Test Voice button)
        for m in re.finditer(r'\bdata-speak="([^"$]+)"', html_text):
            raw_attr = html_lib.unescape(m.group(1)).strip()
            if raw_attr:
                _add_phrase(phrases, raw_attr)

        embedded = _extract_index_html_embedded(index_path)
        for unit in embedded.get("DEFAULT_UNITS") or []:
            if isinstance(unit, dict):
                _collect_unit_phrases(phrases, unit)
        for card in embedded.get("EMERGENCY_FALLBACK_CARDS") or []:
            if isinstance(card, dict):
                _collect_item_phrases(phrases, card)
        for verb in embedded.get("CORE_VERBS") or []:
            if isinstance(verb, dict) and isinstance(verb.get("tenses"), dict):
                for forms in verb["tenses"].values():
                    if isinstance(forms, list):
                        for form in forms:
                            _add_phrase(phrases, form)
        for sheet in embedded.get("GRAMMAR_CHEATSHEETS") or []:
            if isinstance(sheet, dict):
                for rule in sheet.get("rules") or []:
                    if isinstance(rule, dict) and rule.get("speak"):
                        _add_phrase(phrases, rule.get("speak"))

    return dict(sorted(phrases.items()))


def _encode_wav_to_mp3(ffmpeg_bin: str, wav_path: Path, mp3_path: Path) -> None:
    """Apply smooth fade-in, clean fade-out to digital zero, and 45ms tail silence, then encode MP3."""
    # 12ms fade-in + 35ms end fade-out (via reverse) + peak limiter + 45ms digital-zero tail pad
    af_chain = (
        "highpass=f=55,"
        "alimiter=limit=0.89:attack=5:release=50:level=disabled,"
        "afade=t=in:st=0:d=0.012,"
        "areverse,afade=t=in:st=0:d=0.035,areverse,"
        "apad=pad_dur=0.045"
    )
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(wav_path),
        "-af",
        af_chain,
        "-ac",
        "1",
        "-ar",
        "22050",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        "7",
        str(mp3_path),
    ]
    subprocess.run(cmd, check=True)


def generate_audio_assets(
    *,
    repo_root: Path = REPO_ROOT,
    piper_bin: Path,
    model_path: Path,
    ffmpeg_bin: str = "ffmpeg",
    force: bool = False,
    workers: int = 8,
) -> dict[str, Any]:
    phrases = collect_all_speakable_phrases(repo_root)
    audio_dir = repo_root / "data" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    clips_map: dict[str, str] = {}
    to_synthesize: list[tuple[str, str, Path]] = []

    for key, text in phrases.items():
        fname = clip_filename_for_key(key)
        clips_map[key] = fname
        out_mp3 = audio_dir / fname
        if force or not out_mp3.is_file() or out_mp3.stat().st_size == 0:
            to_synthesize.append((key, text, out_mp3))

    if to_synthesize:
        if not piper_bin.is_file():
            raise FileNotFoundError(f"Piper binary not found at {piper_bin}")
        if not model_path.is_file():
            raise FileNotFoundError(f"Piper ONNX model not found at {model_path}")

        with tempfile.TemporaryDirectory(prefix="clarte_piper_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            jsonl_lines: list[str] = []
            wav_targets: list[tuple[Path, Path]] = []

            for idx, (_key, text, out_mp3) in enumerate(to_synthesize):
                wav_path = tmp_dir / f"utt_{idx:05d}.wav"
                # End utteranceless trailing words with a soft period so neural TTS closes prosody cleanly
                synth_text = text if text[-1] in ".!?" else f"{text}."
                jsonl_lines.append(
                    json.dumps({"text": synth_text, "output_file": str(wav_path)}, ensure_ascii=False)
                )
                wav_targets.append((wav_path, out_mp3))

            piper_cmd = [
                str(piper_bin),
                "--model",
                str(model_path),
                "--json-input",
                "--length_scale",
                "1.04",
                "--noise_scale",
                "0.60",
                "--noise_w",
                "0.75",
                "--sentence_silence",
                "0.16",
            ]
            subprocess.run(
                piper_cmd,
                input="\n".join(jsonl_lines) + "\n",
                text=True,
                check=True,
                stdout=subprocess.DEVNULL,
            )

            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futures = [
                    pool.submit(_encode_wav_to_mp3, ffmpeg_bin, wav_path, out_mp3)
                    for wav_path, out_mp3 in wav_targets
                ]
                for fut in as_completed(futures):
                    fut.result()

    # Prune orphaned MP3 files
    expected_files = set(clips_map.values())
    removed = 0
    for existing in audio_dir.glob("*.mp3"):
        if existing.name not in expected_files:
            existing.unlink()
            removed += 1

    manifest_payload = {
        "schemaVersion": 1,
        "voice": VOICE_ID,
        "lang": "fr-FR",
        "license": VOICE_LICENSE,
        "attribution": VOICE_ATTRIBUTION,
        "clipCount": len(clips_map),
        "clips": clips_map,
    }
    manifest_out = audio_dir / "manifest.json"
    manifest_out.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "total_clips": len(clips_map),
        "synthesized": len(to_synthesize),
        "pruned": removed,
        "manifest": str(manifest_out),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--piper-bin",
        type=Path,
        default=Path(os.environ.get("PIPER_BIN", "piper")),
        help="Path to the piper executable (or set PIPER_BIN).",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=Path(os.environ.get("PIPER_MODEL", f"{VOICE_ID}.onnx")),
        help="Path to the fr_FR-siwis-medium.onnx voice model (or set PIPER_MODEL).",
    )
    parser.add_argument(
        "--ffmpeg-bin",
        default=os.environ.get("FFMPEG_BIN", "ffmpeg"),
        help="ffmpeg executable name or path.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-synthesize all clips even if already present in data/audio/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only list the count of unique speakable French phrases without synthesizing.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="Parallel ffmpeg encoding workers.",
    )
    args = parser.parse_args()

    if args.dry_run:
        phrases = collect_all_speakable_phrases(REPO_ROOT)
        print(f"Collected {len(phrases)} unique speakable French utterances.")
        return 0

    summary = generate_audio_assets(
        repo_root=REPO_ROOT,
        piper_bin=args.piper_bin,
        model_path=args.model,
        ffmpeg_bin=args.ffmpeg_bin,
        force=args.force,
        workers=args.workers,
    )
    print(
        f"Audio generation complete: {summary['total_clips']} total clips "
        f"({summary['synthesized']} synthesized, {summary['pruned']} pruned) -> {summary['manifest']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
