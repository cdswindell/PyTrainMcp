"""Human-facing submission wording, independent of controls, transport and UI."""

import re


def command_feedback(text):
    """Describe sent requests concisely without claiming physical completion."""
    text = re.sub(
        r"\s*(?:Physical|Audible) (?:execution|startup|shutdown) "
        r"(?:(?:is )?not confirmed|isn['’]t confirmed|is unconfirmed|has not been confirmed)"
        r"(?: yet)?\.?",
        "",
        text,
        flags=re.IGNORECASE,
    )

    def sent_word(match):
        word = "sent" if match[0].casefold().endswith("queued") else "sending"
        return (
            word.upper()
            if match[0].isupper()
            else word.capitalize()
            if match[0][0].isupper()
            else word
        )

    text = re.sub(
        r"\b(?:enqueued|enqueuing|enqueueing|queued|queuing|queueing)\b",
        sent_word,
        text,
        flags=re.IGNORECASE,
    )
    return re.sub(r";\s*$", ".", text.strip())
