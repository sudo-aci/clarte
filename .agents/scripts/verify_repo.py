#!/usr/bin/env python3
"""Repository verification checks for Clarté.

Runs zero-dependency syntax, schema, and unit test checks used by both GitHub
Actions CI and local PR review / auto-fix agents:
1. Validates all inline JavaScript <script> blocks in index.html with `node --check`.
2. Validates JSON syntax and pack/card schema integrity for `.agents/environment.json`,
   `data/manifest.json`, and `data/packs/*.json`.
3. Optionally (`--all`) runs the Python unit test suites in `pipeline/tests`
   and `.agents/tests`.
"""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys
import tempfile


JS_MIME_TYPES = {
    "",
    "text/javascript",
    "application/javascript",
    "text/ecmascript",
    "application/ecmascript",
    "module",
}


class InlineScriptExtractor(HTMLParser):
    """Extracts inline JavaScript blocks from an HTML document."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.blocks: list[tuple[int, bool, str]] = []
        self._in_script = False
        self._is_module = False
        self._start_line = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
        if "src" in attr_map and attr_map["src"]:
            return
        script_type = attr_map.get("type", "").lower().split(";")[0].strip()
        if script_type not in JS_MIME_TYPES:
            return
        self._in_script = True
        self._is_module = script_type == "module"
        self._start_line = self.getpos()[0]
        self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_script:
            code = "".join(self._chunks)
            if code.strip():
                self.blocks.append((self._start_line, self._is_module, code))
            self._in_script = False
            self._is_module = False
            self._chunks = []


def check_index_html_js(repo_root: Path) -> list[str]:
    """Validate inline JavaScript syntax in index.html using `node --check`."""
    index_path = repo_root / "index.html"
    if not index_path.is_file():
        return [f"Missing required file: {index_path}"]

    parser = InlineScriptExtractor()
    parser.feed(index_path.read_text(encoding="utf-8"))
    parser.close()

    if not parser.blocks:
        return ["No inline JavaScript <script> blocks found in index.html"]

    errors: list[str] = []
    for idx, (start_line, is_module, code) in enumerate(parser.blocks, start=1):
        suffix = ".mjs" if is_module else ".js"
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=suffix, encoding="utf-8", delete=True
        ) as tmp:
            tmp.write(code)
            tmp.flush()
            try:
                proc = subprocess.run(
                    ["node", "--check", tmp.name],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            except FileNotFoundError:
                return ["Required binary `node` was not found on PATH."]
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            errors.append(
                f"index.html script block #{idx} (line {start_line}) failed node --check:\n{detail}"
            )

    if not errors:
        print(f"OK: {len(parser.blocks)} inline JS block(s) in index.html passed node --check")
    return errors


def check_inline_event_handlers(repo_root: Path) -> list[str]:
    """Reject dynamic ${...} interpolation inside inline on* HTML attributes in index.html."""
    index_path = repo_root / "index.html"
    if not index_path.is_file():
        return [f"Missing required file: {index_path}"]

    import re

    errors: list[str] = []
    # Also scan inside JS template strings that render HTML markup
    attr_pattern = re.compile(
        r"""\b(on[a-z]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""",
        re.IGNORECASE,
    )
    text = index_path.read_text(encoding="utf-8")
    for line_no, line in enumerate(text.splitlines(), start=1):
        for match in attr_pattern.finditer(line):
            attr_name = match.group(1)
            attr_val = match.group(2) if match.group(2) is not None else (match.group(3) or "")
            if "${" in attr_val:
                errors.append(
                    f"index.html line {line_no}: dynamic ${{...}} interpolation is forbidden in inline `{attr_name}` handler; use data-* attributes and delegated listeners."
                )

    if not errors:
        print("OK: No dynamic ${...} interpolation in inline HTML event handlers")
    return errors


def check_json_files(repo_root: Path) -> list[str]:
    """Validate JSON syntax of repository config and data files."""
    targets: list[Path] = []
    errors: list[str] = []
    for rel in (".agents/environment.json", "data/manifest.json", "data/audio/manifest.json"):
        path = repo_root / rel
        if path.exists():
            targets.append(path)
        else:
            errors.append(f"Missing expected JSON file: {rel}")

    packs_dir = repo_root / "data" / "packs"
    if packs_dir.is_dir():
        targets.extend(sorted(packs_dir.glob("*.json")))

    for path in targets:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid JSON in {path.relative_to(repo_root)}: {exc}")

    if not errors:
        print(f"OK: {len(targets)} JSON file(s) parsed cleanly")
    return errors


def check_pack_schemas(repo_root: Path) -> list[str]:
    """Validate card schema integrity and manifest consistency across data/packs/*.json."""
    errors: list[str] = []
    sys.path.insert(0, str(repo_root))
    from pipeline.schema import to_speakable_french, validate_item, validate_unit_meta  # noqa: WPS433

    manifest_path = repo_root / "data" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    packs = manifest.get("packs")
    if not isinstance(packs, list) or not packs:
        return ["data/manifest.json must contain a non-empty 'packs' list"]

    units = manifest.get("units")
    if not isinstance(units, list) or not units:
        errors.append("data/manifest.json must contain a non-empty 'units' list")
    else:
        seen_story_ids: set[str] = set()
        for u_entry in units:
            if not isinstance(u_entry, dict):
                errors.append("data/manifest.json 'units' entries must be objects")
                continue
            errors.extend(validate_unit_meta(u_entry))
            story = u_entry.get("miniStory")
            if isinstance(story, dict) and story.get("id"):
                sid = str(story["id"])
                if sid in seen_story_ids:
                    errors.append(f"Duplicate miniStory id '{sid}' in data/manifest.json")
                seen_story_ids.add(sid)

    packs_dir = repo_root / "data" / "packs"
    pack_files = sorted(packs_dir.glob("*.json")) if packs_dir.is_dir() else []
    if not pack_files:
        return ["No pack JSON files found in data/packs/"]

    seen_ids: set[str] = set()
    total_items = 0

    for pfile in pack_files:
        rel_name = pfile.relative_to(repo_root)
        doc = json.loads(pfile.read_text(encoding="utf-8"))
        items = doc.get("items") if isinstance(doc, dict) else None
        if not isinstance(items, list) or not items:
            errors.append(f"{rel_name} must contain a non-empty 'items' array")
            continue

        for item in items:
            total_items += 1
            item_errors = validate_item(item)
            if item_errors:
                errors.append(
                    f"{rel_name} item {item.get('id', '<missing-id>')}: {'; '.join(item_errors)}"
                )
            display_fr = (
                item.get("articlePair")
                if item.get("kind") == "noun" and item.get("articlePair")
                else item.get("french", "")
            )
            expected_speech = to_speakable_french(display_fr)
            actual_speech = to_speakable_french(str(item.get("speechText") or ""))
            if actual_speech != expected_speech:
                errors.append(
                    f"{rel_name} item {item.get('id', '<missing-id>')}: speechText '{item.get('speechText')}' "
                    f"does not match displayed French '{display_fr}' ('{expected_speech}')"
                )
            iid = str(item.get("id") or "")
            if iid in seen_ids:
                errors.append(f"Duplicate item ID '{iid}' in {rel_name}")
            seen_ids.add(iid)

    manifest_ids = {str(p.get("id")) for p in packs}
    file_ids = {p.stem for p in pack_files}
    if manifest_ids != file_ids:
        errors.append(
            f"Manifest pack IDs {sorted(manifest_ids)} do not match pack files {sorted(file_ids)}"
        )

    if manifest.get("totalItems") != total_items:
        errors.append(
            f"Manifest totalItems ({manifest.get('totalItems')}) != actual item count ({total_items})"
        )

    if not errors:
        print(
            f"OK: {len(pack_files)} pack file(s), {total_items} schema-valid French card(s), and manifest verified"
        )
    return errors


def check_audio_assets(repo_root: Path) -> list[str]:
    """Verify data/audio/manifest.json covers every speakable French string and all MP3 clips exist."""
    errors: list[str] = []
    sys.path.insert(0, str(repo_root))
    from pipeline.generate_audio import collect_all_speakable_phrases  # noqa: WPS433

    audio_dir = repo_root / "data" / "audio"
    manifest_path = audio_dir / "manifest.json"
    if not manifest_path.is_file():
        return ["Missing required audio manifest: data/audio/manifest.json"]

    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    clips = doc.get("clips") if isinstance(doc, dict) else None
    if not isinstance(clips, dict) or not clips:
        return ["data/audio/manifest.json must contain a non-empty 'clips' mapping"]

    if doc.get("lang") != "fr-FR":
        errors.append(f"data/audio/manifest.json lang must be 'fr-FR', got {doc.get('lang')!r}")

    expected_phrases = collect_all_speakable_phrases(repo_root)
    missing_keys = [k for k in expected_phrases if k not in clips]
    if missing_keys:
        sample = ", ".join(repr(expected_phrases[k]) for k in missing_keys[:5])
        errors.append(
            f"data/audio/manifest.json is missing {len(missing_keys)} speakable French utterance(s), e.g. {sample}"
        )

    missing_files: list[str] = []
    empty_files: list[str] = []
    for _key, fname in clips.items():
        fpath = audio_dir / str(fname)
        if not fpath.is_file():
            missing_files.append(str(fname))
        elif fpath.stat().st_size < 256:
            empty_files.append(str(fname))

    if missing_files:
        errors.append(
            f"Missing {len(missing_files)} MP3 clip file(s) in data/audio/: {missing_files[:5]}"
        )
    if empty_files:
        errors.append(
            f"Found {len(empty_files)} truncated/empty MP3 clip file(s) in data/audio/: {empty_files[:5]}"
        )

    if not errors:
        print(f"OK: {len(clips)} studio fr-FR MP3 audio clip(s) and manifest verified")
    return errors


def run_unittest_suite(repo_root: Path, suite_dir: str) -> list[str]:
    """Run unittest discovery for a given directory."""
    target = repo_root / suite_dir
    if not target.is_dir():
        return []
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", suite_dir, "-v"],
        cwd=str(repo_root),
        check=False,
    )
    if proc.returncode != 0:
        return [f"Unit test suite failed: {suite_dir}"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Clarté repository health.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="Path to the repository root (default: auto-detected).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Also run pipeline/tests and .agents/tests unittest suites.",
    )
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()

    errors: list[str] = []
    errors.extend(check_index_html_js(repo_root))
    errors.extend(check_inline_event_handlers(repo_root))
    json_errors = check_json_files(repo_root)
    errors.extend(json_errors)
    if not json_errors:
        errors.extend(check_pack_schemas(repo_root))
        errors.extend(check_audio_assets(repo_root))

    if args.all:
        errors.extend(run_unittest_suite(repo_root, "pipeline/tests"))
        errors.extend(run_unittest_suite(repo_root, ".agents/tests"))

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print("ALL REPO CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
