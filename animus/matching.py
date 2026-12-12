"""Matching a list name to the right AniList entry (1.x logic unchanged). The name on the list is never changed;
only the match behind it."""
from __future__ import annotations

import difflib
import functools
import re
import unicodedata

MATCH_V = 4   # bump when matching improves, so automatic matches are re-checked once
NEG_RETRY = 24 * 3600     # a title AniList didn't know is asked about again after a day
MINOR_FORMATS = ("SPECIAL", "OVA", "MUSIC", "TV_SHORT")
MINOR_WORDS = re.compile(r"\b(ova|oad|specials?|recap|shorts?|chibi|pilot|mini|music|pv|omake|picture drama)\b", re.I)
MOVIE_WORDS = re.compile(r"\b(movie|film|gekijouban)\b", re.I)
YEAR_RE = re.compile(r"\s*[(\[]((?:19|20)\d\d)[)\]]")
FORMAT_PRIOR = {"TV": .1, "MOVIE": .06, "ONA": .06, "TV_SHORT": -.05, "OVA": -.1, "SPECIAL": -.15, "MUSIC": -.2}
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "second": "2", "third": "3", "fourth": "4", "fifth": "5"}
SEASON_WORDS = re.compile(r"\s*[:\-–]?\s*\b(season\s*\d+|\d+(?:st|nd|rd|th)\s+season|(?:second|third|fourth|fifth|final)\s+season|part\s*\d+|cour\s*\d+)\b.*$", re.I)
FORMAT_WORDS = re.compile(r"\b(?:the\s+)?(?:ova|oav|oad|ona|specials?|recap|movies?|film|tv\s+series|tv)\b", re.I)
SERIES_GENERIC = {"the", "and", "season", "seasons", "part", "cour", "stage", "final", "first", "second", "third", "fourth",
                  "fifth", "new", "series", "movie", "special", "specials", "chapter", "arc", "story", "end", "no", "wa", "tv"}
SAID = {"OVA": re.compile(r"\b(ova|oad|oav)\b", re.I), "SPECIAL": re.compile(r"\bspecials?\b", re.I), "MUSIC": re.compile(r"\b(music|pv)\b", re.I)}
SAID_ANY = re.compile("|".join(p.pattern for p in SAID.values()), re.I)   # a name that asks for an OVA, special or music video


def search_terms(name):
    """The title as written, then looser versions (sheet names carry extras like ': Netflix')."""
    loose = re.sub(r"\s*[:\-–]\s*(netflix|season\s*\d+|s\d+).*$", "", name, flags=re.I)
    bare = SEASON_WORDS.sub("", name).strip()   # "Haikyu!! Second Season" -> "Haikyu!!" (the season is picked by number after)
    # AniList finds nothing for "My Little Monster OVA"; the format words still steer the pick (score_candidate sees the full name)
    plain = " ".join(re.sub(r"[(\[]\s*[)\]]", " ", FORMAT_WORDS.sub(" ", name)).split()).strip(" :-–")
    unnumbered = re.sub(r"\s+(\d{1,2}|ii|iii|iv)$", "", bare, flags=re.I)   # "Kamisama Kiss 2" is "Kamisama Kiss◎" on AniList
    return list(dict.fromkeys(t for t in [name, loose, plain, bare, unnumbered, name.split(":")[0].strip()] if t))


def split_year(name):
    """'Dororo (2019)' -> ('Dororo', 2019): sites add the year to tell remakes apart; AniList can't search for it."""
    m = YEAR_RE.search(name)
    return (YEAR_RE.sub("", name).strip() or name, int(m.group(1))) if m else (name, None)


def norm_title(t):
    t = unicodedata.normalize("NFKC", t or "").lower()
    return " ".join(re.sub(r"[^\w]+", " ", t).split())


def season_numbers(t):
    """Season or part numbers in a title: '2', '2nd' and 'II' all count as 2 (1 says nothing)."""
    out = set()
    for w in norm_title(t).split():
        m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", w)
        if m:
            out.add(str(int(m.group(1))))
        elif w in ROMAN:
            out.add(ROMAN[w])
    return out - {"1"}


