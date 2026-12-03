"""Does a MusicBrainz release look like the edition an origin.yaml describes?

origin.yaml is an optional sidecar file in a release directory that names the
edition: label, catalogue number, year and media. Fresh music has no
MusicBrainz IDs to check beets' choice against, so these four are the yardstick
the report uses for the `incoming` dataset.

Each comparison answers "yes", "no" or None (one side has no value, so there
is nothing to compare). The rules are deliberately forgiving about spelling
and strict about substance.
"""

from __future__ import annotations

import re

ATTRIBUTES = ("label", "catalognum", "year", "original_year", "media")
TITLES = {
    "label": "label",
    "catalognum": "catalogue number",
    "year": "edition year vs release year",
    "original_year": "original year vs first release of the group",
    "media": "media",
}

ALTERNATIVES = re.compile(r"\s*[/∕;|]\s*")  # "Label A / Label B"
NOT_A_VALUE = {"", "none", "na", "n/a", "unknown", "-", "~"}
NO_LABEL = {"selfreleased", "notonlabel", "nolabel", "independent", "none", "unknown", ""}
# Words that carry no identity in a label name: "XL Recordings" is "XL".
LABEL_NOISE = {"records", "record", "recordings", "recording", "music", "entertainment",
               "ltd", "limited", "inc", "llc", "gmbh", "co", "company", "label", "group", "the"}

# origin.yaml media -> words, one of which a MusicBrainz medium format of the
# same kind contains ("CD" also covers "Enhanced CD", "SHM-CD", "Hybrid SACD").
MEDIA_WORDS = {
    "web": ("digital media",),
    "cd": ("cd",),
    "vinyl": ("vinyl",),
    "sacd": ("sacd",),
    "cassette": ("cassette",),
    "dvd": ("dvd",),
    "blu-ray": ("blu-ray",),
    "bd": ("blu-ray",),
    "dat": ("dat",),
}


def _alternatives(value) -> list[str]:
    if value is None:
        return []
    return [part for part in ALTERNATIVES.split(str(value).strip())
            if part.strip().lower() not in NOT_A_VALUE]


def _label_key(name: str) -> str:
    """A label name reduced to what identifies it; "" for "no label"."""
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&", " and "))
    if "".join(words) in NO_LABEL:  # "[no label]", "Self-Released", "Not On Label"
        return ""
    return "".join(w for w in words if w not in LABEL_NOISE) or "".join(words)


def _catalog_key(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def label_agrees(origin_label, release_labels) -> str | None:
    """Any label of the release is one of the labels origin.yaml names, give
    or take punctuation and words like "Records"."""
    theirs = [_label_key(x) for x in _alternatives(origin_label)]
    theirs = [k for k in theirs if k not in NO_LABEL]
    ours = [k for k in (_label_key(x) for x in release_labels or [] if x) if k not in NO_LABEL]
    if not theirs or not ours:
        return None
    for a in theirs:
        for b in ours:
            if a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)):
                return "yes"
    return "no"


def catalognum_agrees(origin_catalognum, release_catalognums, barcode=None) -> str | None:
    """Any catalogue number of the release equals one origin.yaml names,
    ignoring case, spaces and punctuation. A bare number that equals the
    release's barcode counts too: the field often holds one."""
    theirs = [k for k in (_catalog_key(x) for x in re.split(r"\s*[/∕;|,]\s*",
                                                           str(origin_catalognum or "")))
              if k and k.lower() not in NOT_A_VALUE]
    ours = [k for k in (_catalog_key(x) for x in release_catalognums or [] if x) if k]
    code = re.sub(r"\D", "", str(barcode or "")).lstrip("0")
    if not theirs:
        return None
    if any(a in ours for a in theirs):
        return "yes"
    if code and any(a.isdigit() and len(a) >= 8 and a.lstrip("0") == code for a in theirs):
        return "yes"
    return "no" if ours or (code and all(a.isdigit() for a in theirs)) else None


def year_agrees(origin_year, release_year) -> str | None:
    if not origin_year or not release_year:
        return None
    return "yes" if int(origin_year) == int(release_year) else "no"


def media_agrees(origin_media, release_formats) -> str | None:
    words = MEDIA_WORDS.get(str(origin_media or "").strip().lower())
    formats = [str(f).lower() for f in release_formats or [] if f]
    if not words or not formats:
        return None
    return "yes" if any(w in f for w in words for f in formats) else "no"


def compare(origin: dict | None, release: dict | None) -> dict[str, str | None]:
    """Compare the edition in origin.yaml with a candidate or chosen release
    as recorded by the lbtrace plugin."""
    if not origin or not release:
        return dict.fromkeys(ATTRIBUTES)
    labels = list(release.get("labels") or []) or [release.get("label")]
    numbers = list(release.get("catalognums") or []) or [release.get("catalognum")]
    formats = list(release.get("formats") or []) or [release.get("media")]
    return {
        "label": label_agrees(origin.get("label"), labels),
        "catalognum": catalognum_agrees(origin.get("catalognum"), numbers, release.get("barcode")),
        "year": year_agrees(origin.get("edition_year"), release.get("year")),
        "original_year": year_agrees(origin.get("original_year"), release.get("original_year")),
        "media": media_agrees(origin.get("media"), formats),
    }


def describe(origin: dict | None) -> str:
    if not origin:
        return "(no origin.yaml)"
    years = origin.get("original_year")
    if origin.get("edition_year") and origin.get("edition_year") != years:
        years = f"{years or '?'}, this edition {origin['edition_year']}"
    extra = ", ".join(str(x) for x in (years, origin.get("media"), origin.get("label"),
                                       origin.get("catalognum"), origin.get("edition")) if x)
    return f"{origin.get('artist') or '?'} – {origin.get('album') or '?'}" + (f" ({extra})" if extra else "")
