# Clarté Agent Guidelines

## Repository Overview

`clarte` is a zero-build static French A0→A2 learning web app (`index.html`) with
English explanations, backed by IndexedDB (`ClarteDB_v1`), sharded JSON unit packs
(`data/manifest.json`, `data/packs/*.json`), and a zero-dependency Python 3.12
data pipeline (`pipeline/`).

## Verification

Before pushing commits or approving pull requests, always run:

```bash
python3 .agents/scripts/verify_repo.py --all
```

This checks:
- Inline JavaScript syntax across all `<script>` blocks in `index.html` (`node --check`)
- JSON validity and card/manifest schema integrity for `.agents/environment.json`,
  `data/manifest.json`, and `data/packs/*.json`
- Python unit test suites in `pipeline/tests/` and `.agents/tests/`

## Mandatory Pull Request Workflow

1. **Always use feature branches and pull requests.** Do not push directly to `main`.
2. **Automatic Separate-Thread Review on Every PR:**
   Every time you create a pull request (`gh pr create`) or push fixes to an
   open PR, follow `.agents/skills/pr-auto-review/SKILL.md`:
   - Spawn an independent `pr-reviewer` subagent in a separate thread to review
     the PR diff, run `python3 .agents/scripts/verify_repo.py --all`, and post a
     structured review comment on GitHub containing the
     `<!-- auto-pr-review:sha=<HEAD_SHA> verdict=<APPROVE|CHANGES_REQUESTED> round=<N> -->`
     marker.
   - Monitor the PR's review status and GitHub Actions CI checks using
     `python3 .agents/scripts/pr_monitor.py`.
   - **Do not auto-merge.** Once approved and green, present the PR URL to the
     user for final merge.
