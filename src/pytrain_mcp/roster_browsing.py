"""Display-only spelling suggestions from live names; never a control resolver."""

import re

_STATE_WORDS = frozenset(
    (
        "speed sound smoke power fuel water volume brake direction momentum "
        "labor rpm battery status photos"
    ).split()
)


def _words(text):
    return list(re.finditer(r"[^\W_]+|&", text))


def _key(word):
    return "and" if word == "&" else word.casefold()


def _edit_distance(left, right, limit):
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    previous = list(range(len(right) + 1))
    for i, first in enumerate(left, 1):
        current = [i]
        for j, second in enumerate(right, 1):
            current.append(
                min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (first != second))
            )
        if min(current) > limit:
            return limit + 1
        previous = current
    return previous[-1]


def _distance(left, right):
    if left == right:
        return 0
    # IDs, model numbers, and short words stay exact.
    if not left.isalpha() or not right.isalpha() or min(len(left), len(right)) < 5:
        return 3
    if max(len(left), len(right)) > 40:
        return 3
    return _edit_distance(left, right, 2)


def _sound_key(word):
    # Soundex-style consonant groups, without four-character truncation.
    # Retain consonant initials; varying vowel initials can sound alike.
    groups = {
        letter: str(number)
        for number, letters in enumerate(("bfpv", "cgjkqsxz", "dt", "l", "mn", "r"), 1)
        for letter in letters
    }
    key = "" if word[0] in "aeiou" else word[0]
    previous = ""
    for letter in word:
        code = groups.get(letter, "")
        if code and code != previous:
            key += code
        previous = code
    return key


def _spoken_cost(query, candidate):
    if not (5 <= min(len(query), len(candidate)) <= max(len(query), len(candidate)) <= 40):
        return None
    if not (query.isascii() and query.isalpha() and candidate.isascii() and candidate.isalpha()):
        return None
    edits = _edit_distance(query, candidate, 4)
    if edits > 4 or edits > (max(len(query), len(candidate)) + 1) // 2:
        return None
    sounds = _edit_distance(_sound_key(query), _sound_key(candidate), 1)
    return 3 + (edits + sounds) / 10 if sounds <= 1 else None


def roster_filter_suggestion(query, rows, *, allow_spelling=True):
    """Return a literal name span and whether spelling recovery needs manual selection.

    Only one uniquely best filter is offered. Repeated names may represent many
    engines; no identity is selected here. Conjunctions normalize only to compare
    complete name spans. The returned text retains the roster's punctuation for
    the host's existing literal search. No manufacturer or railroad aliases.
    """
    words = [_key(match.group()) for match in _words(query)]
    if not words or len(words) > 16 or len(query) > 200:
        return None
    if any(word in _STATE_WORDS for word in words):
        allow_spelling = False
    best, filters = float("inf"), {}
    joined = "".join(words)
    spoken = allow_spelling and len(words) <= 3 and all(word.isalpha() for word in words)
    for row in rows:
        name = row.get("road_name") if isinstance(row, dict) else None
        if not isinstance(name, str) or len(name) > 512:
            continue
        spans = _words(name)
        lengths = {len(words)}
        if spoken:
            lengths.update(range(1, 4))
        for length in sorted(lengths):
            for start in range(len(spans) - length + 1):
                matches = spans[start : start + length]
                candidates = [_key(match.group()) for match in matches]
                cost = (
                    sum(_distance(first, second) for first, second in zip(words, candidates))
                    if length == len(words)
                    else 3
                )
                if cost > (2 if allow_spelling else 0):
                    cost = _spoken_cost(joined, "".join(candidates)) if spoken else None
                if cost is None or cost > best:
                    continue
                literal = name[matches[0].start() : matches[-1].end()]
                if cost < best:
                    best, filters = cost, {}
                filters[literal.casefold()] = literal
    if len(filters) == 1:
        return next(iter(filters.values())), best > 0
    return None


def roster_type_query(query, rows):
    """Recognize display-only equipment categories from live type labels.

    Car/engine nouns and regular plurals describe the category, not the road
    name. Match whole words only; IDs and uncertain spellings remain untouched.
    Return a plain filter supported by the host's engine-type search labels.
    """

    def terms(text):
        words = re.findall(r"[^\W_]+", text.casefold())
        return [
            word[:-3] + "y"
            if word.endswith("ies")
            else word[:-1]
            if len(word) > 3 and word.endswith("s") and not word.endswith("ss")
            else word
            for word in words
        ]

    nouns = {"engine", "locomotive", "train", "car", "equipment"}
    wanted = [word for word in terms(query) if word not in nouns]
    if not wanted or not all(word.isalpha() for word in wanted):
        return None
    for row in rows:
        label = row.get("engine_type")
        if not isinstance(label, str):
            continue
        # Mirror PyCab's protocol-type presentation aliases. Acela is a reported
        # equipment type here, not a spelling substitution for an engine name.
        label = "electric" if label.casefold() == "acela" else label
        available = [word for word in terms(label) if word not in nouns | {"sound", "pullmor"}]
        if any(available[i : i + len(wanted)] == wanted for i in range(len(available))):
            return " ".join(wanted)
    return None
