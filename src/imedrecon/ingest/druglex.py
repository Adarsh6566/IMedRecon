"""IMR-DrugLex: a curated, versioned medication alias table and a conservative resolver (`DrugLex.lookup`).

Resolves the WRITTEN NAME of a medication to canonical generic ids. Strength, dose, frequency and formulation are never part of the name and are never touched here;
release type (SR, XR, extended release ...) and salt words are recognised, recorded separately in the `Resolution`, and not merged into the identity.

Matching is exact on a normalised string against curated alias kinds only (no fuzzy matching, no edit distance, nothing learned):
  generic_exact, synonym, spelling_variant, brand_exact, asr_error_alias (speech sources only), ocr_error_alias (documents only), combination_components
A name that matches no alias is `unknown`; a name that maps to more than one canonical identity (or is listed as ambiguous) is `ambiguous`. Both stay UNMAPPED in the
E1 record and are reported, so two possibly different medications are never silently merged. The data file is versioned; `DrugLex.version` is stored in every resolution.

Scope: the shipped table covers the synthetic pilot catalogue and the ingestion demo. Its brand names are the pilot's invented placeholders. It is not clinical knowledge.
"""
from __future__ import annotations

import json
import os
import re

from .to_schema import Lexicon, Resolution, normalize_name

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "imr_druglex_v1.json")
_SPEECH, _DOC = "speech", "document"


def _canon(text: str) -> str:
    """Comparison form: lower case, form words removed, hyphen and space equivalent, repeated spaces collapsed."""
    return " ".join(normalize_name(text).replace("-", " ").split())


