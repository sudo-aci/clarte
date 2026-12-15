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

const playedAudioLog = [];
const spokenUtterances = [];
let mockVoices = [];

class MockAudio {
  constructor(src) {
    this.src = src;
    this.preload = '';
    this.volume = 1;
    this.preservesPitch = false;
    this.defaultPlaybackRate = 1;
    this.playbackRate = 1;
    this.paused = true;
    this.onended = null;
    this.onerror = null;
  }
  play() {
    this.paused = false;
    playedAudioLog.push({ src: this.src, rate: this.playbackRate, preservesPitch: this.preservesPitch, volume: this.volume });
    return Promise.resolve();
  }
  pause() {
    this.paused = true;
  }
  removeAttribute(attr) {
    if (attr === 'src') this.src = '';
  }
  load() {}
}

sandbox.Audio = MockAudio;
sandbox.window = {
  ...sandbox,
  Audio: MockAudio,
  innerWidth: 1024,
  location: { hash: '' },
  history: { state: null, pushState: () => {}, replaceState: () => {}, back: () => {} },
  matchMedia: () => ({ matches: false }),
  confirm: () => true,
  speechSynthesis: {
    speaking: false,
    pending: false,
    paused: false,
    getVoices: () => mockVoices,
    cancel: () => {},
    resume: () => {},
    speak: (u) => { spokenUtterances.push(u); },
    onvoiceschanged: null,
  },
  SpeechSynthesisUtterance: class { constructor(t) { this.text = t; } },
  addEventListener: () => {},
  scrollTo: () => {},
};
sandbox.history = sandbox.window.history;
sandbox.location = sandbox.window.location;

vm.createContext(sandbox);
vm.runInContext(`${scriptCode}\n;globalThis.__exp = { DEFAULT_UNITS, CORE_VERBS, GRAMMAR_CHEATSHEETS, appState, initStorageAndPacks, uninstallPackById, installPackById, getUnitLessonChunks, startUnitLesson, currentLessonStep, checkCurrentStep, advanceLessonStep, advanceDialogueTurn, previousLessonStep, handleMatchPick, completeShadowStep, isLessonChunkComplete, isStoryCompleted, isUnitFullyDone, getAllUnitEntries, getUnitById, renderAll, renderVerbTables, renderLesson, navigate, startFocusedDrill, toSpeakableFrench, canonicalAudioKey, shortFrenchLabel, pickFrenchVoice, speakFrench, stopAllAudio, createStep, formatFrenchTypography, escapeFrenchHtml, escapeProseHtml, updateChipScrollFade };`, sandbox);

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

// 4. Multi-turn dialogue back-navigation check on u01-06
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

// Reset progress before full 12-unit single-pass mastery simulation
idbStores.progress.clear();
await exp.initStorageAndPacks();

// 5. Full 12-unit (u01..u12, including 3-card, 4-card, 6-card chunks & mini-stories) 100%-accuracy mastery pass
async function solveCurrentLesson100Pct() {
  let guard = 0;
  while (!exp.appState.lesson.finished) {
    guard++;
    assert(guard < 120, 'Infinite loop guard in solveCurrentLesson100Pct');
    const st = exp.currentLessonStep();
    if (st.type === 'grammar' || st.type === 'teach') {
      await exp.checkCurrentStep();
    } else if (st.type === 'builder') {
      const used = new Set();
      st.builderPicked = st.item.builderTokens.map(tok => {
        const idx = st.builderBank.findIndex((b, bi) => !used.has(bi) && b === tok);
        used.add(idx);
        return idx;
      });
      await exp.checkCurrentStep();
      exp.advanceLessonStep();
    } else if (st.type === 'ear') {
      st.selectedId = st.item.id;
      await exp.checkCurrentStep();
      exp.advanceLessonStep();
    } else if (st.type === 'cloze') {
      st.typedValue = st.item.clozeAnswer;
      await exp.checkCurrentStep();
      exp.advanceLessonStep();
    } else if (st.type === 'quiz') {
      st.selectedIdx = st.quizOrder.indexOf(st.item.quizCorrectIndex);
      await exp.checkCurrentStep();
      exp.advanceLessonStep();
    } else if (st.type === 'match') {
      for (const leftTile of st.matchLeft.slice()) {
        assert(leftTile.speak === leftTile.label, `Match tile speak (${leftTile.speak}) != label (${leftTile.label})`);
        exp.handleMatchPick('left', leftTile.id);
        exp.handleMatchPick('right', leftTile.id);
      }
      // Wait 2 microtasks for recordBatchExerciseOutcomes
      await Promise.resolve();
      await Promise.resolve();
      exp.advanceLessonStep();
    } else if (st.type === 'shadow') {
      await exp.completeShadowStep(false);
      exp.advanceLessonStep();
    } else if (st.type === 'dialogue') {
      while (!st.answered) {
        st.selectedIdx = st.dialogueCorrectIdx;
        await exp.checkCurrentStep();
        if (st.turnAnswered && !st.answered) {
          exp.advanceDialogueTurn();
        }
      }
      exp.advanceLessonStep();
    } else if (st.type === 'story') {
      const cp = st.beat.checkpoint;
      if (!cp) {
        await exp.checkCurrentStep();
      } else {
        st.selectedIdx = st.quizOrder.indexOf(cp.correctIndex);
        await exp.checkCurrentStep();
        assert(st.answered && st.feedback.state === 'ok', 'Story checkpoint graded ok');
        exp.advanceLessonStep();
      }
    } else {
      throw new Error(`Unhandled step type: ${st.type}`);
    }
  }
}

