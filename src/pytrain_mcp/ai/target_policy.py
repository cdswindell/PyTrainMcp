"""Reject incomplete explicit lifecycle targets before any interpreter can act."""

import re

_SCOPE = r"engine|locomotive|train"
_MODIFIER = (
    r"silently|without dialog(?:ue)?|without announcements|"
    r"immediate(?:ly)?|delayed|now"
)
_MISSING_LIFECYCLE = re.compile(
    rf"(?:(?:start(?:[ -]up)?|startup|fire up|shut down|shutdown) (?P<scope>{_SCOPE})"
    rf"|(?:start|fire) (?P<startup_scope>{_SCOPE}) up"
    rf"|shut (?P<shutdown_scope>{_SCOPE}) down)"
    rf"(?: (?:{_MODIFIER}))*"
)


def missing_lifecycle_target(command):
    """Return an explicitly incomplete scope, never infer it from arbitrary speech.

    A bare command such as "start up" can use the selected engine. Once the
    request says "engine" or "train" without a determiner, a name or ID is
    required. Losing that slot during transcription must not select a different
    engine implicitly. This detects missing text, not incorrectly heard numbers.
    """
    text = " ".join(command.casefold().replace(",", " ").split()).rstrip(".!?")
    if re.match(r"^(?:how|why|what|where|when|which|who|do not|don't|never|not)\b", text):
        return None
    for clause in re.split(r"\s+(?:and then|then|and)\s+|;\s*", text):
        clause = clause.rstrip(".!?")
        clause = re.sub(r"^(?:(?:can|could|would) you (?:please )?|please )", "", clause)
        clause = re.sub(r",? please$", "", clause)
        if match := _MISSING_LIFECYCLE.fullmatch(clause):
            scope = next(value for value in match.groups() if value is not None)
            return "train" if scope == "train" else "engine"
    return None
