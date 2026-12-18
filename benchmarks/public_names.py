"""The public form of a person's display name: one rule for every public page.

A name is not shown (``None``) when it is missing, has no letter or digit, is
"Anonymous User", or holds an at sign in any form ("@", fullwidth, small form,
with or without spaces). When the caller already has the account email, a name equal to
the full email or exactly to its domain is not shown either. A name equal to the email
local part alone is shown. Never query the email only for this check.
"""
import re
import unicodedata

_ANONYMOUS = "anonymous user"
# NFKC folds the fullwidth and small-form at signs to "@"; the others are a second guard.
_AT_SIGNS = ("@", "\uff20", "\ufe6b")
_HIDDEN = re.compile(r"[\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")


def _normalise(text):
    text = unicodedata.normalize("NFKC", str(text))
    text = _HIDDEN.sub("", text)
    text = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in text)
    return " ".join(text.split())


def public_display_name(name, email=None):
    """Return the name to show, or None when no name may be shown."""
    if name is None:
        return None
    clean = _normalise(name)
    if not re.search(r"[^\W_]", clean):
        return None
    folded = clean.casefold()
    if " ".join(folded.replace("_", " ").split()) == _ANONYMOUS:
        return None
    if any(sign in folded for sign in _AT_SIGNS):
        return None
    if email:
        address = "".join(_normalise(email).split()).casefold()
        compact = "".join(folded.split())
        domain = address.rpartition("@")[2]
        if compact == address or (domain and compact == domain):
            return None
    return clean


def initials(name):
    """Two letters for an avatar from a public name; "" when there is none."""
    if not name:
        return ""
    words = [word for word in name.replace("_", " ").split() if re.search(r"[^\W_]", word)]
    if not words:
        return ""
    if len(words) > 1:
        return (words[0][0] + words[-1][0]).upper()
    return words[0][:2].upper()