const allUnits = exp.getAllUnitEntries();
for (let uIdx = 0; uIdx < allUnits.length; uIdx++) {
  const unit = allUnits[uIdx];
  const chunks = exp.getUnitLessonChunks(unit.id);
  assert(chunks.length >= 1, `Unit ${unit.id} should have >= 1 chunk`);
  for (let cIdx = 0; cIdx < chunks.length; cIdx++) {
    exp.startUnitLesson(unit.id, cIdx);
    await solveCurrentLesson100Pct();
    const refreshedChunk = exp.getUnitLessonChunks(unit.id)[cIdx];
    assert(
      exp.isLessonChunkComplete(refreshedChunk),
      `Chunk ${cIdx} (${refreshedChunk.title}) of ${unit.id} not complete after 100% pass`
    );
    if (cIdx < chunks.length - 1) {
      assert(!exp.isUnitFullyDone(unit), `Unit ${unit.id} marked done prematurely before final chunk`);
    }
  }
  assert(exp.isUnitFullyDone(unit), `Unit ${unit.id} should be 100% done after completing all chunks`);
  if (uIdx + 1 < allUnits.length) {
    assert(
      exp.appState.activeUnitId === allUnits[uIdx + 1].id,
      `Expected activeUnitId to auto-advance to ${allUnits[uIdx + 1].id}, got ${exp.appState.activeUnitId}`
    );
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

// 7. French Audio Engine: neural MP3 manifest, voice scoring, text-to-speech alignment & fallback
assert(exp.appState.audioManifest && exp.appState.audioManifest.clips, 'Audio manifest should load on boot');
const clipMap = exp.appState.audioManifest.clips;
assert(Object.keys(clipMap).length >= 1000, 'Expected >= 1000 pre-generated French audio clips');

for (const item of exp.appState.items) {
  const dispFr = (item.kind === 'noun' && item.articlePair) ? item.articlePair : item.french;
  assert(
    exp.toSpeakableFrench(dispFr) === item.speechText,
    `Card ${item.id} speechText (${item.speechText}) mismatches displayFr (${dispFr})`
  );
  assert(Boolean(clipMap[exp.canonicalAudioKey(item.speechText)]), `Missing MP3 clip for ${item.id} speechText`);
  assert(Boolean(clipMap[exp.canonicalAudioKey(exp.shortFrenchLabel(item))]), `Missing MP3 clip for ${item.id} shortFrenchLabel`);
}

// Voice ranking: reject macOS Eloquence Eddy & espeak in favor of Thomas / Google français / Natural
mockVoices = [
  { name: 'Eddy (French (France))', voiceURI: 'com.apple.eloquence.fr-FR.Eddy', lang: 'fr-FR', localService: true },
  { name: 'French (France)+espeak', voiceURI: 'espeak-fr', lang: 'fr-FR', localService: true },
  { name: 'Thomas', voiceURI: 'com.apple.voice.compact.fr-FR.Thomas', lang: 'fr-FR', localService: true },
  { name: 'Microsoft Denise Online (Natural) - French (France)', voiceURI: 'DeniseNatural', lang: 'fr-FR', localService: false },
];
assert(exp.pickFrenchVoice().name.includes('Denise'), 'Expected neural fr-FR voice to outrank Eloquence Eddy and compact voices');

mockVoices = [
  { name: 'Eddy (French (France))', voiceURI: 'com.apple.eloquence.fr-FR.Eddy', lang: 'fr-FR', localService: true },
  { name: 'Thomas', voiceURI: 'com.apple.voice.compact.fr-FR.Thomas', lang: 'fr-FR', localService: true },
];
assert(exp.pickFrenchVoice().name === 'Thomas', 'Expected Thomas to outrank Eloquence Eddy');

// Never fall back to an English voice when no French voice exists
mockVoices = [{ name: 'Samantha', voiceURI: 'com.apple.voice.compact.en-US.Samantha', lang: 'en-US', localService: true }];
assert(exp.pickFrenchVoice() === null, 'pickFrenchVoice must return null when only English voices exist');
const prevUtteranceCount = spokenUtterances.length;
exp.speakFrench('Phrase personnalisée hors catalogue !', 1.0, true);
assert(spokenUtterances.length === prevUtteranceCount, 'Must not speak French text using an English voice');

// Pre-generated MP3 playback with pitch preservation at 0.72x slow speed
playedAudioLog.length = 0;
exp.speakFrench('Bonjour, excusez-moi !', 0.72, false);
assert(playedAudioLog.length === 1, 'Expected pre-generated MP3 to play via HTML5 Audio');
assert(playedAudioLog[0].src.startsWith('data/audio/') && playedAudioLog[0].src.endsWith('.mp3'), 'Expected data/audio/*.mp3 path');
assert(playedAudioLog[0].rate === 0.72 && playedAudioLog[0].preservesPitch === true, 'Expected 0.72x playbackRate with preservesPitch');
exp.stopAllAudio();

// Fallback to fr-FR Web Speech with exclamation sanitization for custom uncached phrases
mockVoices = [{ name: 'Thomas', voiceURI: 'com.apple.voice.compact.fr-FR.Thomas', lang: 'fr-FR', localService: true }];
spokenUtterances.length = 0;
exp.speakFrench('Salut tout le monde, bienvenue dans mon paquet personnalisé !', 0.9, true);
assert(spokenUtterances.length === 1, 'Expected custom uncached phrase to use Web Speech fr-FR fallback');
assert(!spokenUtterances[0].text.includes('!'), 'Expected exclamation marks softened to periods for Web Speech tail safety');
assert(spokenUtterances[0].voice.name === 'Thomas' && spokenUtterances[0].volume === 0.88, 'Expected Thomas voice and safe 0.88 gain');

// French typography: non-breaking spaces before high punctuation and inside guillemets
assert(
  exp.formatFrenchTypography('Et vous ? Oui ! Attention : « merci »') === 'Et vous\u00A0? Oui\u00A0! Attention\u00A0: «\u00A0merci\u00A0»',
  'Expected non-breaking spaces around French punctuation'
);
assert(
  exp.escapeFrenchHtml('<b>Et vous ?</b>') === '&lt;b&gt;Et vous\u00A0?&lt;/b&gt;',
  'escapeFrenchHtml must escape HTML while binding French punctuation'
);
const ipaOut = exp.escapeProseHtml("Nasal <vowels> ('bon' /bɔ̃/, 'enchanté' /ɑ̃/).");
assert(ipaOut.includes('&lt;vowels&gt;'), 'escapeProseHtml must still escape HTML');
assert(ipaOut.includes('<span class="nowrap-ipa">/bɔ̃/</span>') && ipaOut.includes('<span class="nowrap-ipa">/ɑ̃/</span>'), 'Expected IPA tokens wrapped in nowrap-ipa');
assert(exp.escapeProseHtml('Pronounced "/bɔ̃/"').includes('&quot;<span class="nowrap-ipa">/bɔ̃/</span>&quot;'), 'Expected double-quoted IPA token wrapped in nowrap-ipa');

// Unit switcher replace: true must keep Back to All Units instead of pushing intermediate units
exp.navigate('learn');
exp.navigate('unit', { unitId: 'u01-a0-bonjour' });
assert(exp.appState.navHistory.length === 1 && exp.appState.navHistory[0].view === 'learn', 'Expected learn in navHistory after opening Unit 1');
exp.navigate('unit', { unitId: 'u08-a2-futur-proche', replace: true });
exp.navigate('unit', { unitId: 'u01-a0-bonjour', replace: true });
assert(
  exp.appState.navHistory.length === 1 && exp.appState.navHistory[0].view === 'learn',
  'In-place unit switches must not push intermediate units onto navHistory'
);

// Builder tile rendering & CSS: placed tiles stay distinct from used bank placeholders after checking
assert(!/\.word-tile:disabled\s*\{[^}]*color:\s*transparent/s.test(html), '.word-tile:disabled must not hide text with color: transparent');
assert(/\.word-tile\.is-used[^{]*\{[^}]*color:\s*transparent/s.test(html), '.word-tile.is-used must hold transparent placeholder style');
assert(/\.search-input::-webkit-search-cancel-button/.test(html), 'Native search cancel button must be hidden via CSS');
assert(!/\.chip-scroll\s*\{[^}]*mask-image/s.test(html), 'Base .chip-scroll must not set static mask-image');
const sampleCard = exp.appState.items[0];
const bStep = exp.createStep('builder', sampleCard);
bStep.builderPicked = [0];
bStep.answered = true;
exp.appState.lesson = { active: true, steps: [bStep], index: 0, mistakes: 0, correctCount: 0, combo: 0, maxCombo: 0, xpEarned: 0, mode: 'lesson', unitId: sampleCard.unitId, title: 'Test' };
exp.renderLesson();
const stageHtml = elements.get('lesson-stage-slot').innerHTML;
assert(stageHtml.includes('class="word-tile placed"'), 'Placed builder tiles must retain placed class when answered');
assert(stageHtml.includes('class="word-tile is-used"'), 'Used bank tiles must carry is-used class');
assert(stageHtml.includes('disabled class="word-tile"'), 'Unused bank tiles must remain disabled without is-used class');

// Horizontal chip-scroll overflow fade classes and renderVerbTables resync
const fakeStrip = makeEl('strip');
fakeStrip.clientWidth = 300;
fakeStrip.scrollWidth = 500;
fakeStrip.scrollLeft = 0;
exp.updateChipScrollFade(fakeStrip);
assert(fakeStrip.classList.contains('has-overflow-right') && !fakeStrip.classList.contains('has-overflow-left'), 'Expected right-only overflow fade at scrollLeft=0');
fakeStrip.scrollLeft = 80;
exp.updateChipScrollFade(fakeStrip);
assert(fakeStrip.classList.contains('has-overflow-both'), 'Expected both-edge overflow fade mid-scroll');
fakeStrip.scrollLeft = 200;
exp.updateChipScrollFade(fakeStrip);
assert(fakeStrip.classList.contains('has-overflow-left') && !fakeStrip.classList.contains('has-overflow-right'), 'Expected left-only overflow fade at end');
fakeStrip.scrollWidth = 300;
fakeStrip.scrollLeft = 0;
exp.updateChipScrollFade(fakeStrip);
assert(!fakeStrip.classList.contains('has-overflow-left') && !fakeStrip.classList.contains('has-overflow-right') && !fakeStrip.classList.contains('has-overflow-both'), 'Expected no fade classes when content fits');

const verbTenseStrip = makeEl('tense-strip');
verbTenseStrip.clientWidth = 200;
verbTenseStrip.scrollWidth = 400;
verbTenseStrip.scrollLeft = 0;
const origQsa = sandbox.document.querySelectorAll;
sandbox.document.querySelectorAll = (sel) => (sel === '.chip-scroll' ? [verbTenseStrip] : []);
exp.renderVerbTables();
sandbox.document.querySelectorAll = origQsa;
assert(verbTenseStrip.dataset.scrollFadeBound === '1', 'renderVerbTables must bind scroll listener on newly rendered .chip-scroll');
assert(verbTenseStrip.classList.contains('has-overflow-right'), 'renderVerbTables must apply overflow fade class to tense strip');
assert(elements.get('verb-table-card').innerHTML.includes('class="nowrap-ipa"'), 'verb homophoneTip IPA should be wrapped in nowrap-ipa');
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
