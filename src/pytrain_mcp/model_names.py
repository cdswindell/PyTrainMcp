"""Exact spoken GP model numbers for roster lookup, never fuzzy target repair."""

import re

_UNITS = dict(
    zip("one two three four five six seven eight nine".split(), range(1, 10), strict=True)
)
_TEENS = dict(
    zip(
        "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        range(10, 20),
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
_WORDS = "|".join([*_TEENS, *_TENS, *_UNITS])
_TENS_WORDS = "|".join(_TENS)
_UNIT_WORDS = "|".join(_UNITS)
_SMALL_WORDS = "|".join([*_TEENS, *_UNITS])
_PATTERN = re.compile(
    rf"\bgp[ -]+(?P<number>[0-9]{{1,2}}|(?:{_TENS_WORDS})"
    rf"(?:[ -](?:{_UNIT_WORDS}))?|(?:{_SMALL_WORDS}))"
    rf"\b(?![ -](?:{_WORDS}|zero|hundred|thousand)\b)",
    re.IGNORECASE,
)


def canonical_model_names(text):
    """Equate GP35 with GP thirty-five only in literal model-name text."""

    def replace(match):
        words = match["number"].lower().replace("-", " ").split()
        if words[0].isascii() and words[0].isdecimal():
            value = int(words[0])
        elif words[0] in _TENS:
            value = _TENS[words[0]] + (_UNITS[words[1]] if len(words) == 2 else 0)
        else:
            value = _TEENS.get(words[0], _UNITS.get(words[0]))
        return match[0][:2] + str(value)

    return _PATTERN.sub(replace, text)


def canonical_model_query(text):
    """Remove a model's numeric plural only from a user roster query."""
    singular = re.sub(r"\b(gp[ -]?[0-9]{1,4})s\b", r"\1", text, flags=re.IGNORECASE)
    return canonical_model_names(singular)