class DrugLex(Lexicon):
    report_unresolved = True            # ambiguous / unknown names are listed in the ingestion report

    def __init__(self, data: dict):
        self.data = data
        self.version = "%s %s" % (data["name"], data["version"])
        self.label = self.version
        self._index: dict[str, list] = {}          # canon alias -> [(kind, ids tuple, alias as written)]
        self._ambiguous: dict[str, tuple] = {}
        for g in data["generics"]:
            self._add(g["id"], "generic_exact", (g["id"],))
            for kind, key in (("synonym", "synonyms"), ("spelling_variant", "spelling_variants"), ("asr_error_alias", "asr_errors"), ("ocr_error_alias", "ocr_errors")):
                for a in g.get(key, []):
                    self._add(a, kind, (g["id"],))
        for b in data["brands"]:
            self._add(b["text"], "brand_exact", tuple(b["generics"]))     # component order is part of the entry: a multi-component strength is read in this order
        for a in data.get("ambiguous", []):
            self._ambiguous[_canon(a["text"])] = (a["text"], [tuple(c.split("+")) for c in a["candidates"]], a["reason"])
        self.salts = {s.lower() for s in data.get("salts", [])}
        rel = data.get("release_types", {})
        self.release = {k.lower(): v for k, v in rel.items()}
        self._release_words = sorted(self.release, key=len, reverse=True)
        self.entries = {a: sorted({i for e in v for i in e[1]}) for a, v in self._index.items()}     # compatibility with Lexicon.entries (size, listing)

    @classmethod
    def load(cls, path: str | None = None) -> "DrugLex":
        with open(path or DEFAULT_PATH, encoding="utf-8") as fh:
            return cls(json.load(fh))

    def knows(self, word: str) -> bool:
        """Is this single written word a listed alias, brand or ambiguous stem (any kind, any modality)? Used only to find where a medication statement starts."""
        c = _canon(word)
        return c in self._index or c in self._ambiguous

    def _add(self, alias, kind, ids):
        self._index.setdefault(_canon(alias), []).append((kind, ids, alias))

    # ---- release types and salts
    def _strip_release(self, words: list):
        """Release-type words inside the name (not the context), removed from the name and recorded."""
        found, out, i = [], [], 0
        while i < len(words):
            took = False
            for rw in self._release_words:
                n = rw.count(" ") + 1
                if " ".join(words[i:i + n]) == rw:
                    found.append({"text": rw, "type": self.release[rw], "where": "name"})
                    i += n
                    took = True
                    break
            if not took:
                out.append(words[i])
                i += 1
        return out, found

    def _context_release(self, context: str | None, already: list) -> list:
        """Release codes written next to the name in the same statement ("Metformin 500 mg SR"). Short codes count only in capitals, so "Mr." or "er" are not release types."""
        if not context:
            return []
        have = {r["type"] for r in already}
        out = []
        for rw in self._release_words:
            if len(rw) <= 2:
                rx = r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(rw.upper())
                flags = 0
            else:
                rx = r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(rw).replace(r"\ ", r"\s+")
                flags = re.IGNORECASE
            m = re.search(rx, context, flags)
            if m and self.release[rw] not in have:
                out.append({"text": m.group(0), "type": self.release[rw], "where": "statement"})
                have.add(self.release[rw])
        return out

    def _single(self, canon: str, modality):
        """(status, ...) for a canonical alias string: resolved (kind, ids, alias) | ambiguous | wrong-modality | None."""
        hits = self._index.get(canon)
        if canon in self._ambiguous:
            text, cands, why = self._ambiguous[canon]
            return "ambiguous", text, cands, why
        if not hits:
            return None
        allowed = []
        blocked = []
        for kind, ids, alias in hits:
            if kind == "asr_error_alias" and modality != _SPEECH:
                blocked.append((kind, ids, alias))
            elif kind == "ocr_error_alias" and modality != _DOC:
                blocked.append((kind, ids, alias))
            else:
                allowed.append((kind, ids, alias))
        if not allowed:
            return "blocked", blocked[0][2], [b[1] for b in blocked], "%s_not_valid_for_%s_source" % (blocked[0][0], modality or "this")
        id_sets = sorted({a[1] for a in allowed})
        if len(id_sets) > 1:
            return "ambiguous", allowed[0][2], id_sets, "alias_maps_to_more_than_one_identity"
        order = ["generic_exact", "brand_exact", "synonym", "spelling_variant", "ocr_error_alias", "asr_error_alias"]
        best = sorted(allowed, key=lambda a: order.index(a[0]))[0]
        return "resolved", best[2], best[1], best[0]

    # ---- the public interface
    def lookup(self, name: str, modality: str | None = None, context: str | None = None) -> Resolution:
        norm = normalize_name(name)
        words = _canon(name).split()
        mk = lambda status, **kw: Resolution(status, name, norm, lexicon=self.version, **kw)
        words, rel = self._strip_release(words)
        rel += self._context_release(context, rel)
        if not words:
            return mk("unknown", reason="empty_name", release_types=rel)
        # salts are removed only from the END of a multi-word name and only when the remainder is recognised afterwards
        salts = []
        base = list(words)
        while len(base) > 1 and base[-1] in self.salts:
            salts.insert(0, base.pop())
        for cand_words, removed in ((base, salts), (words, [])):
            res = self._resolve_words(cand_words, modality)
            if res is None:
                continue
            status, alias, payload, kind = res
            method = kind + ("+salt_removed" if removed else "")
            if status == "resolved":
                return mk("resolved", ids=list(payload), alias=alias, method=method, release_types=rel, salts_removed=removed)
            if status == "ambiguous":
                return mk("ambiguous", alias=alias, reason=kind, candidates=["+".join(sorted(c)) for c in payload], release_types=rel, salts_removed=removed)
            return mk("unknown", alias=alias, reason=kind, candidates=["+".join(sorted(c)) for c in payload], release_types=rel, salts_removed=removed)
        return mk("unknown", reason="not_in_lexicon", release_types=rel)

    def _resolve_words(self, words: list, modality):
        whole = " ".join(words)
        r = self._single(whole, modality)
        if r is not None:
            if r[0] == "resolved":
                return "resolved", r[1], r[2], r[3]
            return r[0] if r[0] != "blocked" else "unknown", r[1], r[2], r[3]
        # a combination written as separate ingredient names: every component must be a plain generic / synonym / spelling variant (never a brand, an ASR guess or a stem)
        parts = [p for p in re.split(r"\s*(?:\+|/|&|\band\b|,)\s*|\s+", whole) if p]
        if len(parts) >= 2:
            ids = set()
            for p in parts:
                s = self._single(p, modality)
                if s is None or s[0] != "resolved" or s[3] not in ("generic_exact", "synonym", "spelling_variant"):
                    return None
                ids.update(s[2])
            if len(ids) >= 2:
                return "resolved", whole, sorted(ids), "combination_components"
        return None
