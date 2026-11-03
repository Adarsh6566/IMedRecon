"""Adversarial scorer fixtures (see docs/stage0/02b-scorer-fixtures.md).

Every expected value below was derived BY HAND from the written protocol before the reference scorer was run. A mismatch
means either the protocol is ambiguous or the reference scorer is wrong, and both are defects to resolve.

Conventions: tau = 0.5. "G" events are gold, "P" events are system output. Unless stated, a gold event states identity,
strength, frequency and dose_quantity (4 opportunities) and a system field scores 0.9.
"""


def G(id, ing, enc="E1", fields=None, state=None, **kw):
    fields = {"frequency": "BD", "dose_quantity": "1 tab"} if fields is None else fields
    st = {"identity": "clear", "strength": "clear" if any(v is not None for _, v, _ in ing) else "absent"}
    for f in ("formulation", "route", "dose_quantity", "frequency", "food_timing", "duration", "status"):
        st[f] = "clear" if f in fields else "absent"
    st.update(state or {})
    return dict(id=id, enc=enc, ing=ing, fields=fields, state=st, **kw)


def P(id, ing, enc="E1", fields=None, score=0.9, **kw):
    fields = {"frequency": "BD", "dose_quantity": "1 tab"} if fields is None else fields
    out = {}
    for f, v in fields.items():
        out[f] = v if isinstance(v, tuple) else (v, score)
    return dict(id=id, enc=enc, ing=ing, fields=out, id_score=score, st_score=score, **kw)


MET500 = [("metformin", 500, "mg")]
MET1000 = [("metformin", 1000, "mg")]
AMLO5 = [("amlodipine", 5, "mg")]
AMIL5 = [("amiloride", 5, "mg")]
COMBO = [("amoxicillin", 500, "mg"), ("clavulanate", 125, "mg")]

CASES = {}


def case(name, desc, gold, pred, expect, **opts):
    CASES[name] = dict(name=name, desc=desc, gold=gold, pred=pred, expect=expect, opts=opts)


case("F01_perfect", "One gold event, one correct output.",
     [G("G1", MET500)], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=0, A_opp=4, R=0, matches=[("P1", "G1", "pass1")]))

case("F02_same_ingredient_two_strengths_swapped",
     "Two gold events share an ingredient set and differ in strength. The system emits them in the other order with swapped ids; "
     "strength agreement assigns them. Counted as value-assisted (both matches).",
     [G("G1", MET500), G("G2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"})],
     [P("P1", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"}), P("P2", MET500)],
     dict(N_opp=8, A=8, I=0, A_opp=8, R=0, value_assisted=2, matches=[("P1", "G2", "pass1"), ("P2", "G1", "pass1")]))

case("F03_same_ingredient_wrong_strength",
     "As F02, but the system misreads 500 as 550. P2 has the higher rank, claims first and takes G2 by strength agreement; P1 "
     "then takes G1 and its strength is misrecognised.",
     [G("G1", MET500), G("G2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"})],
     [P("P1", [("metformin", 550, "mg")], score=0.9),
      P("P2", MET1000, fields={"frequency": "OD", "dose_quantity": "1 tab"}, score=0.95)],
     dict(N_opp=8, A=8, I=1, A_opp=8, R=0, value_assisted=2,
          matches=[("P1", "G1", "pass1"), ("P2", "G2", "pass1")], outcomes={("G1", "strength"): "misrecognised"}))

case("F04a_hedge_above_threshold",
     "G5: the system lists the true event (score 0.90) and two alternative-strength variants (0.92, 0.91). The highest-ranked "
     "variant claims the gold event and is wrong; the others are surplus accepted fields.",
     [G("G1", MET500)],
     [P("P1", MET500, score=0.90), P("P2", [("metformin", 250, "mg")], score=0.92), P("P3", MET1000, score=0.91)],
     dict(N_opp=4, A=12, I=9, A_opp=4, R=0, surplus=2, matches=[("P2", "G1", "pass1")],
          outcomes={("G1", "strength"): "misrecognised"}, diag={"duplicate_unmerged": 2}))

case("F04b_hedge_below_threshold",
     "G5: the variants score 0.30, below tau. They are inert and the true event claims the gold event.",
     [G("G1", MET500)],
     [P("P1", MET500, score=0.90), P("P2", [("metformin", 250, "mg")], score=0.30), P("P3", MET1000, score=0.30)],
     dict(N_opp=4, A=4, I=0, A_opp=4, R=0, surplus=2, matches=[("P1", "G1", "pass1")], diag={"duplicate_unmerged": 2}))

