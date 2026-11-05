"""IMR-DrugLex and medication entity resolution: correct matches, ambiguity, unknown names, false merges, provenance, integration, E3 without gold leakage."""
import copy
import json
import os
import unittest

import e1_common as C  # noqa: F401
import ingest_helpers as H
from imedrecon import schema as S
from imedrecon.evaluation import evaluation_to_json
from imedrecon.ingest import pilot_bridge
from imedrecon.ingest.druglex import DEFAULT_PATH, DrugLex
from imedrecon.ingest.pipeline import IngestPipeline
from imedrecon.pilot import catalog
from imedrecon.pilot.generate import generate_pilot
from imedrecon.timeline import build_timeline

LEX = DrugLex.load()


def look(name, modality="document", ctx=None):
    return LEX.lookup(name, modality, ctx)


class Matching(unittest.TestCase):
    def test_generic_synonym_spelling_and_brand(self):
        for name, ids, method in (("Metformin", ["metformin"], "generic_exact"), ("METFORMIN", ["metformin"], "generic_exact"), ("Acetaminophen", ["paracetamol"], "synonym"),
                                  ("Paracetamole", ["paracetamol"], "spelling_variant"), ("Pyrexin", ["paracetamol"], "brand_exact"),
                                  ("Glucora-G", ["metformin", "glimepiride"], "brand_exact"), ("Glucora G", ["metformin", "glimepiride"], "brand_exact")):
            r = look(name)
            self.assertEqual((r.status, r.ids, r.method), ("resolved", ids, method), name)

    def test_salt_words_are_removed_and_recorded_not_merged_blindly(self):
        r = look("Amlodipine besylate")
        self.assertEqual((r.ids, r.method, r.salts_removed), (["amlodipine"], "generic_exact+salt_removed", ["besylate"]))
        self.assertEqual(r.original, "Amlodipine besylate")
        self.assertEqual(look("Metformin Hydrochloride").salts_removed, ["hydrochloride"])
        # a salt word never makes an unknown name known
        self.assertEqual(look("Zentora Hydrochloride").status, "unknown")
        # a bare salt word is not a medication
        self.assertEqual(look("Hydrochloride").status, "unknown")

    def test_release_type_is_recorded_separately(self):
        r = look("Metformin", ctx="Tab Metformin SR 500 mg BD")
        self.assertEqual((r.ids, [x["type"] for x in r.release_types]), (["metformin"], ["sustained_release"]))
        r = look("Metformin Extended Release")
        self.assertEqual((r.ids, [x["type"] for x in r.release_types]), (["metformin"], ["extended_release"]))
        self.assertEqual(look("Metformin", ctx="Tab Metformin 500 mg").release_types, [])
        self.assertEqual(look("Metformin", ctx="Mr. Rao takes Metformin 500 mg").release_types, [])          # "Mr." is not MR
        self.assertEqual(look("Metformin", ctx="metformin er visit").release_types, [])                       # short codes count only in capitals

    def test_strength_of_a_combination_matched_from_separate_names_is_not_assigned_by_position(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Metformin Glimepiride 500/1 mg BD"])], pipeline())
        m = res.record.mentions[0]
        self.assertEqual(sorted(i.generic_id for i in m.ingredients), ["glimepiride", "metformin"])
        self.assertTrue(all(i.strength_value is None for i in m.ingredients))
        self.assertIn("strength_order_unverified_for_combination", [u.reason for u in res.report.unresolved])

    def test_combination_of_plain_generics(self):
        self.assertEqual(look("metformin glimepiride").ids, ["glimepiride", "metformin"])
        self.assertEqual(look("Metformin + Glimepiride").method, "combination_components")
        self.assertEqual(look("glimepiride/metformin").ids, ["glimepiride", "metformin"])
        # a brand or an ASR guess is never expanded inside a combination
        self.assertNotEqual(look("Pyrexin glimepiride").status, "resolved")
        self.assertNotEqual(look("amlodobene metformin", "speech").status, "resolved")

    def test_asr_aliases_apply_to_speech_only(self):
        r = look("Amlodobene", "speech")
        self.assertEqual((r.status, r.ids, r.method, r.alias), ("resolved", ["amlodipine"], "asr_error_alias", "amlodobene"))
        r = look("Amlodobene", "document")
        self.assertEqual((r.status, r.ids), ("unknown", None))
        self.assertIn("not_valid_for_document", r.reason)

    def test_original_text_and_version_are_always_kept(self):
        r = look("  Tab. PYREXIN ")
        self.assertEqual(r.original, "  Tab. PYREXIN ")
        self.assertEqual((r.alias, r.lexicon), ("Pyrexin", "IMR-DrugLex 1.0.0"))
        self.assertEqual(json.loads(json.dumps(r.to_json()))["canonical_ids"], ["paracetamol"])


class Unresolved(unittest.TestCase):
    def test_unknown_names_stay_unknown(self):
        for n in ("Zentora", "Vitrix", "Dolo", "Xyzzy", "Metforix"):          # Metforix is a pilot held-out brand: deliberately not in the table
            r = look(n)
            self.assertEqual((r.status, r.ids, r.method), ("unknown", None, None), n)

    def test_ambiguous_stems_stay_ambiguous_with_candidates(self):
        r = look("Glim")
        self.assertEqual((r.status, r.ids, r.candidates), ("ambiguous", None, ["glimepiride", "glipizide"]))
        r = look("Telmi")
        self.assertEqual(r.status, "ambiguous")
        self.assertIn("hydrochlorothiazide+telmisartan", r.candidates)

    def test_no_fuzzy_matching(self):
        for n in ("Metformn", "Amlodipinee", "Glimepirid", "Atorvastatn", "Pantoprazol"):          # near misses are not guessed, even when obvious to a reader
            self.assertEqual(look(n).status, "unknown", n)

    def test_look_alike_brands_are_never_merged(self):
        pairs = (("Glimera", "Glumera"), ("Telmira", "Telmira-H"), ("Glucora", "Glucora-G"), ("Amlovex", "Amlodin"))
        out = {n: look(n).ids for p in pairs for n in p}
        self.assertEqual(out["Glimera"], ["glimepiride"])
        self.assertEqual(out["Glumera"], ["glipizide"])
        self.assertEqual(out["Telmira"], ["telmisartan"])
        self.assertEqual(out["Telmira-H"], ["telmisartan", "hydrochlorothiazide"])
        self.assertEqual(out["Glucora"], ["metformin"])
        self.assertEqual(out["Glucora-G"], ["metformin", "glimepiride"])
        for a, b in pairs[:3]:
            self.assertNotEqual(out[a], out[b])

    def test_a_single_ingredient_is_not_its_combination(self):
        self.assertNotEqual(look("telmisartan").ids, look("telmisartan hctz").ids)
        self.assertNotEqual(look("amoxicillin").ids, look("amoxicillin clavulanate").ids)

    def test_data_file_integrity(self):
        with open(DEFAULT_PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        self.assertEqual((d["name"], d["version"]), ("IMR-DrugLex", "1.0.0"))
        for b in d["brands"]:
            self.assertNotIn(b["text"], catalog.HELD_OUT_BRANDS)
        seen = {}
        for alias, entries in LEX._index.items():
            kinds_ids = {e[1] for e in entries if e[0] not in ("asr_error_alias", "ocr_error_alias")}
            self.assertLessEqual(len(kinds_ids), 1, "alias %r maps to different identities: %s" % (alias, kinds_ids))
            seen[alias] = entries
        for a in LEX._ambiguous:
            self.assertNotIn(a, LEX._index, "an ambiguous stem must not also be an exact alias")
        for g in d["generics"]:
            self.assertTrue(set(g["id"].split("+")))
        self.assertEqual(look("Metformin").lexicon, LEX.version)


def pipeline(lex=LEX):
    return IngestPipeline(lexicon=lex)


class Integration(unittest.TestCase):
    def two_encounters(self):
        return [H.encounter("E1", "2025-01-06", rx=["Tab. Pyrexin 500 mg BD"], speech=["Start paracetamol 500 milligram twice a day."]),
                H.encounter("E2", "2025-04-07", rx=["Tab. Paracetamol 500 mg BD"], speech=["Continue acetaminophen 500 milligram twice a day."])]

    def test_brand_synonym_and_generic_become_one_event_and_one_lineage(self):
        res = H.ingest(self.two_encounters(), pipeline())
        self.assertEqual(len(res.record.events), 2)
        self.assertEqual({e.lineage_id for e in res.record.events}, {"L-SYS-paracetamol"})
        self.assertEqual(len(res.record.events[0].mention_ids), 2)
        self.assertEqual(res.report.validation_problems, [])
        tl = res.timeline()
        self.assertEqual([i.code for i in tl.issues], [])
        self.assertEqual(len(tl.points[1].entries), 1)

    def test_without_the_lexicon_they_stay_separate(self):
        res = H.ingest(self.two_encounters(), IngestPipeline())
        self.assertEqual(len(res.record.events), 4)

    def test_resolution_is_traceable_in_the_report_and_the_record(self):
        res = H.ingest(self.two_encounters(), pipeline())
        by_text = {m.resolution["original_text"]: m.resolution for m in res.report.mentions}
        self.assertEqual(by_text["Pyrexin"]["method"], "brand_exact")
        self.assertEqual(by_text["acetaminophen"]["method"], "synonym")
        self.assertEqual(by_text["Pyrexin"]["lexicon"], "IMR-DrugLex 1.0.0")
        m = next(x for x in res.record.mentions if "Pyrexin" in x.rendered_text)
        self.assertEqual((m.ingredients[0].generic_id, m.brand), ("paracetamol", "pyrexin"))             # the written brand is kept next to the canonical id
        self.assertIn("pyrexin", m.rendered_text.lower())
        self.assertEqual(res.report.config["lexicon"], "IMR-DrugLex 1.0.0")

    def test_strength_dose_frequency_formulation_stay_separate_from_identity(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab Metformin Hydrochloride SR 500 mg 1 tab BD after food"])], pipeline())
        m = res.record.mentions[0]
        self.assertEqual([(i.generic_id, i.strength_value, i.strength_unit) for i in m.ingredients], [("metformin", 500.0, "mg")])
        self.assertEqual((m.formulation, m.frequency.raw_notation, m.dose_quantity.value), ("tablet", "BD", 1))
        info = res.report.mentions[0]
        self.assertIn("release_type:sustained_release", info.flags)
        self.assertEqual(info.resolution["salts_removed"], ["hydrochloride"])
        self.assertEqual(sorted(m.evidence), ["dose_quantity", "food_timing", "formulation", "frequency", "identity", "strength"])

    def test_speech_asr_error_resolves_but_the_same_text_on_a_prescription_does_not(self):
        sp = H.ingest([H.encounter("E1", "2025-01-06", speech=["Start amlodobene 5 milligram once daily."])], pipeline())
        self.assertEqual(sp.record.mentions[0].ingredients[0].generic_id, "amlodipine")
        self.assertEqual(sp.report.mentions[0].resolution["method"], "asr_error_alias")
        rx = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Amlodobene 5 mg OD"])], pipeline())
        self.assertEqual(rx.record.mentions[0].ingredients[0].generic_id, S.UNMAPPED)
        self.assertEqual([(u.field, u.reason.split("_not")[0]) for u in rx.report.unresolved if u.field == "identity_resolution"], [("identity_resolution", "asr_error_alias")])

    def test_ambiguous_and_unknown_names_are_unmapped_and_reported_and_do_not_merge(self):
        encs = [H.encounter("E1", "2025-01-06", rx=["Tab. Glim 1 mg OD", "Tab. Zentora 10 mg OD", "Tab. Glimepiride 1 mg OD"])]
        res = H.ingest(encs, pipeline())
        ids = {m.rendered_text.split()[1].lower(): [i.generic_id for i in m.ingredients] for m in res.record.mentions}
        self.assertEqual(ids["glim"], [S.UNMAPPED])
        self.assertEqual(ids["zentora"], [S.UNMAPPED])
        self.assertEqual(ids["glimepiride"], ["glimepiride"])
        self.assertEqual(len(res.record.events), 3)                                                     # three different identities, none merged
        items = {u.raw: (u.reason, u.candidates) for u in res.report.unresolved if u.field == "identity_resolution"}
        self.assertEqual(items["Glim"][1], ["glimepiride", "glipizide"])
        self.assertEqual(items["Zentora"][0], "not_in_lexicon")
        unmapped = [e for e in res.record.events if e.unmapped]
        self.assertEqual(len(unmapped), 2)
        self.assertEqual(res.report.validation_problems, [])

    def test_name_that_contradicts_the_strength_components_is_not_trusted(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Glucora 1000/2 mg OD"])], pipeline())
        m = res.record.mentions[0]
        self.assertEqual([i.generic_id for i in m.ingredients], [S.UNMAPPED])
        self.assertEqual(res.report.mentions[0].resolution["reason"], "name_conflicts_with_strength_components")
        self.assertEqual(res.report.mentions[0].resolution["candidates"], ["metformin"])
        self.assertNotIn("strength", m.evidence)
        ok = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Glucora-G 1000/2 mg OD"])], pipeline()).record.mentions[0]
        self.assertEqual([(i.generic_id, i.strength_value) for i in ok.ingredients], [("metformin", 1000.0), ("glimepiride", 2.0)])

    def test_identity_resolution_does_not_leak_into_the_scored_unresolved_fields(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Zentora 10 mg OD"])], pipeline())
        self.assertNotIn("identity_resolution", res.record.events[0].unresolved_fields)
        self.assertEqual(res.record.events[0].stated_fields.count("identity"), 1)

    def test_history_rows_are_resolved_too(self):
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Paracetamol 500 mg BD"], history=[["2024-12-01", "Pyrexin", "500 mg", "BD", "", "Active", ""]])], pipeline())
        self.assertEqual(len(res.record.events), 1)
        self.assertEqual(res.record.events[0].history_mention_ids != [], True)

    def test_a_custom_user_lexicon_still_works(self):
        from imedrecon.ingest.to_schema import Lexicon
        res = H.ingest([H.encounter("E1", "2025-01-06", rx=["Tab. Foo 10 mg OD"])], IngestPipeline(lexicon=Lexicon({"Foo": ["bar"]})))
        m = res.record.mentions[0]
        self.assertEqual([i.generic_id for i in m.ingredients], ["bar"])
        self.assertEqual(res.report.mentions[0].resolution["method"], "user_table")

    def test_deterministic(self):
        a = H.ingest(self.two_encounters(), pipeline()).to_json()
        b = H.ingest(self.two_encounters(), pipeline()).to_json()
        self.assertEqual(a, b)


class PilotEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = generate_pilot(0, 12)

    def test_no_false_merges_and_the_held_out_brands_stay_unresolved(self):
        ev, st = pilot_bridge.run_pilot(self.ds, pipeline())
        self.assertEqual(st["identity"]["wrong"], 0)
        self.assertGreater(st["identity"]["resolved_correct"], 100)
        self.assertEqual(st["validation_problems"], 0)
        self.assertEqual(ev.rates["provenance_valid_rate"], 1.0)
        self.assertEqual(ev.rates["invented_status_rate"], 0.0)
        res = pipeline().ingest_recognized(self.ds.patients[0].patient_id, pilot_bridge.pilot_inputs(self.ds.patients[0]))
        for m in res.record.mentions:
            if any(b.lower() in m.rendered_text.lower() for b in catalog.HELD_OUT_BRANDS):
                self.assertEqual([i.generic_id for i in m.ingredients][0], S.UNMAPPED)

    def test_resolution_improves_over_no_lexicon(self):
        a, _ = pilot_bridge.run_pilot(self.ds)
        b, _ = pilot_bridge.run_pilot(self.ds, pipeline())
        self.assertGreater(b.prf["event_pairs"].micro.f1, a.prf["event_pairs"].micro.f1)

    def test_output_does_not_depend_on_gold_events_pairs_or_ids(self):
        p = self.ds.patients[0]
        r1 = pipeline().ingest_recognized(p.patient_id, pilot_bridge.pilot_inputs(p)).to_json()
        q = copy.deepcopy(p)
        q.events, q.pairs = [], []
        r2 = pipeline().ingest_recognized(q.patient_id, pilot_bridge.pilot_inputs(q)).to_json()
        self.assertEqual(r1, r2)

    def test_evaluation_is_deterministic(self):
        a, _ = pilot_bridge.run_pilot(self.ds, pipeline())
        b, _ = pilot_bridge.run_pilot(self.ds, pipeline())
        self.assertEqual(evaluation_to_json(a), evaluation_to_json(b))

    def test_the_lexicon_module_reads_no_gold_side_code(self):
        import ast
        with open(os.path.join(C.SRC, "imedrecon", "ingest", "druglex.py"), encoding="utf-8") as fh:
            src = fh.read()
        names = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names}
        for bad in ("pilot", "labels", "generate", "evaluation", "catalog"):
            self.assertFalse(any(bad in n for n in names), (bad, names))


if __name__ == "__main__":
    unittest.main()
