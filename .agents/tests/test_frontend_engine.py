"""Headless Node.js integration tests for index.html lesson engine, stories, and scenario filters."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]


FRONTEND_SMOKE_JS = r"""
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const repoRoot = process.env.CLARTE_REPO_ROOT;
const html = fs.readFileSync(path.join(repoRoot, 'index.html'), 'utf8');
const manifest = JSON.parse(fs.readFileSync(path.join(repoRoot, 'data/manifest.json'), 'utf8'));

const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
if (!scriptMatch) throw new Error('No inline script found');
const scriptCode = scriptMatch[1];

const ids = new Set();
for (const m of html.matchAll(/\bid="([^"]+)"/g)) ids.add(m[1]);

function makeEl(id = '') {
  const classes = new Set();
  const attrs = new Map();
  return {
    id,
    tagName: id.includes('input') ? 'INPUT' : (id.includes('select') ? 'SELECT' : 'DIV'),
    value: '',
    innerHTML: '',
    textContent: '',
    disabled: false,
    dataset: {},
    style: {},
    className: '',
    classList: {
      add: (...cs) => cs.forEach(c => c && classes.add(c)),
      remove: (...cs) => cs.forEach(c => classes.delete(c)),
      toggle: (c, force) => {
        if (force === undefined) {
          if (classes.has(c)) { classes.delete(c); return false; }
          classes.add(c); return true;
        }
        if (force) classes.add(c); else classes.delete(c);
        return Boolean(force);
      },
      contains: (c) => classes.has(c),
    },
    setAttribute: (k, v) => attrs.set(k, String(v)),
    getAttribute: (k) => attrs.get(k) ?? null,
    removeAttribute: (k) => attrs.delete(k),
    scrollTo: () => {},
    scrollIntoView: () => {},
    focus: () => {},
    setSelectionRange: () => {},
    querySelector: () => makeEl(),
    querySelectorAll: () => [],
    closest: () => null,
    addEventListener: () => {},
    offsetHeight: 100,
  };
}

const elements = new Map();
for (const id of ids) elements.set(id, makeEl(id));

const idbStores = { packs: new Map(), items: new Map(), progress: new Map(), meta: new Map() };
function makeReq(resultFn) {
  const req = { result: null, error: null, onsuccess: null, onerror: null };
  queueMicrotask(() => {
    try {
      req.result = resultFn();
      if (req.onsuccess) req.onsuccess({ target: req });
    } catch (err) {
      req.error = err;
      if (req.onerror) req.onerror({ target: req });
    }
  });
  return req;
}

const fakeDB = {
  objectStoreNames: { contains: (n) => Boolean(idbStores[n]) },
  createObjectStore: () => ({ createIndex: () => {} }),
  transaction: () => {
    let pendingCursors = 0;
    const maybeComplete = () => {
      if (pendingCursors === 0) {
        queueMicrotask(() => queueMicrotask(() => {
          if (pendingCursors === 0 && tx.oncomplete) tx.oncomplete();
        }));
      }
    };
    const tx = {
      oncomplete: null,
      onerror: null,
      error: null,
      objectStore: (name) => {
        const map = idbStores[name];
        return {
          getAll: () => makeReq(() => Array.from(map.values())),
          get: (k) => makeReq(() => map.get(k)),
          put: (row) => makeReq(() => {
            const key = name === 'meta' ? row.key : row.id;
            map.set(key, structuredClone(row));
            return key;
          }),
          delete: (k) => makeReq(() => map.delete(k)),
          clear: () => makeReq(() => map.clear()),
          index: () => ({
            openCursor: (packId) => {
              pendingCursors++;
              const req = { onsuccess: null, onerror: null };
              const matchingKeys = Array.from(map.entries())
                .filter(([, v]) => v.packId === packId)
                .map(([k]) => k);
              let pos = 0;
              const stepCursor = () => {
                queueMicrotask(() => {
                  if (pos < matchingKeys.length) {
                    const key = matchingKeys[pos++];
                    req.onsuccess?.({
                      target: {
                        result: {
                          delete: () => map.delete(key),
                          continue: stepCursor,
                        },
                      },
                    });
                  } else {
                    req.onsuccess?.({ target: { result: null } });
                    pendingCursors--;
                    maybeComplete();
                  }
                });
              };
              stepCursor();
              return req;
            },
          }),
        };
      },
    };
    maybeComplete();
    return tx;
  },
};