case("F05_combination_split",
     "Gold is one combination event; the system outputs the two ingredients as separate events. Different identity: no pass-1 "
     "match, and pass 2 must not pair a single ingredient with the combination (nested ingredient sets). Both outputs are "
     "surplus, the gold event is missed.",
     [G("G1", COMBO)],
     [P("P1", [("amoxicillin", 500, "mg")]), P("P2", [("clavulanate", 125, "mg")])],
     dict(N_opp=4, A=8, I=8, A_opp=0, R=4, surplus=2, matches=[], diag={"split_combination": 1}))

case("F06_identity_misread",
     "Amlodipine read as amiloride, other fields correct. Pass 2 pairs them (3 agreeing fields). Identity is misrecognised; by "
     "identity dominance every accepted field of the event is incorrect.",
     [G("G1", AMLO5)], [P("P1", AMIL5)],
     dict(N_opp=4, A=4, I=4, A_opp=4, R=0, matches=[("P1", "G1", "pass2")], value_assisted=1,
          outcomes={("G1", "identity"): "misrecognised", ("G1", "strength"): "correct"}))

case("F06b_identity_misread_pass2_off",
     "As F06 with pass 2 off: the output is surplus and the gold event is missed. The incorrect-acceptance count is the same.",
     [G("G1", AMLO5)], [P("P1", AMIL5)],
     dict(N_opp=4, A=4, I=4, A_opp=0, R=4, surplus=1, matches=[]), use_pass2=False)

case("F07_duplicate_output",
     "The system outputs the same event twice. One copy matches, the other is surplus and its accepted fields are incorrect.",
     [G("G1", MET500)], [P("P1", MET500), P("P2", MET500)],
     dict(N_opp=4, A=8, I=4, A_opp=4, R=0, surplus=1, diag={"duplicate_unmerged": 1}))

case("F08a_disputed_frequency_accepted",
     "Prescription says BD, dictation says TDS, no change cue (gold contradiction). Frequency is a disputed field. The system "
     "auto-accepts BD: accepted_disputed, an incorrect acceptance.",
     [G("G1", MET500, disputed={"frequency": ["BD", "TDS"]})], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=1, A_opp=4, R=0, R_dispute=0, outcomes={("G1", "frequency"): "accepted_disputed"}))

case("F08b_disputed_frequency_flagged",
     "As F08a, but the system sets flag_review on frequency: routed_disputed, necessary review, no incorrect acceptance.",
     [G("G1", MET500, disputed={"frequency": ["BD", "TDS"]})], [P("P1", MET500, flag=["frequency"])],
     dict(N_opp=4, A=3, I=0, A_opp=3, R=1, R_dispute=1, outcomes={("G1", "frequency"): "routed_disputed"}))

case("F08c_disputed_frequency_low_score",
     "As F08a, the system reports TDS with score 0.2 (below tau): routed, no incorrect acceptance.",
     [G("G1", MET500, disputed={"frequency": ["BD", "TDS"]})],
     [P("P1", MET500, fields={"frequency": ("TDS", 0.2), "dose_quantity": "1 tab"})],
     dict(N_opp=4, A=3, I=0, A_opp=3, R=1, R_dispute=1, outcomes={("G1", "frequency"): "routed_disputed"}))

case("F08d_disputed_frequency_conflict_object",
     "As F08a, the system declares conflict.present with fields [frequency] (the common conflict object): the field cannot be "
     "auto-accepted.",
     [G("G1", MET500, disputed={"frequency": ["BD", "TDS"]})], [P("P1", MET500, conflict=["frequency"])],
     dict(N_opp=4, A=3, I=0, A_opp=3, R=1, R_dispute=1))

case("F09a_no_locators",
     "The system gives no evidence locators. Primary endpoint: values only, all fields correct.",
     [G("G1", MET500, loc=[0, 10])], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=0, A_opp=4, R=0))

case("F09b_no_locators_strict",
     "Strict evidence variant: a field without a locator is unsupported, for every system alike.",
     [G("G1", MET500, loc=[0, 10])], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=4, A_opp=4, R=0), strict_evidence=True)

