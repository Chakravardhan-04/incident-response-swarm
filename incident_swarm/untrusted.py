"""Wrap text from outside the system (on-call description, alarm text) so it cannot pose as an instruction.

The delimiter contains a random nonce that is new for every request, so the text cannot guess it and close the block.
Angle brackets and control characters are neutralised as well, so it cannot fake a marker of any kind.
"""

from __future__ import annotations

import re
import secrets

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # keeps tab and newline


def neutralise(text: str) -> str:
    return _CONTROL_RE.sub(" ", text).replace("<", "\u2039").replace(">", "\u203a")


def wrap_untrusted(label: str, text: str, nonce: str | None = None) -> str:
    """`<untrusted-LABEL-NONCE> ... </untrusted-LABEL-NONCE>` around the neutralised text."""
    tag = f"untrusted-{label}-{nonce or secrets.token_hex(8)}"
    return f"<{tag}>\n{neutralise(text)}\n</{tag}>"