const indexedDBMock = {
  open: () => {
    const req = { result: fakeDB, onupgradeneeded: null, onsuccess: null, onerror: null };
    queueMicrotask(() => req.onsuccess && req.onsuccess({ target: req }));
    return req;
  },
};

const localStore = new Map();
const sandbox = {
  console,
  setTimeout,
  clearTimeout,
  queueMicrotask,
  structuredClone,
  requestAnimationFrame: (fn) => fn(),
  URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} },
  Blob: class {},
  indexedDB: indexedDBMock,
  IDBKeyRange: { only: (v) => v },
  localStorage: {
    getItem: (k) => localStore.get(k) ?? null,
    setItem: (k, v) => localStore.set(k, String(v)),
    removeItem: (k) => localStore.delete(k),
  },
  fetch: async (urlStr) => {
    const clean = String(urlStr).replace(/^\.\//, '').split('?')[0];
    const full = path.join(repoRoot, clean);
    const data = JSON.parse(fs.readFileSync(full, 'utf8'));
    return { ok: true, status: 200, json: async () => data };
  },
  document: {
    documentElement: makeEl('html'),
    body: makeEl('body'),
    getElementById: (id) => {
      if (!elements.has(id)) elements.set(id, makeEl(id));
      return elements.get(id);
    },
    querySelector: () => makeEl(),
    querySelectorAll: () => [],
    createElement: () => makeEl(),
    addEventListener: () => {},
  },
  window: null,
};

sandbox.window = {
  ...sandbox,
  innerWidth: 1024,
  location: { hash: '' },
  history: { state: null, pushState: () => {}, replaceState: () => {}, back: () => {} },
  matchMedia: () => ({ matches: false }),
  confirm: () => true,
  speechSynthesis: { getVoices: () => [], cancel: () => {}, speak: () => {}, onvoiceschanged: null },
  SpeechSynthesisUtterance: class { constructor(t) { this.text = t; } },
  addEventListener: () => {},
  scrollTo: () => {},
};
sandbox.history = sandbox.window.history;
sandbox.location = sandbox.window.location;

vm.createContext(sandbox);
vm.runInContext(`${scriptCode}\n;globalThis.__exp = { DEFAULT_UNITS, CORE_VERBS, GRAMMAR_CHEATSHEETS, appState, initStorageAndPacks, uninstallPackById, installPackById, getUnitLessonChunks, startUnitLesson, currentLessonStep, checkCurrentStep, advanceLessonStep, advanceDialogueTurn, previousLessonStep, isStoryCompleted, isUnitFullyDone, getUnitById, renderAll, navigate, startFocusedDrill };`, sandbox);

const exp = sandbox.__exp;
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

// 1. DEFAULT_UNITS structural, lessonTitles, and miniStory parity with data/manifest.json
assert(exp.DEFAULT_UNITS.length === manifest.units.length, 'DEFAULT_UNITS length mismatch');
exp.DEFAULT_UNITS.forEach((du, idx) => {
  const mu = manifest.units[idx];
  assert(du.id === mu.id && du.unitNumber === mu.unitNumber && du.cefr === mu.cefr, `Unit ${idx} identity mismatch`);
  assert(JSON.stringify(du.lessonTitles || null) === JSON.stringify(mu.lessonTitles || null), `Unit ${du.id} lessonTitles mismatch`);
  assert(JSON.stringify(du.miniStory || null) === JSON.stringify(mu.miniStory || null), `Unit ${du.id} miniStory mismatch`);
});
assert(exp.CORE_VERBS.length === 16, 'Expected 16 CORE_VERBS');
assert(exp.GRAMMAR_CHEATSHEETS.length === 8, 'Expected 8 GRAMMAR_CHEATSHEETS');

// 2. Boot packs and verify returning-user auto-install vs explicit uninstall
await exp.initStorageAndPacks();
exp.renderAll();
assert(exp.appState.installedPacks.size === manifest.packs.length, 'All default packs installed');
await exp.uninstallPackById('u12-a2-connectors-nuance');
idbStores.packs.delete('u11-a2-imparfait-stories');
await exp.initStorageAndPacks();
assert(exp.appState.installedPacks.has('u11-a2-imparfait-stories'), 'New default pack auto-installed for returning user');
assert(!exp.appState.installedPacks.has('u12-a2-connectors-nuance'), 'Explicitly uninstalled pack stayed removed');
await exp.installPackById('u12-a2-connectors-nuance');
assert(exp.appState.installedPacks.size === manifest.packs.length, 'Reinstalled removed pack cleanly');