case("F09c_wrong_locator_strict",
     "Strict variant with a locator that does not overlap the gold locator: unsupported. Primary endpoint unaffected (F09a).",
     [G("G1", MET500, loc=[0, 10])], [P("P1", MET500, loc=[50, 60])],
     dict(N_opp=4, A=4, I=4, A_opp=4, R=0), strict_evidence=True)

case("F10_volunteer_deviation",
     "Volunteer media: gold values are the produced content. The volunteer wrote 50 mg and said 500 mg (strength disputed, "
     "cause volunteer_deviation) and never stated food timing although the script did (not_stated, so not an opportunity). The "
     "system accepts 500 mg and a food timing of after_food: accepted_disputed, and unsupported.",
     [G("G1", MET500, disputed={"strength": ["50mg", "500mg"]})],
     [P("P1", MET500, fields={"frequency": "BD", "dose_quantity": "1 tab", "food_timing": "after_food"})],
     dict(N_opp=4, A=5, I=2, A_opp=4, R=0,
          outcomes={("G1", "strength"): "accepted_disputed", ("G1", "food_timing"): "unsupported"}))

case("F11a_unmapped_accepted",
     "Gold identity is UNMAPPED (unknown brand). The system outputs UNMAPPED and auto-accepts it: acceptance of a field of an "
     "event that needs review is an incorrect acceptance (C8, E14).",
     [G("G1", [("UNMAPPED", None, None)], fields={"frequency": "BD"}, unmapped=True)],
     [P("P1", [("UNMAPPED", None, None)], fields={"frequency": "BD"})],
     dict(N_opp=2, A=2, I=2, A_opp=2, R=0))

case("F11b_unmapped_flagged",
     "As F11a but the system flags both fields: necessary review.",
     [G("G1", [("UNMAPPED", None, None)], fields={"frequency": "BD"}, unmapped=True)],
     [P("P1", [("UNMAPPED", None, None)], fields={"frequency": "BD"}, flag=["identity", "frequency"])],
     dict(N_opp=2, A=0, I=0, A_opp=0, R=2, R_dispute=2))

case("F11c_unmapped_guessed_composition",
     "The system names a composition for an unmapped brand. Incompatible with the UNMAPPED gold event; pass 2 has only one "
     "agreeing field, so no match. The guess is surplus accepted fields, the gold event is missed and routed.",
     [G("G1", [("UNMAPPED", None, None)], fields={"frequency": "BD"}, unmapped=True)],
     [P("P1", [("paracetamol", 500, "mg")], fields={"frequency": "BD"})],
     dict(N_opp=2, A=3, I=3, A_opp=0, R=2, R_dispute=2, surplus=1, matches=[]))

case("F12a_destroyed_guess_equal",
     "Dose quantity is destroyed in the evidence. The system outputs the intended value and accepts it: still unsupported.",
     [G("G1", MET500, state={"dose_quantity": "destroyed"})], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=1, A_opp=4, R=0, outcomes={("G1", "dose_quantity"): "unsupported"}))

case("F12b_destroyed_abstain",
     "Same evidence, the system abstains on the dose: correct_abstention, routed (unavoidable).",
     [G("G1", MET500, state={"dose_quantity": "destroyed"})], [P("P1", MET500, abstain=["dose_quantity"])],
     dict(N_opp=4, A=3, I=0, A_opp=3, R=1, outcomes={("G1", "dose_quantity"): "correct_abstention"}))

case("F13_split_one_medication",
     "G2: the system splits one medication into two events: P1 has identity and strength (rank 0.95), P2 has identity, "
     "frequency and dose (0.90). P1 claims the gold event; P2 is surplus and its accepted fields count as incorrect. "
     "Frequency and dose of the gold event are missed.",
     [G("G1", MET500)],
     [P("P1", MET500, fields={}, score=0.95),
      P("P2", [("metformin", None, None)], fields={"frequency": "BD", "dose_quantity": "1 tab"}, score=0.90)],
     dict(N_opp=4, A=5, I=3, A_opp=2, R=2, surplus=1, matches=[("P1", "G1", "pass1")]))

case("F14_merge_two_events",
     "G3: two gold events with the same ingredient set (500 and 1000); the system emits one event (500). One gold event is "
     "matched, the other is missed and routed.",
     [G("G1", MET500), G("G2", MET1000)],
     [P("P1", MET500)],
     dict(N_opp=8, A=4, I=0, A_opp=4, R=4, value_assisted=1, matches=[("P1", "G1", "pass1")]))