def title_likeness(a, b):
    """0..1. A name that is the start of the full title ('86' for '86 EIGHTY-SIX') counts as a good fit."""
    if not a or not b:
        return 0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if b.startswith(a + " "):
        r = max(r, .8 + .2 * len(a) / len(b))
    return r


def same_series(a, b):
    """Whether two AniList titles name the same series. A prequel link can cross into another one
    (MF Ghost's prequel is Initial D Final Stage); those are kept apart."""
    names = lambda d: tuple(sorted({n for n in (norm_title(t) for t in d.values() if t) if n}))
    return _same_series(names(a), names(b))


@functools.lru_cache(maxsize=50000)
def _same_series(xs, ys):
    first = lambda t: next((w for w in t.split() if w not in ("the", "a", "an")), t)
    words = lambda t: [w for w in t.split() if len(w) >= 3 and w not in SERIES_GENERIC]
    for x in xs:
        for y in ys:
            if first(x) == first(y) or difflib.SequenceMatcher(None, x, y).ratio() >= .6:
                return True
            if any(u in v or v in u for u in words(x) for v in words(y)):   # 'monogatari' in 'nisemonogatari'
                return True
    return False


def score_candidate(base, year, kind, cand, rank):
    """How well one AniList result fits a name: title likeness, then format, season number, year and AniList's own order."""
    n = norm_title(SAID_ANY.sub(" ", base)) or norm_title(base)   # "Toradora! OVA" is compared as "Toradora!"
    titles = [t for t in [cand["title"].get(k) for k in ("english", "romaji", "native")] + (cand.get("synonyms") or []) if t]
    sim, best = max(((title_likeness(n, norm_title(t)), t) for t in titles), default=(0, ""))
    s = sim - .03 * rank
    fmt = cand.get("format")
    if kind:
        s += .15 if fmt == kind else -.1
    elif MOVIE_WORDS.search(base):
        s += .12 if fmt == "MOVIE" else 0
    elif MINOR_WORDS.search(base):
        s += .05 if fmt in MINOR_FORMATS else 0
        if SAID_ANY.search(base):
            s += .1 if fmt in SAID and SAID[fmt].search(base) else 0 if fmt in MINOR_FORMATS else -.08   # the OVA over the special or the series
    else:
        s += FORMAT_PRIOR.get(fmt, 0)   # a plain name means the show itself, not its specials or shorts
    nn, tn = season_numbers(base), season_numbers(best)
    if nn or tn:
        s += .06 if nn == tn else -.12 if nn - tn else -.06
    cy = cand.get("seasonYear") or (cand.get("startDate") or {}).get("year")
    if year and cy:
        s += .25 if cy == year else -.2
    return s, sim


def pick_candidate(name, kind, cands):
    """The best candidate for a name and its title likeness (stored as the match's confidence)."""
    base, year = split_year(name)
    scored = [(score_candidate(base, year, kind, c, r), c) for r, c in enumerate(cands)]
    (_, sim), c = max(scored, key=lambda x: x[0][0])
    return c, sim


def replaces_old(name, old, new, cands, kind=None):
    """An older automatic match is only swapped when it was clearly a side entry (special, OVA, short) and the name doesn't
    ask for one, or when today's matching rates the new pick higher on both title and overall fit (Frieren's chibi shorts
    are filed as an ONA, so the side-entry rule alone kept that old pick). `old` needs only its AniList "id"."""
    was = next((c for c in cands if c["id"] == old.get("id")), None)
    if not was:
        return False   # the old pick isn't among today's results: nothing to compare it with
    base, year = split_year(name)
    rank = {c["id"]: r for r, c in enumerate(cands)}
    (s_new, sim_new), (s_old, sim_old) = (score_candidate(base, year, kind, x, rank[x["id"]]) for x in (new, was))
    if s_new > s_old and sim_new >= sim_old:
        return True
    if MINOR_WORDS.search(name) or MOVIE_WORDS.search(name):
        return False
    return was.get("format") in MINOR_FORMATS and new.get("format") in ("TV", "MOVIE", "ONA")