// 3. Interleaved teach waves in Lesson 1 (never blind-quiz unseen cards before teaching)
exp.startUnitLesson('u01-a0-bonjour', 0);
const taught = new Set();
for (const st of exp.appState.lesson.steps) {
  if (st.type === 'teach') taught.add(st.item.id);
  else if (['builder', 'ear', 'cloze', 'quiz'].includes(st.type)) {
    assert(taught.has(st.item.id), `Card ${st.item.id} tested before teach step`);
  }
}

// 4. Multi-turn dialogue stepping & back-navigation on u01-06 (5 lines = 2 learner turns + 1 closing line)
exp.startUnitLesson('u01-a0-bonjour', 1);
const dlgIdx = exp.appState.lesson.steps.findIndex(s => s.type === 'dialogue');
exp.appState.lesson.index = dlgIdx;
exp.appState.lesson.maxIndex = dlgIdx;
const dlgStep = exp.currentLessonStep();
assert(dlgStep.dialogueTurns.length === 2, 'Expected 2 turns on multi-turn dialogue');
dlgStep.selectedIdx = dlgStep.dialogueCorrectIdx;
await exp.checkCurrentStep();
assert(dlgStep.turnAnswered && !dlgStep.answered, 'Intermediate turn graded without finalizing step');
exp.advanceDialogueTurn();
assert(dlgStep.turnIdx === 1 && !dlgStep.turnAnswered, 'Advanced to Turn 2');
exp.previousLessonStep();
assert(dlgStep.turnIdx === 0 && dlgStep.turnAnswered, 'Stepped back to Turn 1');
exp.advanceDialogueTurn();
dlgStep.selectedIdx = dlgStep.dialogueCorrectIdx;
await exp.checkCurrentStep();
assert(dlgStep.answered && dlgStep.feedback.state === 'ok', 'Final turn completed dialogue step');

// 5. Unit 1 Mini-Story runner & completion persistence
const u01Chunks = exp.getUnitLessonChunks('u01-a0-bonjour');
const storyChunk = u01Chunks.find(c => c.isStory);
assert(storyChunk && storyChunk.story.id === 'story-u01-lyon', 'Unit 1 exposes mini-story chunk');
exp.startUnitLesson('u01-a0-bonjour', storyChunk.index);
while (!exp.appState.lesson.finished) {
  const st = exp.currentLessonStep();
  const cp = st.beat.checkpoint;
  if (!cp) {
    await exp.checkCurrentStep();
  } else {
    st.selectedIdx = st.quizOrder.indexOf(cp.correctIndex);
    await exp.checkCurrentStep();
    assert(st.answered && st.feedback.state === 'ok', 'Checkpoint graded ok');
    exp.advanceLessonStep();
  }
}
assert(exp.isStoryCompleted('story-u01-lyon'), 'Story completion persisted to progressMap');

// 6. Scenario filters in Phrasebook & Review Drills
for (const tag of ['travel', 'dining', 'conversation', 'daily', 'health']) {
  exp.appState.ref.filter = `tag:${tag}`;
  exp.navigate('reference');
  const expected = exp.appState.items.filter(i => i.tags.includes(tag)).length;
  const label = elements.get('ref-count-label').textContent;
  assert(label === `${expected} ${expected === 1 ? 'item' : 'items'}`, `Filter count mismatch for tag:${tag}`);
  exp.appState.reviewScope = `tag:${tag}`;
  exp.startFocusedDrill('quiz');
  assert(exp.appState.lesson.steps.length > 0, `Focused drill launched for tag:${tag}`);
}
"""


class TestFrontendLessonEngine(unittest.TestCase):
    def test_lesson_engine_multi_turn_dialogues_stories_and_filters(self) -> None:
        import os

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".mjs", encoding="utf-8", delete=True
        ) as tmp:
            tmp.write(FRONTEND_SMOKE_JS)
            tmp.flush()
            proc = subprocess.run(
                ["node", tmp.name],
                cwd=str(REPO_ROOT),
                env={**os.environ, "CLARTE_REPO_ROOT": str(REPO_ROOT)},
                capture_output=True,
                text=True,
                check=False,
            )
        if proc.returncode != 0:
            self.fail(f"Frontend engine smoke test failed:\n{proc.stderr}\n{proc.stdout}")


if __name__ == "__main__":
    unittest.main()