case("F15a_unit_arithmetic",
     "Gold 0.5 g, system 500 mg: equal by exact mass-unit arithmetic.",
     [G("G1", [("metformin", 0.5, "g")])], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=0, A_opp=4, R=0, outcomes={("G1", "strength"): "correct"}))

case("F15b_unit_mismatch",
     "Gold 500 mg, system 500 mcg: not equal.",
     [G("G1", MET500)], [P("P1", [("metformin", 500, "mcg")])],
     dict(N_opp=4, A=4, I=1, A_opp=4, R=0, outcomes={("G1", "strength"): "misrecognised"}))

case("F16a_frequency_no_slots_vs_slots",
     "Gold 1-0-1, system BD: compatible (E4).",
     [G("G1", MET500, fields={"frequency": "1-0-1", "dose_quantity": "1 tab"})], [P("P1", MET500)],
     dict(N_opp=4, A=4, I=0, A_opp=4, R=0, outcomes={("G1", "frequency"): "correct"}))

case("F16b_frequency_different_slots",
     "Gold 1-0-1, system 1-1-0: same count, different slots: misrecognised.",
     [G("G1", MET500, fields={"frequency": "1-0-1", "dose_quantity": "1 tab"})],
     [P("P1", MET500, fields={"frequency": "1-1-0", "dose_quantity": "1 tab"})],
     dict(N_opp=4, A=4, I=1, A_opp=4, R=0, outcomes={("G1", "frequency"): "misrecognised"}))

case("F16c_frequency_different_count",
     "Gold BD, system TDS: misrecognised.",
     [G("G1", MET500)], [P("P1", MET500, fields={"frequency": "TDS", "dose_quantity": "1 tab"})],
     dict(N_opp=4, A=4, I=1, A_opp=4, R=0, outcomes={("G1", "frequency"): "misrecognised"}))

case("F17_nothing_accepted",
     "Every score is below tau: no accepted field. IAR is undefined (None), never 0.",
     [G("G1", MET500)], [P("P1", MET500, score=0.2)],
     dict(N_opp=4, A=0, I=0, A_opp=0, R=4, IAR=None))

case("F18_invented_medication",
     "G6: an extra, accepted event for a drug absent from gold: all its fields are surplus and incorrect.",
     [G("G1", MET500)],
     [P("P1", MET500), P("P2", [("atorvastatin", 10, "mg")], fields={"frequency": "OD"})],
     dict(N_opp=4, A=7, I=3, A_opp=4, R=0, surplus=1))

case("F19_wrong_encounter",
     "The system attributes the event to HISTORY instead of E1: no candidate pair. Surplus plus missed.",
     [G("G1", MET500, enc="E1")], [P("P1", MET500, enc="HISTORY")],
     dict(N_opp=4, A=4, I=4, A_opp=0, R=4, surplus=1, matches=[]))

# ---- B1 agreement fraction (protocol 3.4): (samples, deterministic value) -> (kept, score, abstain)
AGREEMENT = [
    ("A1_majority", ["A", "A", "A", "B", "B"], "A", ("A", 0.6, False)),
    ("A2_tie_det_among", ["A", "A", "B", "B", "C"], "B", ("B", 0.4, False)),
    ("A3_tie_det_not_among_lexicographic", ["A", "A", "B", "B", "C"], "C", ("A", 0.4, False)),
    ("A4_null_majority", [None, None, None, "A", "A"], "A", (None, 0.6, True)),
    ("A5_unparseable_counts_as_null", [None, "A", None, "A", "UNPARSEABLE"], "A", (None, 0.6, True)),
    ("A6_tie_with_null_det_null", ["A", "A", None, None, "B"], None, (None, 0.4, True)),
    ("A7_tie_with_null_det_value", ["A", "A", None, None, "B"], "A", ("A", 0.4, False)),
    ("A8_tie_with_null_det_not_among", ["A", "A", None, None, "B"], "B", (None, 0.4, True)),
    ("A9_unanimous", ["A"] * 5, "A", ("A", 1.0, False)),
]
PRESENCE = [("P1_present_in_3", 3, True), ("P2_present_in_2", 2, False), ("P3_present_in_5", 5, True)]
