"""Schema normalization, French accent/gender helpers, deterministic IDs, and validation for Clarté cards."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Iterable

VALID_CEFR = ("A0", "A1", "A2")
VALID_KINDS = ("phrase", "noun", "verb", "pattern")
VALID_CATEGORIES = ("Survival", "Everyday", "Grammar", "Social")
VALID_GENDERS = ("m", "f", "pl", None)
VALID_SCENARIO_TAGS = ("travel", "dining", "conversation", "daily", "health")
VALID_CHECKPOINT_KINDS = ("next_line", "comprehension")

FRENCH_STOPWORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "au", "aux", "ce", "cet",
    "cette", "ces", "je", "tu", "il", "elle", "on", "nous", "vous", "ils", "elles",
    "et", "ou", "à", "en", "y", "ne", "pas", "se", "me", "te", "mon", "ma", "mes",
}

VOWEL_ELISION_CHARS = set("aeiouyàâäéèêëîïôöùûüœæ")
# Common mute-h stems in A0-A2 French that trigger l' elision
MUTE_H_PREFIXES = (
    "hab", "heur", "hôt", "hot", "hôp", "hop", "homm", "hiv", "hist", "herb", "hum", "horl",
)

CURRICULUM_UNITS: list[dict[str, Any]] = [
    {
        "id": "u01-a0-bonjour",
        "unitNumber": 1,
        "cefr": "A0",
        "category": "Survival",
        "name": "Unit 1 · Sounds, Greetings & Politeness",
        "description": "Essential French greetings, the Bonjour reflex, tu vs. vous, introductions, and foundational sound rules.",
        "grammarBrief": (
            "Every interaction in France starts with 'Bonjour' (daytime) or 'Bonsoir' (evening) before asking a question. "
            "Use 'vous' with strangers, staff, and groups; use 'tu' with friends, peers, and children."
        ),
        "soundFocus": "Silent final consonants (-s, -t, -x, -d) and nasal vowels ('bon' /bɔ̃/, 'un' /œ̃/, 'enchanté' /ɑ̃/).",
        "examples": [
            {"fr": "Bonjour, excusez-moi !", "en": "Hello, excuse me!"},
            {"fr": "Enchanté, je m'appelle Lucas.", "en": "Nice to meet you, my name is Lucas."},
        ],
        "lessonTitles": [
            "Bonjour, Register & Greetings",
            "Politeness & Communication Lifelines",
            "Origins, Numbers & Spelling",
        ],
        "miniStory": {
            "id": "story-u01-lyon",
            "title": "First Morning in Lyon",
            "context": "Hotel Lobby & Street · 9:15 a.m.",
            "beats": [
                {
                    "speaker": "Réceptionniste",
                    "fr": "Bonjour monsieur ! Comment allez-vous ce matin ?",
                    "en": "Good morning sir! How are you doing this morning?",
                },
                {
                    "speaker": "Lucas",
                    "fr": "Bonjour ! Très bien, merci. Excusez-moi, je cherche une boulangerie.",
                    "en": "Hello! Very well, thank you. Excuse me, I'm looking for a bakery.",
                    "checkpoint": {
                        "kind": "next_line",
                        "prompt": "Greet the receptionist politely and say you're doing very well:",
                        "options": [
                            "Bonjour ! Très bien, merci. Excusez-moi, je cherche une boulangerie.",
                            "Salut ! Ça roule, où est le pain ?",
                            "Bonne nuit monsieur, au revoir !",
                            "De rien, je m'appelle Lucas.",
                        ],
                        "correctIndex": 0,
                        "explanation": "Open with 'Bonjour', reply politely ('Très bien, merci'), and keep 'vous' register ('Excusez-moi').",
                    },
                },
                {
                    "speaker": "Réceptionniste",
                    "fr": "Il y a la boulangerie Saint-Paul juste à côté, au numéro vingt.",
                    "en": "There's the Saint-Paul bakery right next door, at number twenty.",
                },
                {
                    "speaker": "Lucas",
                    "fr": "Pardon, pouvez-vous répéter le numéro plus lentement, s'il vous plaît ?",
                    "en": "Sorry, can you repeat the number more slowly, please?",
                    "checkpoint": {
                        "kind": "next_line",
                        "prompt": "The receptionist spoke fast. Politely ask them to repeat the number more slowly:",
                        "options": [
                            "Pardon, pouvez-vous répéter le numéro plus lentement, s'il vous plaît ?",
                            "Répète maintenant, s'il te plaît !",
                            "Je parle très bien français, merci.",
                            "Bonsoir, comment ça s'écrit ?",
                        ],
                        "correctIndex": 0,
                        "explanation": "'Pouvez-vous répéter ... plus lentement, s'il vous plaît ?' is your #1 polite A0 lifeline.",
                    },
                },
                {
                    "speaker": "Réceptionniste",
                    "fr": "Bien sûr ! Numéro vingt — deux, zéro. Vous venez d'où ?",
                    "en": "Of course! Number twenty — two, zero. Where are you from?",
                },
                {
                    "speaker": "Lucas",
                    "fr": "Je viens des États-Unis, mais j'habite à Lyon maintenant. Merci beaucoup, bonne journée !",
                    "en": "I'm from the United States, but I live in Lyon now. Thank you very much, have a nice day!",
                    "checkpoint": {
                        "kind": "comprehension",
                        "prompt": "What did we just learn about Lucas?",
                        "options": [
                            "He is from the United States and now lives in Lyon.",
                            "He is looking for the train station at night.",
                            "He works at the Saint-Paul bakery.",
                            "He doesn't want to speak any French.",
                        ],
                        "correctIndex": 0,
                        "explanation": "'Je viens des États-Unis' = I'm from the US; 'j'habite à Lyon maintenant' = I live in Lyon now.",
                    },
                },
                {
                    "speaker": "Réceptionniste",
                    "fr": "Bienvenue à Lyon alors ! Je vous en prie, bonne journée !",
                    "en": "Welcome to Lyon then! You're very welcome, have a great day!",
                },
            ],
        },
    },
    {
        "id": "u02-a0-gender-cafe",
        "unitNumber": 2,
        "cefr": "A0",
        "category": "Survival",
        "name": "Unit 2 · Gender, Articles & Café Survival",
        "description": "Masculine and feminine nouns, definite (le/la/l'/les) vs. indefinite (un/une/des) articles, c'est, and il y a.",
        "grammarBrief": (
            "Every French noun is masculine ('le / un') or feminine ('la / une'). Before a vowel or silent 'h', "
            "'le' and 'la' contract to 'l'' ('l'eau', 'l'hôtel'). Use 'il y a' for both 'there is' and 'there are'."
        ),
        "soundFocus": "Elision ('l'addition') and mandatory liaison between plural articles and vowel-initial nouns ('les‿amis' /le.za.mi/).",
        "examples": [
            {"fr": "la boulangerie · une boulangerie", "en": "the bakery · a bakery"},
            {"fr": "Il y a une pharmacie près d'ici ?", "en": "Is there a pharmacy near here?"},
        ],
        "lessonTitles": [
            "Gender, Articles & Places",
            "At the Café & Bakery Counter",
            "Water, Cards & Train Tickets",
        ],
    },
    {
        "id": "u03-a0-etre-avoir",
        "unitNumber": 3,
        "cefr": "A0",
        "category": "Grammar",
        "name": "Unit 3 · Être, Avoir & Negation",
        "description": "Core verbs être (to be) and avoir (to have), casual 'on' for 'we', feelings with avoir, and ne…pas negation.",
        "grammarBrief": (
            "'Être' and 'avoir' power half of beginner French—and become your past-tense helpers at A2. "
            "In everyday speech, 'on' replaces 'nous' for 'we' ('on est prêts'). Wrap the conjugated verb with 'ne ... pas' ('n' ... pas' before vowels) to negate."
        ),
        "soundFocus": "Contrast 'ils sont' (/il sɔ̃/, they are) with liaison 'ils‿ont' (/il.zɔ̃/, they have).",
        "examples": [
            {"fr": "J'ai faim, on est en avance.", "en": "I'm hungry, we're early."},
            {"fr": "Je n'ai pas le temps aujourd'hui.", "en": "I don't have time today."},
        ],
        "lessonTitles": [
            "Être, Avoir & Negation",
            "On = We & Everyday Needs",
            "Age, Feelings & Agreement",
        ],
    },
    {
        "id": "u04-a1-present-questions",
        "unitNumber": 4,
        "cefr": "A1",
        "category": "Everyday",
        "name": "Unit 4 · Everyday -er Verbs & Questions",
        "description": "Regular -er verbs (parler, habiter, travailler, chercher) and natural ways to ask questions in spoken French.",
        "grammarBrief": (
            "Over 80% of French verbs end in '-er'. Drop '-er' and add -e, -es, -e, -ons, -ez, -ent. "
            "Ask clean A1 questions with rising intonation ('Tu habites ici ?') or 'Est-ce que' ('Où est-ce que vous travaillez ?')."
        ),
        "soundFocus": "Four written endings (-e, -es, -e, -ent) are completely silent—'je parle, tu parles, il parle, ils parlent' sound 100% identical (/paʁl/)!",
        "examples": [
            {"fr": "Où est-ce que tu habites ?", "en": "Where do you live?"},
            {"fr": "Je travaille à distance le vendredi.", "en": "I work remotely on Fridays."},
        ],
        "lessonTitles": [
            "Regular -er Verbs & Spoken Questions",
            "Preferences, Habits & Frequency",
        ],
    },
    {
        "id": "u05-a1-city-movement",
        "unitNumber": 5,
        "cefr": "A1",
        "category": "Everyday",
        "name": "Unit 5 · Moving Around, Time & Places",
        "description": "Irregular verbs aller, venir, and prendre, mandatory contractions (au, aux, du, des, chez), clock time, and transit.",
        "grammarBrief": (
            "'À + le' always contracts to 'au' ('au bureau'), 'à + les' to 'aux', 'de + le' to 'du' ('près du métro'), and 'de + les' to 'des'. "
            "Use 'chez' + person/profession for someone's home or office ('chez moi', 'chez le médecin')."
        ),
        "soundFocus": "Oral vs. nasal vowels in transit words ('le train' /tʁɛ̃/, 'la gare' /ɡaʁ/, 'à droite' /dʁwat/).",
        "examples": [
            {"fr": "Je vais au marché à neuf heures.", "en": "I'm going to the market at nine o'clock."},
            {"fr": "Vous prenez la ligne quatre jusqu'à Châtelet.", "en": "Take line 4 to Châtelet."},
        ],
        "lessonTitles": [
            "Aller, Venir, Prendre & Clock Time",
            "Directions, Days & City Transit",
        ],
    },
    {
        "id": "u06-a1-modals-food",
        "unitNumber": 6,
        "cefr": "A1",
        "category": "Social",
        "name": "Unit 6 · Wants, Modals & Ordering Food",
        "description": "Modal verbs vouloir, pouvoir, devoir, and faire, polite requests, and partitive articles (du, de la, pas de).",
        "grammarBrief": (
            "Follow 'vouloir', 'pouvoir', and 'devoir' directly with an infinitive ('Je peux payer par carte ?'). "
            "For unspecified food quantities ('some'), French requires 'du / de la / de l' / des'—which all collapse to 'de / d'' after negation ('pas de sucre')."
        ),
        "soundFocus": "Vowel shift inside modal stems: 'je veux / ils veulent' (/ø/ vs /œ/) vs. 'nous voulons' (/u/).",
        "examples": [
            {"fr": "Je voudrais un café allongé, s'il vous plaît.", "en": "I'd like an americano, please."},
            {"fr": "Je ne prends pas de sucre.", "en": "I don't take any sugar."},
        ],
        "lessonTitles": [
            "Modals, Partitives & Carafe d'eau",
            "Bistro, Shopping & Hotel Requests",
        ],
    },
    {
        "id": "u07-a1-daily-reflexives",
        "unitNumber": 7,
        "cefr": "A1",
        "category": "Everyday",
        "name": "Unit 7 · Routines, Family & Possessives",
        "description": "Possessive adjectives (mon/ma/mes), reflexive daily-routine verbs (se lever, se coucher), and weather expressions.",
        "grammarBrief": (
            "Possessives ('mon / ma / mes') agree with the thing owned, NOT the owner ('son frère' = his OR her brother)! "
            "Before a feminine noun starting with a vowel, 'ma/ta/sa' switch to 'mon/ton/son' for smooth pronunciation ('mon amie')."
        ),
        "soundFocus": "Fluid resyllabification (enchaînement) in reflexives: 'je me lève' (/ʒəm.lɛv/) and 'mon‿amie' (/mɔ̃.na.mi/).",
        "examples": [
            {"fr": "Je me lève tôt la semaine.", "en": "I get up early on weekdays."},
            {"fr": "C'est mon amie d'enfance.", "en": "She's my childhood friend."},
        ],
        "lessonTitles": [
            "Possessives, Reflexives & Weather",
            "Family, Regular -ir Verbs & Adjectives",
        ],
    },
    {
        "id": "u08-a2-futur-proche",
        "unitNumber": 8,
        "cefr": "A2",
        "category": "Social",
        "name": "Unit 8 · Near Future & Making Plans",
        "description": "Futur proche (aller + infinitive), impersonal il faut, proposing plans, accepting, and politely declining.",
        "grammarBrief": (
            "Talk about upcoming plans immediately with present-tense 'aller' + infinitive ('On va dîner ensemble ce soir'). "
            "Negate the helper verb 'aller': 'Je ne vais pas sortir ce soir.' Use 'Il faut + infinitive' for general necessity ('We/you need to...')."
        ),
        "soundFocus": "Natural linking in 'on va aller' and conversational contractions when proposing plans.",
        "examples": [
            {"fr": "On va boire un verre après le travail ?", "en": "Shall we grab a drink after work?"},
            {"fr": "Il faut réserver une table pour samedi.", "en": "We need to book a table for Saturday."},
        ],
    },
    {
        "id": "u09-a2-passe-avoir",
        "unitNumber": 9,
        "cefr": "A2",
        "category": "Grammar",
        "name": "Unit 9 · Past Events I (Passé composé + avoir)",
        "description": "Narrating completed past actions with avoir + regular (-é, -i, -u) and high-frequency irregular past participles.",
        "grammarBrief": (
            "French uses the two-word 'passé composé' for both 'I ate' and 'I have eaten': present 'avoir' + past participle "
            "(-er -> -é, -ir -> -i, -re -> -u; irregulars: fait, pris, eu, été, vu, mis, dit). Negation wraps 'avoir': 'Je n'ai pas compris.'"
        ),
        "soundFocus": "Hearing the tense difference between 'j'achète' (/ʒa.ʃɛt/, present) and 'j'ai acheté' (/ʒe aʃ.te/, past).",
        "examples": [
            {"fr": "J'ai pris le métro ce matin.", "en": "I took the subway this morning."},
            {"fr": "Désolé, je n'ai pas vu ton message.", "en": "Sorry, I didn't see your message."},
        ],
    },
    {
        "id": "u10-a2-passe-etre-pronouns",
        "unitNumber": 10,
        "cefr": "A2",
        "category": "Grammar",
        "name": "Unit 10 · Past Events II (être) & Object Pronouns",
        "description": "Passé composé with être for movement & reflexive verbs, plus direct/indirect pronouns (le, la, les, lui, leur, y, en).",
        "grammarBrief": (
            "Core movement/change-of-state verbs (aller, venir, arriver, partir, rentrer, rester, tomber, naître) and ALL reflexive verbs "
            "use 'être' in the past ('elle est partie'). Object pronouns sit BEFORE the verb ('Je le vois', 'J'y vais', 'Je lui ai parlé')."
        ),
        "soundFocus": "Elision and liaison in pre-verbal pronoun clusters: 'j'y vais' (/ʒi vɛ/), 'il m'en parle' (/il mɑ̃ paʁl/).",
        "examples": [
            {"fr": "Elle est arrivée hier soir.", "en": "She arrived last night."},
            {"fr": "Tu connais ce café ? Oui, j'y vais souvent.", "en": "Do you know that café? Yes, I go there often."},
        ],
    },
    {
        "id": "u11-a2-imparfait-stories",
        "unitNumber": 11,
        "cefr": "A2",
        "category": "Everyday",
        "name": "Unit 11 · Imparfait vs. Passé composé & Health",
        "description": "Setting scenes, past habits ('used to'), and ongoing states with imparfait vs. single events, plus pharmacy/doctor French.",
        "grammarBrief": (
            "Take the 'nous' present stem (nous parl-ons -> parl-) and add -ais, -ais, -ait, -ions, -iez, -aient (only 'être' has an irregular stem: ét-). "
            "Use 'imparfait' for background/weather/habits ('il pleuvait') and 'passé composé' for the event that happened ('quand je suis sorti')."
        ),
        "soundFocus": "Contrast close-mid /e/ in 'j'ai mangé' (one event) with open-mid /ɛ/ in 'je mangeais' (habit/ongoing); -ais/-ait/-aient sound identical!",
        "examples": [
            {"fr": "Quand j'étais petit, j'habitais à Lyon.", "en": "When I was little, I lived in Lyon."},
            {"fr": "J'ai mal à la gorge depuis hier.", "en": "I've had a sore throat since yesterday."},
        ],
    },
    {
        "id": "u12-a2-connectors-nuance",
        "unitNumber": 12,
        "cefr": "A2",
        "category": "Social",
        "name": "Unit 12 · Connectors, Comparisons & Polite Conditional",
        "description": "Linking ideas smoothly (parce que, donc, pourtant, pendant que), comparisons, 'depuis' + present, and polite conditional.",
        "grammarBrief": (
            "Connect clauses like an A2 speaker with 'parce que' (because), 'donc' (so), 'pourtant' (yet/however), and 'pendant que' (while). "
            "Watch the #1 English trap: ongoing states with 'depuis' use PRESENT tense in French ('J'apprends le français depuis six mois' = I have been learning...)."
        ),
        "soundFocus": "Smooth multi-clause phrasing and pitch continuation across discourse connectors.",
        "examples": [
            {"fr": "J'apprends le français depuis trois mois.", "en": "I've been learning French for three months."},
            {"fr": "Tu pourrais m'envoyer l'adresse, s'il te plaît ?", "en": "Could you send me the address, please?"},
        ],
    },
]

UNIT_BY_ID: dict[str, dict[str, Any]] = {u["id"]: u for u in CURRICULUM_UNITS}


def normalize_apostrophes(text: str) -> str:
    return re.sub(r"[’ʼ`]", "'", text)


def strip_accents(text: str) -> str:
    """Strip diacritics and normalize French ligatures for accent-insensitive matching."""
    cleaned = normalize_apostrophes(text)
    cleaned = (
        cleaned.replace("œ", "oe")
        .replace("Œ", "OE")
        .replace("æ", "ae")
        .replace("Æ", "AE")
    )
    decomposed = unicodedata.normalize("NFD", cleaned)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def to_speakable_french(text: str) -> str:
    """Convert displayed French UI text into a full, natural speakable utterance without dropping segments."""
    s = normalize_apostrophes(str(text or ""))
    s = re.sub(r"\b([A-Za-zÀ-ÖØ-öø-ÿŒœ]+)\(ne\)", r"\1, \1ne", s)
    s = re.sub(r"\((?:e|s|es)\)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*\([^)]*\)", "", s)
    s = s.replace("«", "").replace("»", "").replace("‿", " ")
    s = re.sub(r"\bne\s*(?:…|\.{2,})\s*", "ne ", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:…|\.{3,})", ".", s)
    s = re.sub(r"([.!?])\s*[·/—→]+\s*", r"\1 ", s)
    s = re.sub(r"\s*[·/—→]+\s*", ", ", s)
    s = re.sub(r"\s+([!?:;,.])", r"\1", s)
    s = re.sub(r",(\s*,)+", ",", s)
    s = re.sub(r"\.(\s*\.)+", ".", s)
    s = re.sub(r",\s*\.", ".", s)
    return re.sub(r"\s+", " ", s).strip()


def canonical_audio_key(text: str) -> str:
    """Return canonical lowercase key for looking up pre-generated neural French audio clips."""
    return to_speakable_french(text).lower()


_ENGLISH_QUIZ_OPTION_RE = re.compile(
    r"(=|/[^/]+/|\b(?:the|and|always|before|after|because|must|not|this|every|takes|small|straight|ahead|minutes|from|now|grammatical|subject)\b)",
    re.IGNORECASE,
)


def is_speakable_french_option(text: str) -> bool:
    """Return True when a quiz/checkpoint option is a speakable French utterance rather than an English meta-answer."""
    s = str(text or "").strip()
    if not s:
        return False
    return not bool(_ENGLISH_QUIZ_OPTION_RE.search(s))


def short_french_label(item: dict[str, Any]) -> str:
    """Return the primary French label displayed on Match Pairs tiles (matching shortFrenchLabel in index.html)."""
    raw = (
        item.get("articlePair")
        if item.get("kind") == "noun" and item.get("articlePair")
        else item.get("french", "")
    )
    return str(raw or "").split("·")[0].split("—")[0].strip()



def normalize_cefr(raw_cefr: Any, default: str = "A1") -> str:
    if not isinstance(raw_cefr, str) or not raw_cefr.strip():
        return default
    cleaned = raw_cefr.strip().upper()
    if cleaned.startswith("A0"):
        return "A0"
    if cleaned.startswith("A1"):
        return "A1"
    if cleaned.startswith("A2"):
        return "A2"
    return default


def normalize_kind(raw_kind: Any, default: str = "phrase") -> str:
    if not isinstance(raw_kind, str) or not raw_kind.strip():
        return default
    cleaned = raw_kind.strip().lower()
    if cleaned in VALID_KINDS:
        return cleaned
    mapping = {
        "subst": "noun",
        "nom": "noun",
        "verbe": "verb",
        "idiom": "phrase",
        "expression": "phrase",
        "intj": "phrase",
        "grammar": "pattern",
        "structure": "pattern",
        "sentence": "pattern",
    }
    return mapping.get(cleaned, default)


def normalize_category(raw_cat: Any, default: str = "Everyday") -> str:
    if not isinstance(raw_cat, str) or not raw_cat.strip():
        return default
    cleaned = raw_cat.strip()
    for valid in VALID_CATEGORIES:
        if cleaned.lower() == valid.lower():
            return valid
    return default


def normalize_gender(raw_gender: Any) -> str | None:
    if raw_gender is None:
        return None
    cleaned = str(raw_gender).strip().lower()
    if cleaned in {"m", "masc", "masculine", "m."}:
        return "m"
    if cleaned in {"f", "fem", "feminine", "f."}:
        return "f"
    if cleaned in {"pl", "plural", "mpl", "fpl"}:
        return "pl"
    return None


def strip_leading_article(french: str) -> str:
    cleaned = normalize_apostrophes(french.strip())
    cleaned = re.sub(r"\s*·.*$", "", cleaned).strip()
    cleaned = re.sub(r",\s*(?:l'|le |la |les |un |une |des ).*$", "", cleaned, flags=re.IGNORECASE).strip()
    for prefix in ("l'", "le ", "la ", "les ", "un ", "une ", "des "):
        if cleaned.lower().startswith(prefix):
            return cleaned[len(prefix) :].strip()
    return cleaned


def needs_elision(lemma: str) -> bool:
    low = lemma.strip().lower()
    if not low:
        return False
    if low[0] in VOWEL_ELISION_CHARS:
        return True
    return any(low.startswith(pref) for pref in MUTE_H_PREFIXES)


def build_article_pair(french_noun: str, gender: str | None) -> str | None:
    """Build 'la boulangerie · une boulangerie' or 'l'hôtel · un hôtel' for noun cards."""
    if gender not in {"m", "f", "pl"}:
        return None
    lemma = strip_leading_article(french_noun)
    if not lemma:
        return None
    if gender == "pl":
        return f"les {lemma} · des {lemma}"
    def_art = "l'" if needs_elision(lemma) else ("le " if gender == "m" else "la ")
    indef_art = "un " if gender == "m" else "une "
    return f"{def_art}{lemma} · {indef_art}{lemma}"


