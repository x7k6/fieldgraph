"""Small, reproducible local text features. No trained model or network service."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
STOP = frozenset("""a an and are as at be been being but by can could did do does for from had has
have he her here him his how i if in into is it its me my of on or our out over she should so than
that the their them then there these they this those to us was we were what when where which who whom
whose why will with would you your about any tell please find show give related regarding much many""".split())


def tokens(text: str) -> list[str]:
    words = _WORD.findall(_CAMEL.sub(" ", unicodedata.normalize("NFKC", text)).casefold())
    return [word for word in words if word not in STOP and len(word) <= 80]


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    if len(word) > 5 and word.endswith("ing"):
        base = word[:-3]
        return base[:-1] if len(base) >= 3 and base[-1] == base[-2] else base
    return word


# A concept coordinate is shared even when two passages have no literal token
# in common. Word coordinates remain separate, so exact terms retain precision.
_GROUPS = {
    "cost": "cost price pricing budget spending expenditure expenses spend monetary financial funding finance funds",
    "purchase": "purchase acquire acquisition buy bought purchasing",
    "income": "income revenue earnings sales",
    "owner": "owner ownership responsible responsibility leader lead leads led coordinator maintainer stewardship",
    "deadline": "deadline due schedule scheduled scheduling timeline milestone timetable",
    "release": "release rollout deployment deploy deployed launch launching ship shipment publish delivery",
    "delay": "delay setback postpone postponement deferred slippage",
    "failure": "failure fault error issue problem defect malfunction bug",
    "repair": "repair fix mend restore restoration recovery",
    "performance": "performance speed latency throughput fast quick rapid velocity",
    "store": "store save persist persistence storage repository",
    "backup": "backup snapshot archive archival",
    "login": "login logon signin authenticate authenticated authentication credentials password",
    "privacy": "privacy confidential confidentiality private sensitive",
    "security": "security protection safeguard safety secure",
    "meeting": "meeting discussion sync appointment conference",
    "collaboration": "collaboration cooperation coordinate partnership partner teamwork",
    "customer": "customer client consumer buyer",
    "people": "person people staff personnel employee team workforce",
    "vehicle": "vehicle automobile car auto motorcar",
    "canine": "dog canine puppy hound",
    "feline": "cat feline kitten",
    "medical": "medical medicine clinical healthcare health",
    "doctor": "doctor physician clinician",
    "electricity": "power energy electricity electric battery voltage",
    "rain": "rain rainfall precipitation downpour shower pluviometer pluviometry",
    "temperature": "temperature thermal heat warmth thermometer warming warm thermometry",
    "discharge": "discharge streamflow flow outflow runoff flux",
    "river": "river creek stream channel tributary watercourse brook",
    "basin": "basin watershed catchment drainage",
    "marsh": "marsh wetland bog fen swamp mire",
    "level": "level depth stage elevation height altitude datum",
    "moisture": "moisture humidity wetness dampness saturation humid moist",
    "solar": "solar sunshine sunlight irradiance radiation shortwave light insolation",
    "sensor": "sensor instrument probe gauge gage recorder monitor detector instrumentation",
    "station": "station observatory site outpost",
    "observe": "observation observe measurement measure reading sample record monitor survey",
    "calibration": "calibration calibrate calibrated adjustment standardization crosscheck reference",
    "sediment": "sediment silt clay sand particulate turbidity suspended",
    "snow": "snow snowpack snowfall snowmelt snowfield",
    "tide": "tide tidal coastline coastal ocean marine estuary",
    "leak": "seepage leakage leak percolation infiltration",
    "drought": "drought dry dryness aridity arid",
    "frequency": "frequency rate cadence interval periodicity",
    "maintenance": "maintenance upkeep servicing service inspection inspect servicing",
}
_CONCEPTS: dict[str, set[str]] = {}
for _name, _aliases in _GROUPS.items():
    for _alias in _aliases.split():
        _CONCEPTS.setdefault(_stem(_alias), set()).add(_name)
_PHRASES = {
    "in charge": "owner", "go live": "release", "due date": "deadline", "how fast": "performance",
    "how soon": "deadline", "how often": "frequency", "sign in": "login", "log in": "login",
    "water level": "level", "ground water": "level", "water table": "level", "water flow": "discharge",
    "how hot": "temperature", "how cold": "temperature", "how deep": "level",
}


def embedding(text: str) -> dict[str, float]:
    counts: Counter[str] = Counter()
    for word in tokens(text):
        stem = _stem(word)
        counts["w:" + stem] += 1
        for concept in _CONCEPTS.get(stem, ()):
            counts["c:" + concept] += 1
    folded = " " + text.casefold() + " "
    for phrase, concept in _PHRASES.items():
        if phrase in folded:
            counts["c:" + concept] += 1
    if not counts:
        return {}
    weights = {key: (1.0 + math.log(counts[key])) * (1.15 if key.startswith("c:") else 1.0)
               for key in sorted(counts)}
    norm = math.sqrt(math.fsum(value * value for value in weights.values()))
    return {key: value / norm for key, value in weights.items()}


_WIKI = re.compile(r"\[\[([^\[\]\n|#]{1,80})(?:[|#][^\]\n]*)?\]\]")
_TAG = re.compile(r"(?<![\w#])#([^\W\d_][\w-]{1,49})")
_SYMBOL = re.compile(r"\b(?:def|class|function|const|let|var)\s+([A-Za-z_$][\w$]{0,63})")
_BACKTICK = re.compile(r"(?<!`)`([\w][\w.-]{1,59})`(?!`)")
_PROPER = re.compile(r"(?<!\w)(?:[A-Z][\w'-]*)(?:[ \t]+(?:(?:of|for|de)[ \t]+)?[A-Z][\w'-]*){0,4}")
_NAME_STOP = STOP | frozenset("""note notes overview observations evidence read reference field compare
check source evidence trail return raise no date station unit value none true false list use its review
joint accepted pass lower level network input the each introduction instead only see profile paired""".split())


def canonical(label: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


def entity_labels(text: str, kind: str) -> list[str]:
    """Prefer explicit links/symbols, then names, then a few literal subject terms."""
    candidates: dict[str, tuple[int, int, str]] = {}

    def add(label: str, priority: int, position: int) -> None:
        label = " ".join(label.strip(" \t.,:;|`#").split())
        key = canonical(label)
        if not (2 <= len(label) <= 80) or key in _NAME_STOP or not any(c.isalpha() for c in label):
            return
        item = (priority, position, label)
        if key not in candidates or item < candidates[key]:
            candidates[key] = item

    for pattern in (_WIKI, _TAG, _BACKTICK):
        for match in pattern.finditer(text):
            add(match[1], 0, match.start())
    if kind in ("py", "js"):
        for match in _SYMBOL.finditer(text):
            add(match[1], 0, match.start())
    for match in _PROPER.finditer(text):
        words = match[0].split()
        while words and words[0].casefold() in STOP:
            words.pop(0)
        if words:
            add(" ".join(words), 1 if len(words) > 1 else 2, match.start())
    if not candidates:
        words = [w for w in _WORD.findall(text) if 3 <= len(w) <= 36 and w.isalpha()
                 and w.casefold() not in _NAME_STOP]
        frequencies = Counter(map(str.casefold, words))
        for index, word in enumerate(words):
            add(word, -frequencies[word.casefold()], index)
        return [label for _, _, label in sorted(candidates.values())[:3]]
    return [label for _, _, label in sorted(candidates.values())[:8]]


def best_excerpt(text: str, query_vector: dict[str, float]) -> str:
    # Select a literal line/sentence of the cited chunk. For a giant line,
    # consider overlapping bounded windows so a late matching word isn't lost.
    parts = []
    for part in re.split(r"(?<=[.!?])\s+|[\r\n]+", text):
        part = part.strip()
        if part:
            parts.extend(part[i:i + 240].strip() for i in range(0, max(1, len(part) - 35), 205))
    def relevance(part: str) -> float:
        return math.fsum(query_vector.get(key, 0) * weight for key, weight in embedding(part).items())
    return max(parts, key=relevance) if parts else text[:240]
