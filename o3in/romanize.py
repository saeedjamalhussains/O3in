"""Words in Indian scripts (and Cyrillic and Greek) written in English letters, the casual way
people type them in chats: "क्या हाल है" becomes "kya haal hai" (Hinglish), "ఎలా ఉన్నావు"
becomes "ela unnavu" (Tinglish).

Speech recognition writes Hindi, Telugu, Tamil… in their own scripts. Many people read their
language in English letters more easily on a phone, so captions can be written that way.

The nine main Indian scripts are laid out the same way in Unicode (each in its own block of 128,
a letter at the same place in each block), so one table covers all of them. Hindi-family
languages drop the silent "a" at the end of words and in the middle (कमल "kamal", समझना
"samajhna"); South Indian languages keep it (అమ్మ "amma").
"""

from __future__ import annotations

import re

# Script blocks: start of the block, and whether its languages drop the silent "a".
BLOCKS = {
    0x0900: ("devanagari", True), 0x0980: ("bengali", True), 0x0A00: ("gurmukhi", True),
    0x0A80: ("gujarati", True), 0x0B00: ("oriya", True), 0x0B80: ("tamil", False),
    0x0C00: ("telugu", False), 0x0C80: ("kannada", False), 0x0D00: ("malayalam", False),
}
# Where people write a long "aa" as "aa" ("kaam", "pyaar"). Elsewhere one "a" ("chala", "ami").
DOUBLE_AA = {"devanagari", "gurmukhi", "gujarati"}

# Places in a block (the same in every script block).
VOWELS = {0x05: "a", 0x06: "aa", 0x07: "i", 0x08: "ii", 0x09: "u", 0x0A: "uu", 0x0B: "ru", 0x0C: "lu",
          0x0D: "e", 0x0E: "e", 0x0F: "e", 0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au",
          0x60: "ru", 0x61: "lu"}
