#!/usr/bin/env python3
"""Build a large poster-worthy quote bank from the public-domain KJV Bible.

Reads a single-file KJV JSON (list of books, each with `name` and `chapters`,
chapters being lists of verse-text strings) and writes
`scripts/bv_quote_bank.json` — a list of [text, reference] pairs suitable for
inspirational posters: short, self-contained, uplifting, single-thought verses.

The full KJV is 31,100 verses; most are unsuitable out of context (genealogies,
mid-sentence fragments, harsh imagery). This filters aggressively for quality so
the hourly Binary Veritas routine can cycle thousands of clean, accurate,
correctly-referenced verses without repeats.

Usage:
  python scripts/build_quote_bank.py /path/to/kjv.json
"""
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "bv_quote_bank.json"

# Uplifting / poster-friendly books. Skips genealogy- and judgment-heavy
# narrative books (Kings, Chronicles, Numbers, Ezekiel, etc.); keeps wisdom,
# psalms, hopeful prophets, gospels, and epistles.
BOOKS = {
    "Genesis", "Deuteronomy", "Job",
    "Psalms", "Proverbs", "Ecclesiastes", "Song of Solomon", "Isaiah",
    "Jeremiah", "Lamentations", "Daniel", "Hosea", "Joel",
    "Micah", "Habakkuk", "Zephaniah", "Haggai", "Zechariah", "Malachi",
    "Matthew", "Mark", "Luke", "John", "Acts",
    "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians",
    "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians",
    "1 Timothy", "2 Timothy", "Titus", "Philemon", "Hebrews", "James",
    "1 Peter", "2 Peter", "1 John", "2 John", "3 John", "Jude", "Revelation",
}

# Spelled-out counts signal genealogy / census verses.
NUMBER_WORDS = re.compile(
    r"\b(hundred|thousand|thousands|threescore|fourscore|score|hundredth|"
    r"thousandth|fifties|firstborn)\b", re.IGNORECASE)

# Proper nouns that are fine and should NOT count toward the name-list test.
NAME_OK = {
    "God", "Lord", "LORD", "Christ", "Jesus", "Spirit", "Holy", "Father",
    "Son", "Israel", "Zion", "Jerusalem", "Selah", "Amen", "Egypt", "Sabbath",
    "Ghost", "Almighty", "Most", "High", "King", "Rock", "Redeemer", "Saviour",
}

# "Psalms 23:1" reads more naturally as "Psalm 23:1".
REF_NAME = {"Psalms": "Psalm"}

# Verses beginning with these read as mid-thought fragments out of context.
FRAGMENT_STARTS = {
    "and", "but", "for", "then", "therefore", "so", "nevertheless", "which",
    "that", "who", "whom", "because", "wherefore", "neither", "nor", "also",
    "now", "yea", "when", "where", "while", "whosoever", "though", "if",
    "moreover", "notwithstanding", "howbeit", "thus", "these", "those", "he",
    "she", "they", "it", "him", "her", "them", "unto", "as", "o", "likewise",
    "otherwise", "thereof", "thereto", "hereby", "whereby", "whereof", "till",
    "until", "lest", "save", "according", "concerning", "touching", "against",
}

# ONLY genuinely dark/graphic imagery — off-tone for a memorial poster and fed
# to gemma as scene context. Kept narrow on purpose: words like fear/sin/faith
# belong to the BEST verses ("Fear not, for I am with thee") and are allowed.
BAD = re.compile(
    r"\b(blood|bloody|slay|slain|slew|slaughter|slaughtered|smite|smote|"
    r"smitten|sword|swords|spear|spears|brimstone|whore|whoredom|harlot|"
    r"bastard|dung|dunghill|vomit|leprosy|leprous|carcase|carcases|carcass|"
    r"maggot|worm|worms|adultery|adulterer|fornication|circumcise|circumcised|"
    r"circumcision|foreskin|menstruous|bowels|entrails|putrefying|scab|boil|"
    r"boils|pisseth|concubine|behead|beheaded|crucify|crucified|scourge|"
    r"scourged|stoned|pierce|pierced|gnash|wail|howl|devour|devoured|"
    r"slaughterhouse|goats|rams|oxen|cattle|beast|beasts|prey)\b",
    re.IGNORECASE,
)


def clean(text: str) -> str:
    text = re.sub(r"\[[^\]]*\]", "", text)         # drop [editorial / psalm titles]
    text = text.replace("{", "").replace("}", "")  # keep KJV supplied words
    text = re.sub(r"\bSelah\b\.?", "", text)       # liturgical marker, not prose
    text = re.sub(r"\s+", " ", text).strip()
    return text


def acceptable(t: str) -> bool:
    if not (20 <= len(t) <= 100):
        return False
    if not t.endswith((".", "!")):                 # complete thought only
        return False
    if ";" in t or ":" in t or any(c.isdigit() for c in t):
        return False
    first = re.sub(r"[^a-z]", "", t.split(" ", 1)[0].lower())
    if first in FRAGMENT_STARTS:
        return False
    if BAD.search(t):
        return False
    if t.count(",") > 2:                            # avoid run-on lists
        return False
    if NUMBER_WORDS.search(t):                       # census / genealogy counts
        return False
    # name-list test: >=2 capitalised words (past the first) not on the OK list
    # marks genealogies / place lists (e.g. "Jetur, Naphish, and Kedemah").
    tokens = t.split()[1:]
    proper = sum(1 for w in tokens
                 if w[:1].isupper() and w.strip(".,!?;:'") not in NAME_OK)
    if proper >= 2:
        return False
    return True


def main() -> int:
    default_src = Path(__file__).resolve().parent / "data" / "kjv_source.json"
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else default_src
    books = json.load(open(src, encoding="utf-8-sig"))
    bank = []
    seen = set()
    for b in books:
        name = b["name"]
        if BOOKS is not None and name not in BOOKS:
            continue
        ref_name = REF_NAME.get(name, name)
        for ci, chapter in enumerate(b["chapters"], start=1):
            for vi, raw in enumerate(chapter, start=1):
                t = clean(raw)
                if not acceptable(t):
                    continue
                key = t.lower()
                if key in seen:
                    continue
                seen.add(key)
                bank.append([t, f"{ref_name} {ci}:{vi}"])
    OUT.write_text(json.dumps(bank, ensure_ascii=False, indent=0))
    print(f"wrote {len(bank)} verses -> {OUT}")
    for t, r in bank[:8]:
        print(f"  {t}  — {r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
