# Decision Note: E17, evidence locators and primary event matching

**Status:** Draft v0.1, accompanies specification Draft v0.3.3. **E17 stays open.** This note compares the options and
recommends one; nothing in the protocol, the reference scorer or the fixtures has been changed to implement either.
**Date:** 2026-11-04
**Decision needed from:** the project owner (E17 in `02-evaluation-protocol.md` §10).

## 1. The problem in one paragraph

Since v0.3.2 the primary matching refuses to use scored values to decide which output belongs to which gold event. When an
encounter holds two or more gold events with the same ingredient set (the same drug at two strengths), the only value-free
way to tell them apart is an evidence-locator anchor. A system that supplies no locators cannot be matched there: both of its
outputs become surplus (accepted, therefore incorrect) and both gold events are missed, even if every value is right.

Stylised illustration (`analysis/scorer_fixtures/e17_impact.py`, `e17_impact.json`): a **flawless** system with no locators,
scored on encounters where a share *f* contains such an ambiguous pair, has IAR = *f* and review rate = *f* under the
primary matching (0 with locators, and 0 under the value-assisted variant). With *f* = 5%, 10%, 25% the flawless system has
IAR 5%, 10%, 25%. **Any share of ambiguous encounters above 2% would make the 2% target unattainable for a system without
locators.** The real share is a generator parameter that does not exist yet; the pilot must measure it.

## 2. Options

**A. Require evidence locators from every system, including B0 and B1-local.**

**B. Keep locators optional and change the primary matching so that locator-free systems are not disadvantaged.** The
following variants of B were considered:
- **B1. Value-assisted matching as primary** (the v0.2 rule: strength agreement, then generator order). Simple, reintroduces
  value-dependent matching.
- **B2. Reading-order alignment:** match within a class by the order in which events appear in the source. Needs the generator's
  canonical order to equal the order a system emits, which no rule guarantees (dictation order, history order, merged sources).
- **B3. Benchmark-supplied segmentation:** give every system pre-segmented medication lines or utterances as input and ask it
  to refer to a segment id. Value-free and fair, but it removes line detection from the task, so it changes what the
  benchmark measures.

## 3. Comparison

| Aspect | A. Locators required | B1. Value-assisted primary | B2. Reading order | B3. Supplied segments |
|---|---|---|---|---|
| Matching | Anchor overlap; no scored value used | Strength agreement decides ambiguous classes | Order decides; fails when orders differ | Segment id decides |
| Gaming exposure | None from values; a locator can be copied or misleading but cannot help (F04c, F21) | Real: listing several strengths can be matched by the printed strength; in the fuzz run hedging, duplicating and splitting lowered both rates in 140, 132 and 373 of 15,487 comparable cases, against 168, 0 and 0 under anchors | Low, but mis-orders become false errors | None |
| B0 / B2 baselines | Natural: OCR boxes, ASR timestamps, history record ids | No change | No change | Easy |
| B1-local (VLM) | **Burden:** a small VLM may not give reliable boxes; needs a prompt and parser, or an adapter | No change | No change | Easy |
| Fairness | Same rule for all, unequal effort. Penalises a system for a capability unrelated to medication correctness unless an adapter is provided | Same rule for all; favours systems that list many candidates | Penalises systems with a different but valid order | Equal, but changes the task |
| Effect on the primary endpoint | Locator-free systems fail ambiguous encounters (IAR = f for a flawless one) | Not affected by locators; endpoint partly depends on strength agreement | Depends on order agreement | Not affected |
| Cost | Locator prompt/parser/adapter for B1 | None | Needs a canonical-order rule | Changes the input; redefines the benchmark |

A property worth stating plainly: **no value-free rule can credit a system that gives no locators for getting the strengths
right**, because the information that tells the two events apart is the strength itself. Every variant of B therefore
either reintroduces value-dependence (B1), relies on an unreliable proxy (B2), or changes the task (B3).

## 4. Recommendation (not adopted)

**Option A**, with two safeguards that are not yet designed or implemented:

1. **A benchmark-supplied locator adapter** for systems that cannot natively output locators: it aligns each field the system
   outputs to the token boxes (or timestamps) of the *fixed* OCR and ASR components, using only the system's own output
   text and never gold. This removes most of the capability burden on B1-local without reintroducing value-dependent matching
   against gold. It needs its own design and fixtures, and its alignment errors become part of the matching error.
2. **Mandatory reporting of the value-assisted variant** (already required, protocol §4.10) next to every primary result,
   so the reader sees how much a headline depends on anchors.

Reasons: A keeps the property that took v0.3.2 to establish (matching cannot reward correctness), the burden falls on a
well-defined engineering step, and the hypothesis stays about reconciliation, not about segmentation. **If the owner prefers
B**, the least bad is B1 (value-assisted as primary) with the exposure disclosed, not B2 or B3.

## 5. What the owner must still decide

- A or B (and which variant of B).
- If A: whether a locator adapter is acceptable for baselines, and who builds it.
- The target share of ambiguous encounters in the generator, which determines how much this matters (`f` above).
- Whether a system that fails to supply locators is reported as "not comparable" rather than scored.

Until then the protocol keeps its v0.3.2 behaviour and the freeze checklist keeps E17 as a blocker.