def make_stable_id(prefix: str, french: str) -> str:
    """Create a deterministic ID from prefix + normalized French text so pack rebuilds preserve user progress."""
    norm = re.sub(r"\s+", " ", normalize_apostrophes(french.strip().lower()))
    digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:10]
    clean_prefix = re.sub(r"[^a-z0-9]+", "", prefix.lower()) or "clarte"
    return f"{clean_prefix}-{digest}"


def tokenize_builder(sentence: str) -> list[str]:
    """Split a French sentence into tap-friendly word/elision tiles."""
    cleaned = re.sub(r"\s+", " ", normalize_apostrophes(sentence.strip()))
    if not cleaned:
        return []
    return cleaned.split(" ")


def pick_cloze_word(french: str) -> str:
    """Choose the most informative French token for default cloze blanking."""
    cleaned = normalize_apostrophes(re.sub(r"\s*·.*$", "", french.strip()))
    tokens = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿŒœ]+(?:'[A-Za-zÀ-ÖØ-öø-ÿŒœ]+)?", cleaned)
    if not tokens:
        return cleaned
    expanded: list[str] = []
    for tok in tokens:
        if "'" in tok and len(tok.split("'", 1)[1]) >= 2:
            expanded.append(tok.split("'", 1)[1])
        else:
            expanded.append(tok)
    content = [t for t in expanded if t.lower() not in FRENCH_STOPWORDS and len(t) >= 2]
    candidates = content or expanded
    return max(candidates, key=lambda t: (len(t), -candidates.index(t)))


def build_default_cloze(sentence: str, target_french: str) -> tuple[str, str]:
    """Blank out a key word of `target_french` inside `sentence` using Unicode-aware boundaries."""
    sent = normalize_apostrophes(sentence.strip())
    target = pick_cloze_word(target_french)
    if target:
        pattern = re.compile(
            rf"(?<![A-Za-zÀ-ÖØ-öø-ÿŒœ]){re.escape(target)}(?![A-Za-zÀ-ÖØ-öø-ÿŒœ])",
            re.IGNORECASE,
        )
        match = pattern.search(sent)
        if match:
            matched = match.group(0)
            return sent[: match.start()] + "___" + sent[match.end() :], matched

    tokens = tokenize_builder(sent)
    if len(tokens) >= 2:
        last_clean = re.sub(r"[.!?]+$", "", tokens[-1])
        punct = tokens[-1][len(last_clean) :]
        if last_clean:
            return " ".join(tokens[:-1] + [f"___{punct}"]), last_clean
    return f"{sent} (___)", target or sent


def normalize_dialogues(
    entry: dict[str, Any],
    fallback_fr: str,
    fallback_en: str,
) -> list[dict[str, Any]]:
    raw = entry.get("dialogues")
    out: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for dlg in raw:
            if not isinstance(dlg, dict) or not isinstance(dlg.get("lines"), list):
                continue
            lines: list[dict[str, str]] = []
            for line in dlg["lines"]:
                if not isinstance(line, dict):
                    continue
                fr_text = str(line.get("fr") or line.get("text") or "").strip()
                en_text = str(line.get("en") or line.get("translation") or "").strip()
                if fr_text:
                    lines.append({
                        "speaker": str(line.get("speaker") or "Locuteur").strip(),
                        "fr": normalize_apostrophes(fr_text),
                        "en": en_text or fallback_en,
                    })
            if lines:
                out.append({
                    "context": str(dlg.get("context") or "Everyday Context").strip(),
                    "lines": lines,
                })
    if not out:
        out.append({
            "context": "In Context",
            "lines": [
                {
                    "speaker": "Camille",
                    "fr": normalize_apostrophes(fallback_fr),
                    "en": fallback_en,
                }
            ],
        })
    return out


def normalize_verb_mini(raw_verb: Any) -> dict[str, Any] | None:
    if not isinstance(raw_verb, dict):
        return None
    infinitive = str(raw_verb.get("infinitive") or "").strip()
    tense = str(raw_verb.get("tense") or "Présent").strip()
    forms = raw_verb.get("forms")
    if not infinitive or not isinstance(forms, dict) or not forms:
        return None
    clean_forms = {str(k).strip(): normalize_apostrophes(str(v).strip()) for k, v in forms.items() if str(v).strip()}
    if not clean_forms:
        return None
    return {
        "infinitive": infinitive,
        "gloss": str(raw_verb.get("gloss") or "").strip(),
        "tense": tense,
        "forms": clean_forms,
    }


TAG_ALIASES: dict[str, str] = {
    "travel": "travel",
    "transit": "travel",
    "hotel": "travel",
    "airport": "travel",
    "directions": "travel",
    "dining": "dining",
    "food": "dining",
    "cafe": "dining",
    "café": "dining",
    "restaurant": "dining",
    "market": "dining",
    "conversation": "conversation",
    "conversations": "conversation",
    "social": "conversation",
    "smalltalk": "conversation",
    "greetings": "conversation",
    "daily": "daily",
    "everyday": "daily",
    "routine": "daily",
    "shopping": "daily",
    "home": "daily",
    "work": "daily",
    "health": "health",
    "pharmacy": "health",
    "emergency": "health",
    "help": "health",
}


def normalize_tags(
    raw_tags: Any,
    *,
    french: str = "",
    english: str = "",
    unit_id: str = "",
    category: str = "",
) -> list[str]:
    """Normalize explicit scenario tags or infer practical tags from card content."""
    tags: list[str] = []
    if isinstance(raw_tags, (list, tuple)):
        for raw_t in raw_tags:
            key = str(raw_t or "").strip().lower()
            mapped = TAG_ALIASES.get(key)
            if mapped and mapped in VALID_SCENARIO_TAGS and mapped not in tags:
                tags.append(mapped)

    if tags:
        return tags

    haystack = f"{french} {english} {unit_id}".lower()
    if any(
        kw in haystack
        for kw in (
            "mal à", "fièvre", "gorge", "pharmacie", "médecin", "allergique",
            "besoin d'aide", "urgence", "secours", "perdu",
        )
    ):
        tags.append("health")
    if any(
        kw in haystack
        for kw in (
            "hôtel", "hotel", "train", "métro", "subway", "gare", "quai", "billet",
            "ticket", "aller-retour", "rue", "droite", "gauche", "tout droit",
            "aéroport", "réservation", "valise", "correspondance", "composter",
            "vélo", "à pied", "toilettes", "sortie", "corse", "voyage",
        )
    ):
        tags.append("travel")
    if any(
        kw in haystack
        for kw in (
            "café", "boulangerie", "croissant", "baguette", "addition", "emporter",
            "eau", "pain", "soupe", "sucre", "carafe", "végétarien", "délicieux",
            "manger", "boire", "boire un verre", "faim", "soif", "restaurant", "table",
        )
    ):
        tags.append("dining")
    if any(
        kw in haystack
        for kw in (
            "bonjour", "bonsoir", "salut", "enchanté", "m'appelle", "s'il vous plaît",
            "merci", "répéter", "au revoir", "comprends", "parler", "ça te dit",
            "avec plaisir", "ton message", "t'appeler", "parce que", "pourrais",
        )
    ) or category == "Social":
        tags.append("conversation")

    if not tags or any(
        kw in haystack
        for kw in (
            "habite", "travaille", "appartement", "quartier", "podcast", "acheter",
            "courses", "essayer", "taille", "lève", "couche", "manteau", "famille",
            "frère", "sœur", "parents", "météo", "temps fait-il", "matin",
        )
    ):
        if "daily" not in tags:
            tags.append("daily")

    return tags or ["daily"]


def normalize_item(
    raw: dict[str, Any],
    *,
    default_unit_id: str = "u01-a0-bonjour",
    default_cefr: str = "A1",
    id_prefix: str = "clarte",
    pack_id: str | None = None,
) -> dict[str, Any] | None:
    """Normalize a raw or partial dictionary into a schema-valid Clarté card."""
    if not isinstance(raw, dict):
        return None

    french_raw = raw.get("french") or raw.get("phrase") or raw.get("word")
    english_raw = raw.get("english") or raw.get("translation") or raw.get("definition")
    if not isinstance(french_raw, str) or not french_raw.strip():
        return None
    if not isinstance(english_raw, str) or not english_raw.strip():
        return None

    french = re.sub(r"\s+", " ", normalize_apostrophes(french_raw.strip()))
    english = re.sub(r"\s+", " ", english_raw.strip())

    unit_id = str(raw.get("unitId") or pack_id or default_unit_id).strip()
    unit_meta = UNIT_BY_ID.get(unit_id)
    inferred_cefr = unit_meta["cefr"] if unit_meta else default_cefr
    inferred_cat = unit_meta["category"] if unit_meta else "Everyday"

    cefr = normalize_cefr(raw.get("cefr"), default=inferred_cefr)
    kind = normalize_kind(raw.get("kind"), default="phrase")
    category = normalize_category(raw.get("category"), default=inferred_cat)
    gender = normalize_gender(raw.get("gender"))
    if kind == "noun" and gender is None:
        low_fr = french.lower()
        if low_fr.startswith(("la ", "une ")):
            gender = "f"
        elif low_fr.startswith(("les ", "des ")):
            gender = "pl"
        else:
            gender = "m"

    article_pair_raw = raw.get("articlePair")
    if isinstance(article_pair_raw, str) and article_pair_raw.strip():
        article_pair: str | None = normalize_apostrophes(article_pair_raw.strip())
    elif kind == "noun":
        article_pair = build_article_pair(french, gender)
    else:
        article_pair = None

    item_id = str(raw.get("id") or make_stable_id(id_prefix, french)).strip()

    ipa_raw = str(raw.get("ipa") or "").strip()
    if ipa_raw and not (ipa_raw.startswith("/") or ipa_raw.startswith("[")):
        ipa = f"/{ipa_raw}/"
    else:
        ipa = ipa_raw or "/.../"

    display_fr = article_pair if (kind == "noun" and article_pair) else french
    speech_default = to_speakable_french(display_fr)
    raw_speech = str(raw.get("speechText") or "").strip()
    speech_text = to_speakable_french(raw_speech) if raw_speech else speech_default

    pronunciation_tip = str(
        raw.get("pronunciationTip")
        or "Listen for silent final consonants and smooth linking between article and noun."
    ).strip()
    grammar_note = str(
        raw.get("grammarNote")
        or f"Core {cefr} {kind}: '{french}' expresses '{english}'."
    ).strip()
    pitfall = str(
        raw.get("pitfall")
        or "Watch French gender/article agreement and avoid word-for-word English phrasing."
    ).strip()

    dialogues = normalize_dialogues(raw, speech_text, english)
    first_dlg_line = dialogues[0]["lines"][-1]

    builder_source_fr = first_dlg_line["fr"] if kind == "noun" and len(tokenize_builder(french)) < 3 else speech_text
    builder_source_en = first_dlg_line["en"] if builder_source_fr != speech_text else english

    builder_prompt = str(raw.get("builderPrompt") or builder_source_en).strip()
    raw_tokens = raw.get("builderTokens")
    if isinstance(raw_tokens, list) and len(raw_tokens) >= 2:
        builder_tokens = [normalize_apostrophes(str(t).strip()) for t in raw_tokens if str(t).strip()]
    else:
        builder_tokens = tokenize_builder(builder_source_fr)
        if len(builder_tokens) < 2:
            builder_tokens = tokenize_builder(f"C'est {speech_text}.")
            builder_prompt = f"It is / That's: {english}"

    raw_distractors = raw.get("builderDistractors")
    if isinstance(raw_distractors, list) and raw_distractors:
        seen_distractors = {t.lower() for t in builder_tokens}
        builder_distractors = []
        for d in raw_distractors:
            cand = normalize_apostrophes(str(d).strip())
            if cand and cand.lower() not in seen_distractors:
                seen_distractors.add(cand.lower())
                builder_distractors.append(cand)
    else:
        builder_distractors = []
    if not builder_distractors:
        token_set = {t.lower() for t in builder_tokens}
        builder_distractors = [c for c in ("la", "le", "pas", "de") if c not in token_set][:2]

    cloze_sentence = normalize_apostrophes(str(raw.get("clozeSentence") or "").strip())
    cloze_answer = normalize_apostrophes(str(raw.get("clozeAnswer") or "").strip())
    if not cloze_sentence or "___" not in cloze_sentence or not cloze_answer:
        cloze_sentence, cloze_answer = build_default_cloze(first_dlg_line["fr"], speech_text)

    raw_accepted = raw.get("clozeAccepted")
    if isinstance(raw_accepted, list) and raw_accepted:
        cloze_accepted = [normalize_apostrophes(str(a).strip()) for a in raw_accepted if str(a).strip()]
    else:
        cloze_accepted = [cloze_answer]
    if cloze_answer not in cloze_accepted:
        cloze_accepted.insert(0, cloze_answer)

    cloze_hint = str(
        raw.get("clozeHint")
        or f"{len(cloze_answer)}-letter French word ({english})."
    ).strip()

    quiz_prompt = str(
        raw.get("quizPrompt")
        or f"How do you naturally say '{english}' in {cefr} French?"
    ).strip()

    raw_options = raw.get("quizOptions")
    if isinstance(raw_options, list) and len(raw_options) >= 4:
        quiz_options = [normalize_apostrophes(str(o).strip()) for o in raw_options[:4]]
        quiz_correct_index = raw.get("quizCorrectIndex", 0)
        if not isinstance(quiz_correct_index, int) or not (0 <= quiz_correct_index < 4):
            quiz_correct_index = 0
    else:
        quiz_options = [
            speech_text,
            f"Je suis {strip_leading_article(speech_text)}",
            f"Pour {strip_leading_article(speech_text)} maintenant",
            f"Avec le {strip_leading_article(speech_text)} pas",
        ]
        quiz_correct_index = 0

    raw_explanations = raw.get("quizExplanations")
    if isinstance(raw_explanations, list) and len(raw_explanations) >= 4:
        quiz_explanations = [str(e).strip() for e in raw_explanations[:4]]
    else:
        quiz_explanations = [
            f"Correct: idiomatic {cefr} French matching '{english}'.",
            "Incorrect verb/structure choice for this meaning.",
            "Preposition calque from English that does not fit here.",
            "Broken French word order and article mismatch.",
        ]

    verb_mini = normalize_verb_mini(raw.get("verbMini"))
    tags = normalize_tags(
        raw.get("tags"),
        french=french,
        english=english,
        unit_id=unit_id,
        category=category,
    )

    item: dict[str, Any] = {
        "id": item_id,
        "unitId": unit_id,
        "cefr": cefr,
        "kind": kind,
        "category": category,
        "tags": tags,
        "french": french,
        "english": english,
        "ipa": ipa,
        "speechText": speech_text,
        "gender": gender,
        "articlePair": article_pair,
        "pronunciationTip": pronunciation_tip,
        "grammarNote": grammar_note,
        "pitfall": pitfall,
        "verbMini": verb_mini,
        "dialogues": dialogues,
        "builderPrompt": builder_prompt,
        "builderTokens": builder_tokens,
        "builderDistractors": builder_distractors,
        "clozeSentence": cloze_sentence,
        "clozeAnswer": cloze_answer,
        "clozeAccepted": cloze_accepted,
        "clozeHint": cloze_hint,
        "quizPrompt": quiz_prompt,
        "quizOptions": quiz_options,
        "quizCorrectIndex": quiz_correct_index,
        "quizExplanations": quiz_explanations,
    }
    if pack_id or raw.get("packId"):
        item["packId"] = str(pack_id or raw["packId"])
    if raw.get("source"):
        item["source"] = str(raw["source"])
    return item


def validate_mini_story(story: Any, unit_id: str = "") -> list[str]:
    """Validate optional unit-level Duolingo-style Mini-Story schema."""
    prefix = f"unit '{unit_id}' miniStory" if unit_id else "miniStory"
    if not isinstance(story, dict):
        return [f"{prefix} must be an object"]
    errors: list[str] = []
    for req_field in ("id", "title", "context"):
        val = story.get(req_field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{prefix}.{req_field} must be a non-empty string")
    beats = story.get("beats")
    if not isinstance(beats, list) or len(beats) < 4:
        errors.append(f"{prefix}.beats must be a list of at least 4 story beats")
        return errors

    checkpoint_count = 0
    for b_i, beat in enumerate(beats):
        if not isinstance(beat, dict):
            errors.append(f"{prefix}.beats[{b_i}] must be an object")
            continue
        for bf in ("speaker", "fr", "en"):
            bval = beat.get(bf)
            if not isinstance(bval, str) or not bval.strip():
                errors.append(f"{prefix}.beats[{b_i}].{bf} must be a non-empty string")
        cp = beat.get("checkpoint")
        if cp is not None:
            checkpoint_count += 1
            if not isinstance(cp, dict):
                errors.append(f"{prefix}.beats[{b_i}].checkpoint must be an object")
                continue
            if cp.get("kind") not in VALID_CHECKPOINT_KINDS:
                errors.append(
                    f"{prefix}.beats[{b_i}].checkpoint.kind must be one of {VALID_CHECKPOINT_KINDS}"
                )
            if not isinstance(cp.get("prompt"), str) or not cp["prompt"].strip():
                errors.append(f"{prefix}.beats[{b_i}].checkpoint.prompt must be a non-empty string")
            opts = cp.get("options")
            if (
                not isinstance(opts, list)
                or len(opts) != 4
                or not all(isinstance(o, str) and o.strip() for o in opts)
                or len(set(opts)) < 4
            ):
                errors.append(
                    f"{prefix}.beats[{b_i}].checkpoint.options must be 4 distinct non-empty strings"
                )
            c_idx = cp.get("correctIndex")
            if isinstance(c_idx, bool) or not isinstance(c_idx, int) or not (0 <= c_idx < 4):
                errors.append(f"{prefix}.beats[{b_i}].checkpoint.correctIndex must be an integer 0..3")
            if not isinstance(cp.get("explanation"), str) or not cp["explanation"].strip():
                errors.append(f"{prefix}.beats[{b_i}].checkpoint.explanation must be a non-empty string")

    if checkpoint_count < 2:
        errors.append(f"{prefix} must include at least 2 interactive checkpoints")
    return errors


def validate_unit_meta(unit: dict[str, Any]) -> list[str]:
    """Validate a curriculum unit entry in CURRICULUM_UNITS / manifest['units']."""
    errors: list[str] = []
    uid = str(unit.get("id") or "<missing-unit-id>")
    for req in ("id", "cefr", "category", "name", "description", "grammarBrief", "soundFocus"):
        val = unit.get(req)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Unit '{uid}' missing non-empty string '{req}'")
    if unit.get("cefr") not in VALID_CEFR:
        errors.append(f"Unit '{uid}' has invalid cefr '{unit.get('cefr')}'")
    if unit.get("category") not in VALID_CATEGORIES:
        errors.append(f"Unit '{uid}' has invalid category '{unit.get('category')}'")
    lesson_titles = unit.get("lessonTitles")
    if lesson_titles is not None:
        if not isinstance(lesson_titles, list) or not lesson_titles or any(
            not isinstance(t, str) or not t.strip() for t in lesson_titles
        ):
            errors.append(f"Unit '{uid}' lessonTitles must be a non-empty list of strings")
    if unit.get("miniStory") is not None:
        errors.extend(validate_mini_story(unit["miniStory"], unit_id=uid))
    return errors


def validate_item(item: dict[str, Any]) -> list[str]:
    """Return a list of schema validation errors (empty list if completely valid)."""
    errors: list[str] = []
    required_str_fields = (
        "id",
        "unitId",
        "cefr",
        "kind",
        "category",
        "french",
        "english",
        "ipa",
        "speechText",
        "pronunciationTip",
        "grammarNote",
        "pitfall",
        "builderPrompt",
        "clozeSentence",
        "clozeAnswer",
        "clozeHint",
        "quizPrompt",
    )
    for field in required_str_fields:
        val = item.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Missing or empty string field '{field}'")

    if item.get("cefr") not in VALID_CEFR:
        errors.append(f"Invalid cefr '{item.get('cefr')}' (expected one of {VALID_CEFR})")
    if item.get("kind") not in VALID_KINDS:
        errors.append(f"Invalid kind '{item.get('kind')}' (expected one of {VALID_KINDS})")
    if item.get("category") not in VALID_CATEGORIES:
        errors.append(f"Invalid category '{item.get('category')}' (expected one of {VALID_CATEGORIES})")
    if item.get("gender") not in VALID_GENDERS:
        errors.append(f"Invalid gender '{item.get('gender')}'")

    tags = item.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or not tags:
            errors.append("tags must be a non-empty list when present")
        elif len(set(tags)) != len(tags) or any(t not in VALID_SCENARIO_TAGS for t in tags):
            errors.append(f"tags must be unique values from {VALID_SCENARIO_TAGS}")

    if item.get("kind") == "noun":
        if item.get("gender") not in {"m", "f", "pl"}:
            errors.append("Noun cards must specify gender ('m', 'f', or 'pl')")
        if not isinstance(item.get("articlePair"), str) or not item["articlePair"].strip():
            errors.append("Noun cards must include a non-empty 'articlePair'")

    speech_val = item.get("speechText")
    if isinstance(speech_val, str) and ("·" in speech_val or "/" in speech_val):
        errors.append("speechText must be a clean speakable utterance without '·' or '/'")

    if isinstance(item.get("clozeSentence"), str) and "___" not in item["clozeSentence"]:
        errors.append("clozeSentence must contain '___' blank placeholder")

    accepted = item.get("clozeAccepted")
    if not isinstance(accepted, list) or not accepted:
        errors.append("clozeAccepted must be a non-empty list")

    tokens = item.get("builderTokens")
    if not isinstance(tokens, list) or len(tokens) < 2:
        errors.append("builderTokens must be a list of at least 2 tokens")

    opts = item.get("quizOptions")
    if not isinstance(opts, list) or len(opts) != 4 or len(set(opts)) < 4:
        errors.append("quizOptions must be a list of 4 distinct strings")

    idx = item.get("quizCorrectIndex")
    if not isinstance(idx, int) or not (0 <= idx < 4):
        errors.append("quizCorrectIndex must be an integer in 0..3")

    exps = item.get("quizExplanations")
    if not isinstance(exps, list) or len(exps) != 4:
        errors.append("quizExplanations must be a list of 4 strings")

    dlgs = item.get("dialogues")
    if not isinstance(dlgs, list) or not dlgs:
        errors.append("dialogues must be a non-empty list")
    else:
        for d_i, dlg in enumerate(dlgs):
            lines = dlg.get("lines") if isinstance(dlg, dict) else None
            if not isinstance(lines, list) or not lines:
                errors.append(f"dialogues[{d_i}] must contain non-empty 'lines'")
                continue
            for l_i, line in enumerate(lines):
                if not isinstance(line, dict) or not str(line.get("fr") or "").strip() or not str(line.get("en") or "").strip():
                    errors.append(f"dialogues[{d_i}].lines[{l_i}] must include non-empty 'fr' and 'en'")

    return errors


def score_richness(item: dict[str, Any]) -> int:
    score = len(item.get("grammarNote") or "") + len(item.get("pronunciationTip") or "")
    if item.get("verbMini"):
        score += 120
    if item.get("ipa") and item.get("ipa") != "/.../":
        score += 60
    score += 40 * len(item.get("dialogues") or [])
    return score


def dedupe_items(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate items by normalized (unitId, french) key, keeping the richest card."""
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for item in items:
        key = (
            str(item.get("unitId") or ""),
            re.sub(r"\s+", " ", normalize_apostrophes(str(item.get("french") or "").strip().lower())),
        )
        if not key[1]:
            continue
        if key not in by_key:
            by_key[key] = item
            order.append(key)
        elif score_richness(item) > score_richness(by_key[key]):
            by_key[key] = item
    return [by_key[k] for k in order]
