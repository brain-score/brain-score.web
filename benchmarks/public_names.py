"""The public form of a person's display name: one rule for every public page.

A name is not shown (``None``) when it is missing, has no letter or digit, is
"Anonymous User", or holds an at sign in any form ("@", fullwidth, small form, the
invisible tag "@", with or without spaces or invisible characters around it). The shown
name has no control, format or private-use character. When the caller already has the
account email, a name equal to the full email or exactly to its domain is not shown either.
A name equal to the email local part alone is shown. Never query the email only for this.
"""
import re
import unicodedata

_ANONYMOUS = "anonymous user"
# U+E0020..U+E007E are invisible tag twins of ASCII 0x20..0x7E (U+E0040 is a tag "@").
_TAG_FIRST, _TAG_LAST, _TAG_OFFSET = 0xE0020, 0xE007E, 0xE0000


def _mapped(text):
    """Tag characters as their ASCII twins, then NFKC (fullwidth and small at signs -> "@")."""
    text = "".join(
        chr(ord(char) - _TAG_OFFSET) if _TAG_FIRST <= ord(char) <= _TAG_LAST else char
        for char in str(text))
    return unicodedata.normalize("NFKC", text)


def _visible(text):
    """Without control, format, private-use, surrogate and unassigned characters
    (general category C); spaces collapsed and stripped."""
    text = "".join(char for char in text if unicodedata.category(char)[0] != "C")
    return " ".join(text.split())


def public_display_name(name, email=None):
    """Return the name to show, or None when no name may be shown."""
    if name is None:
        return None
    mapped = _mapped(name)
    if "@" in mapped:
        return None
    clean = _visible(mapped)
    if not re.search(r"[^\W_]", clean):
        return None
    folded = clean.casefold()
    if " ".join(folded.replace("_", " ").split()) == _ANONYMOUS:
        return None
    if email:
        address = "".join(_visible(_mapped(email)).split()).casefold()
        compact = "".join(folded.split())
        domain = address.rpartition("@")[2]
        if compact == address or (domain and compact == domain):
            return None
    return clean


def has_at_sign(name):
    """True when the name holds an at sign in any form that public_display_name hides."""
    return name is not None and "@" in _mapped(name)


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
