"""Exact Alexa sample/slot recognition; data is vocabulary, never instructions.

This is an intent grammar, not acoustic model training. Full matches preserve
negations and extra clauses. Bare numbers retain the app's road-number semantics.
"""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files


@dataclass(frozen=True)
class AlexaIntent:
    name: str
    slots: dict[str, str]


def normalize(text):
    text = " ".join(text.casefold().replace("’", "'").split())
    text = re.sub(r"\ba\.\s*s\.\s*a\.\s*p\.", "asap", text)
    return text.rstrip(".!?")


@lru_cache(maxsize=1)
def vocabulary():
    return json.loads(files(__package__).joinpath("alexa_utterances.json").read_text())


@lru_cache(maxsize=1)
def _grammar():
    data = vocabulary()
    types = {}
    for kind in data["types"]:
        words = {}
        for value in kind["values"]:
            name = value["name"]
            for word in [name["value"], *name.get("synonyms", [])]:
                words[normalize(word)] = value["id"]
        types[kind["name"]] = words
    cardinal_words = sorted([*_ONES, *_TENS, "hundred", "thousand", "and"], key=len, reverse=True)
    cardinal = "|".join(cardinal_words)
    numeric = rf"[0-9]{{1,4}}|(?:{cardinal})(?:[ -](?:{cardinal})){{0,7}}"
    patterns = []
    for intent in data["intents"]:
        for sample in intent["samples"]:
            variants = [normalize(sample)]
            if "{dialog}" in sample:
                variants.append(normalize(sample.replace("{dialog}", "")))
            if intent["name"] == "ThrowSwitchIntent":
                variants += [
                    variant.replace("{switch} {position}", "{switch} to {position}")
                    for variant in tuple(variants)
                    if "{switch} {position}" in variant
                ]
            for variant in variants:
                pieces = re.split(r"(\{\w+\})", variant)
                expression = ""
                score = 0
                for piece in pieces:
                    if piece.startswith("{"):
                        key = piece[1:-1]
                        kind = intent["slots"][key]
                        if kind in types:
                            choices = sorted(types[kind], key=len, reverse=True)
                            pattern = "|".join(re.escape(word) for word in choices)
                            if kind == "rr_speed":
                                pattern += "|" + numeric
                        elif kind == "AMAZON.NUMBER":
                            # Spoken integers are normalized by number_value after matching.
                            pattern = numeric
                            if key == "engine":
                                scopes = "|".join(re.escape(w) for w in types["scope"])
                                pattern = rf"(?:(?:{scopes}) )?(?:number )?(?:{pattern})"
                        elif kind == "AMAZON.DURATION":
                            pattern = r"[0-9a-z .-]+(?:seconds?|minutes?|hours?)"
                        else:
                            pattern = r"[^\r\n]{1,200}"
                        expression += f"(?P<{key}>{pattern})"
                    else:
                        expression += re.escape(piece)
                        score += len(piece.strip())
                patterns.append((score, re.compile(expression), intent))
    return tuple(sorted(patterns, key=lambda item: -item[0])), types


_ONES = dict(
    zip(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        range(20),
        strict=True,
    )
)
_TENS = dict(
    zip(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),
        range(20, 100, 10),
        strict=True,
    )
)


def number_value(text):
    if text.isascii() and text.isdecimal():
        return int(text)
    words = text.replace("-", " ").split()
    if not words:
        return None

    # Accept conventional cardinal groups, not arbitrary word concatenations.
    def under_hundred(group):
        if len(group) == 1:
            return _ONES.get(group[0], _TENS.get(group[0]))
        if len(group) == 2 and group[0] in _TENS and group[1] in _ONES:
            tail = _ONES[group[1]]
            return _TENS[group[0]] + tail if 1 <= tail <= 9 else None
        return None

    def under_thousand(group):
        if "hundred" not in group:
            return under_hundred(group)
        if len(group) < 2 or group[1] != "hundred" or group[0] not in _ONES:
            return None
        first = _ONES[group[0]]
        if not 1 <= first <= 9:
            return None
        tail = group[2:]
        if tail[:1] == ["and"]:
            tail = tail[1:]
            if not tail:
                return None
        rest = under_hundred(tail) if tail else 0
        return first * 100 + rest if rest is not None else None

    if words.count("thousand") == 1:
        pivot = words.index("thousand")
        first = under_hundred(words[:pivot])
        tail = words[pivot + 1 :]
        if tail[:1] == ["and"]:
            tail = tail[1:]
            if not tail:
                return None
        rest = under_thousand(tail) if tail else 0
        return first * 1000 + rest if first and first < 10 and rest is not None else None
    return under_thousand(words)


def address_value(text):
    """Parse a complete cardinal or up to four individually spoken address digits."""
    text = text.casefold().strip()
    if text.startswith("-"):
        return None
    if re.fullmatch(r"[1-9],[0-9]{3}", text):
        return int(text.replace(",", ""))
    words = text.replace("-", " ").split()
    digits = {word: value for word, value in _ONES.items() if value < 10}
    digits.update({str(value): value for value in range(10)})
    if 1 <= len(words) <= 4 and all(word in digits for word in words):
        return int("".join(str(digits[word]) for word in words))
    value = number_value(text)
    return value if value is not None and 0 <= value <= 9999 else None


def is_number_phrase(text):
    """Identify explicit numeric slots that must not fall back to road-name queries."""
    words = text.casefold().replace("-", " ").replace(",", " ").split()
    vocabulary = set(_ONES) | set(_TENS) | {"hundred", "thousand", "and", "minus"}
    return bool(words) and all(
        word in vocabulary or (word.isascii() and word.isdecimal()) for word in words
    )


def recognize_alexa(text):
    """Return an unambiguous complete sample match, including known unsupported intents."""
    if not isinstance(text, str) or len(text) > 4000 or "\n" in text or "\r" in text:
        return None
    text = normalize(text)
    patterns, types = _grammar()
    matches = []
    best = -1
    for score, pattern, intent in patterns:
        if score < best:
            break
        match = pattern.fullmatch(text)
        if not match:
            continue
        slots = match.groupdict()
        for key, value in tuple(slots.items()):
            kind = intent["slots"][key]
            if kind == "rr_speed" and value not in types[kind]:
                number = number_value(value)
                if number is None or not 0 <= number <= 199:
                    break
                slots[key] = str(number)
            elif kind in types:
                slots[key] = types[kind][value]
            elif kind == "AMAZON.NUMBER":
                if key == "engine":
                    scopes = "|".join(re.escape(w) for w in types["scope"])
                    if prefix := re.fullmatch(rf"({scopes}) (.+)", value):
                        scope = types["scope"][prefix[1]]
                        explicit = slots.get("scope")
                        if explicit is not None and types["scope"].get(explicit, explicit) != scope:
                            break
                        slots["scope"] = scope
                        value = prefix[2]
                    value = value.removeprefix("number ")
                number = address_value(value)
                if number is None:
                    break
                slots[key] = str(number)
        else:
            best = score
            found = AlexaIntent(intent["name"], slots)
            if found not in matches:
                matches.append(found)
    # Several Alexa short forms overlap (e.g. 'off engine 12' means smoke or
    # shutdown). Preserve that ambiguity instead of selecting a destructive verb.
    if len(matches) > 1:
        return AlexaIntent("AmbiguousIntent", {})
    return matches[0] if matches else None