SIGNS = {0x3E: "aa", 0x3F: "i", 0x40: "ii", 0x41: "u", 0x42: "uu", 0x43: "ru", 0x44: "ru", 0x45: "e",
         0x46: "e", 0x47: "e", 0x48: "ai", 0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au", 0x62: "lu", 0x63: "lu"}
CONSONANTS = {
    0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "ng", 0x1A: "ch", 0x1B: "chh", 0x1C: "j", 0x1D: "jh",
    0x1E: "ny", 0x1F: "t", 0x20: "th", 0x21: "d", 0x22: "dh", 0x23: "n", 0x24: "t", 0x25: "th", 0x26: "d",
    0x27: "dh", 0x28: "n", 0x29: "n", 0x2A: "p", 0x2B: "ph", 0x2C: "b", 0x2D: "bh", 0x2E: "m", 0x2F: "y",
    0x30: "r", 0x31: "r", 0x32: "l", 0x33: "l", 0x34: "zh", 0x35: "v", 0x36: "sh", 0x37: "sh", 0x38: "s",
    0x39: "h", 0x58: "q", 0x59: "kh", 0x5A: "gh", 0x5B: "z", 0x5C: "r", 0x5D: "rh", 0x5E: "f", 0x5F: "y",
}
VIRAMA, NUKTA, NASAL, NASAL2, VISARGA = 0x4D, 0x3C, 0x02, 0x01, 0x03
NUKTA_FORMS = {"k": "q", "kh": "kh", "g": "gh", "j": "z", "d": "r", "dh": "rh", "ph": "f", "y": "y"}
# Letters that are not in the shared layout.
EXTRA = {
    "ൺ": "n", "ൻ": "n", "ർ": "r", "ൽ": "l", "ൾ": "l", "ൿ": "k",  # Malayalam chillu
    "ৎ": "t", "ੰ": "n", "।": ".", "॥": ".", "॰": ".",
}
SKIP = {0x55, 0x56, 0x57, 0x51, 0x52}  # length marks and accents: nothing to write

CYRILLIC = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch _ y _ e yu ya".split()))
CYRILLIC.update({"_": ""} | {"є": "ye", "і": "i", "ї": "yi", "ґ": "g", "ў": "w"})
GREEK = dict(zip("αβγδεζηθικλμνξοπρσςτυφχψωάέήίόύώϊϋΐΰ",
                 "a v g d e z i th i k l m n x o p r s s t y f ch ps o a e i i o y o i y i y".split()))

_DOUBLE = re.compile(r"chchh|chch")


def script_of(text: str) -> str:
    """The script of the first letter that isn't English: "devanagari", "telugu", …, "latin"."""
    for ch in text:
        o = ord(ch)
        if 0x0900 <= o < 0x0D80:
            return BLOCKS[o & ~0x7F][0]
        if 0x0400 <= o < 0x0530:
            return "cyrillic"
        if 0x0370 <= o < 0x0400:
            return "greek"
        if 0x0600 <= o < 0x0700 or 0x0750 <= o < 0x0780:
            return "arabic"
        if 0x3040 <= o < 0x3100:
            return "japanese"
        if 0xAC00 <= o < 0xD7B0 or 0x1100 <= o < 0x1200:
            return "korean"
        if 0x4E00 <= o < 0xA000:
            return "chinese"
        if 0x0E00 <= o < 0x0E80:
            return "thai"
    return "latin"


def can_romanize(script: str) -> bool:
    return script in {b[0] for b in BLOCKS.values()} | {"cyrillic", "greek", "latin"}


def _syllables(word: str):
    """An Indian-script word as [consonants, vowel, ending] syllables. vowel None: the silent "a";
    "" after a virama (no vowel at all)."""
    out: list[list] = []
    for ch in word:
        o = ord(ch)
        if ch in EXTRA:
            out.append([[EXTRA[ch]], "", ""])
            continue
        if not (0x0900 <= o < 0x0D80):
            out.append([[ch], "", ""])
            continue
        p = o & 0x7F
        last = out[-1] if out else None
        if p in CONSONANTS:
            if last is not None and last[1] == "" and last[0] and last[0][-1] in _CONS_VALUES and last[2] == "virama":
                last[0].append(CONSONANTS[p])  # a cluster: क् + य = "ky"
                last[1], last[2] = None, ""
            else:
                out.append([[CONSONANTS[p]], None, ""])
        elif p in VOWELS:
            out.append([[], VOWELS[p], ""])
        elif p in SIGNS and last is not None and last[1] is None:
            last[1] = SIGNS[p]
        elif p == VIRAMA and last is not None:
            last[1], last[2] = "", "virama"
        elif p == NUKTA and last is not None and last[0]:
            last[0][-1] = NUKTA_FORMS.get(last[0][-1], last[0][-1])
        elif p in (NASAL, NASAL2) and last is not None:
            last[2] = (last[2] if last[2] != "virama" else "") + "n"
        elif p == VISARGA and last is not None:
            last[2] = (last[2] if last[2] != "virama" else "") + "h"
        elif 0x66 <= p <= 0x6F:
            out.append([[str(p - 0x66)], "", ""])
        elif p in SKIP:
            continue
        else:
            out.append([[ch], "", ""])
    return out


_CONS_VALUES = set(CONSONANTS.values()) | set(NUKTA_FORMS.values())


def _indic_word(word: str, script: str, drops_a: bool) -> str:
    syl = _syllables(word)
    for n, s in enumerate(syl):  # the nasal sign: "m" before p, b, m (and in Malayalam), else "n"
        nxt = syl[n + 1][0][:1] if n + 1 < len(syl) else []
        if "n" in s[2] and (script == "malayalam" or nxt and nxt[0] in ("p", "ph", "b", "bh", "m")):
            s[2] = s[2].replace("n", "m")
    letters = [s for s in syl if s[0] and s[0][0] in _CONS_VALUES or s[1]]
    if drops_a and len(letters) > 1:
        # The silent "a": gone at the end of a word, and in the middle between two sounded
        # syllables (कर-ना "karna"), never twice in a row.
        if syl and syl[-1][1] is None and syl[-1][0]:
            syl[-1][1] = ""
        sounded = lambda x: x[1] != ""  # has a vowel (the silent "a" counts until it is dropped)
        for i in range(len(syl) - 2, 0, -1):
            s, before, after = syl[i], syl[i - 1], syl[i + 1]
            if (s[1] is None and len(s[0]) == 1 and not s[2] and sounded(before) and sounded(after)
                    and after[0] and after[0][0] in _CONS_VALUES):
                s[1] = ""
    out = []
    for n, (cons, vowel, end) in enumerate(syl):
        final = n == len(syl) - 1
        v = "a" if vowel is None else vowel
        # Casual spelling: long vowels doubled inside a word, single at the end ("kaam", "tha").
        if final or v == "aa" and script not in DOUBLE_AA:
            v = {"aa": "a", "ii": "i", "uu": "u"}.get(v, v)
        elif v == "ii":
            v = "ee"
        elif v == "uu":
            v = "oo"
        out.append("".join(cons) + v + end.replace("virama", ""))
    text = "".join(out)
    return _DOUBLE.sub("cch", text)  # अच्छा "accha", not "achchha"


def romanize(text: str) -> str:
    """`text` in English letters. Letters it doesn't know (Arabic, Chinese…) are kept as they are."""
    def word(m):
        w = m.group(0)
        o = ord(w[0])
        if 0x0900 <= o < 0x0D80:
            return _indic_word(w, *BLOCKS[o & ~0x7F])
        table = CYRILLIC if 0x0400 <= o < 0x0530 else GREEK if 0x0370 <= o < 0x0400 else None
        if table is None:
            return w
        res = "".join(table.get(c.lower(), c) if c.lower() in table else c for c in w)
        return res[:1].upper() + res[1:] if w[:1].isupper() else res
    return re.sub(r"[ऀ-ൿЀ-ԯͰ-Ͽ]+", word, text)


__all__ = ["romanize", "script_of", "can_romanize"]
