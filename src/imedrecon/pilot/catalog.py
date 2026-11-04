"""Pilot placeholder catalogue: products, brands and phrase banks used only to render synthetic text.

NOT IMR-DrugLex (specification 3.2, decision D7 open) and NOT clinical knowledge. Generic names are ordinary INN names so that
the identity and combination cases of the specification can be exercised; every BRAND name below is invented, so no brand-to-
composition claim is made about any real product. Strengths are plausible-looking placeholders and are not dosing advice.
Hindi and Telugu phrases are placeholders written without review and must be checked by native speakers before any use
(specification 1.2, 6 rule 5, freeze checklist); every mention carries `phrase_bank_verified = False`.
"""
from dataclasses import dataclass

from ..schema import Frequency


@dataclass(frozen=True)
class Product:
    key: str
    generics: tuple[str, ...]
    strengths: tuple[tuple[float, ...], ...]  # alternative strength tuples, one value per ingredient
    unit: str
    formulation: str
    brands: tuple[str, ...]


PRODUCTS = (
    Product("metformin", ("metformin",), ((500,), (850,), (1000,)), "mg", "tablet", ("Glucora", "Metforix")),
    Product("glimepiride", ("glimepiride",), ((1,), (2,)), "mg", "tablet", ("Glimera",)),
    Product("glipizide", ("glipizide",), ((5,), (10,)), "mg", "tablet", ("Glumera",)),
    Product("metformin_glimepiride", ("metformin", "glimepiride"), ((500, 1), (1000, 2)), "mg", "tablet", ("Glucora-G",)),
    Product("amlodipine", ("amlodipine",), ((2.5,), (5,), (10,)), "mg", "tablet", ("Amlovex", "Amlodin")),
    Product("telmisartan", ("telmisartan",), ((20,), (40,), (80,)), "mg", "tablet", ("Telmira",)),
    Product("telmisartan_hctz", ("telmisartan", "hydrochlorothiazide"), ((40, 12.5), (80, 12.5)), "mg", "tablet", ("Telmira-H",)),
    Product("losartan", ("losartan",), ((25,), (50,)), "mg", "tablet", ("Losartex",)),
    Product("ramipril", ("ramipril",), ((2.5,), (5,)), "mg", "capsule", ("Ramipex",)),
    Product("atorvastatin", ("atorvastatin",), ((10,), (20,), (40,)), "mg", "tablet", ("Atorvia",)),
    Product("rosuvastatin", ("rosuvastatin",), ((5,), (10,), (20,)), "mg", "tablet", ("Rosuvia",)),
    Product("pantoprazole", ("pantoprazole",), ((20,), (40,)), "mg", "tablet", ("Pantoza",)),
    Product("rabeprazole", ("rabeprazole",), ((10,), (20,)), "mg", "tablet", ("Rabezol",)),
    Product("paracetamol", ("paracetamol",), ((500,), (650,)), "mg", "tablet", ("Pyrexin",)),
    Product("levothyroxine", ("levothyroxine",), ((25,), (50,), (100,)), "mcg", "tablet", ("Thyrova",)),
    Product("cetirizine", ("cetirizine",), ((10,),), "mg", "tablet", ("Cetrilex",)),
    Product("azithromycin", ("azithromycin",), ((250,), (500,)), "mg", "tablet", ("Azithra",)),
    Product("amoxicillin_clavulanate", ("amoxicillin", "clavulanate"), ((500, 125), (875, 125)), "mg", "tablet", ("Augmentra",)),
    Product("clopidogrel", ("clopidogrel",), ((75,),), "mg", "tablet", ("Clopidex",)),
    Product("aspirin", ("aspirin",), ((75,), (150,)), "mg", "tablet", ("Aspira",)),
)
BY_KEY = {p.key: p for p in PRODUCTS}
SINGLE = tuple(p for p in PRODUCTS if len(p.generics) == 1)
COMBOS = tuple(p for p in PRODUCTS if len(p.generics) > 1)
BRAND_TO_PRODUCT = {b: p for p in PRODUCTS for b in p.brands}

# look-alike / sound-alike brand pairs (specification 3.2 hard cases): pairs of invented brands
LOOKALIKE_BRANDS = {"Glimera": "Glumera", "Glumera": "Glimera", "Telmira": "Telmira-H", "Telmira-H": "Telmira",
                    "Glucora": "Glucora-G", "Glucora-G": "Glucora", "Amlovex": "Amlodin", "Amlodin": "Amlovex"}
# generic-name neighbours used by the phonetic-neighbour corruption
NEIGHBOUR_GENERIC = {"glimepiride": "glipizide", "glipizide": "glimepiride", "rabeprazole": "pantoprazole", "pantoprazole": "rabeprazole",
                     "atorvastatin": "rosuvastatin", "rosuvastatin": "atorvastatin", "telmisartan": "losartan", "losartan": "telmisartan"}
# designed switch partners for the stop-and-start scenario (specification 2 rule 5): generator metadata ONLY. Not a therapeutic-class claim; labels never read it,
# they use the explicit Event.substitution_of link written when the scenario is built
SUBSTITUTES = {"atorvastatin": "rosuvastatin", "pantoprazole": "rabeprazole", "telmisartan": "losartan", "glimepiride": "glipizide",
               "rosuvastatin": "atorvastatin", "rabeprazole": "pantoprazole", "losartan": "telmisartan", "glipizide": "glimepiride"}
HELD_OUT_BRANDS = frozenset({"Metforix", "Losartex", "Azithra"})  # about 15% of brands (specification 3.3)
UNMAPPED_NAMES = ("Zentora", "Vitrix", "Calmora")  # brand-like strings absent from the catalogue (specification 3.4)

# ------------------------------------------------------------------ frequency (specification 1.2)
FREQUENCIES = {
    "OD": Frequency("OD", times_per_day=1),
    "BD": Frequency("BD", times_per_day=2),
    "TDS": Frequency("TDS", times_per_day=3),
    "1-0-1": Frequency("1-0-1", slots=["morning", "night"], times_per_day=2),
    "1-1-1": Frequency("1-1-1", slots=["morning", "afternoon", "night"], times_per_day=3),
    "1-0-0": Frequency("1-0-0", slots=["morning"], times_per_day=1),
    "0-0-1": Frequency("0-0-1", slots=["night"], times_per_day=1),
    "HS": Frequency("HS", slots=["night"], times_per_day=1),
}
COARSER = {"1-0-1": "BD", "1-1-1": "TDS", "1-0-0": "OD", "0-0-1": "OD", "HS": "OD"}
FREQ_CHOICES = (("OD", 3), ("BD", 3), ("TDS", 1), ("1-0-1", 4), ("1-1-1", 1), ("1-0-0", 2), ("0-0-1", 2), ("HS", 1))

# spoken phrases per language, keyed by the notation the speaker's words correspond to
FREQ_PHRASES = {
    "en": {"OD": "once a day", "BD": "twice a day", "TDS": "three times a day", "1-0-1": "morning and night",
           "1-1-1": "morning afternoon and night", "1-0-0": "in the morning", "0-0-1": "at night", "HS": "at bedtime"},
    "hi-en": {"OD": "din mein ek baar", "BD": "din mein do baar", "TDS": "din mein teen baar", "1-0-1": "subah aur raat",
              "1-1-1": "subah dopahar aur raat", "1-0-0": "subah", "0-0-1": "raat ko", "HS": "sote waqt"},
    "te-en": {"OD": "roju okasari", "BD": "roju rendu sarlu", "TDS": "roju moodu sarlu", "1-0-1": "udayam mariyu raatri",
              "1-1-1": "udayam madhyahnam mariyu raatri", "1-0-0": "udayam", "0-0-1": "raatri", "HS": "padukune mundu"},
}
FOOD_PHRASES = {
    "en": {"after_food": "after food", "before_food": "before food", "with_food": "with food", "empty_stomach": "on an empty stomach"},
    "hi-en": {"after_food": "khane ke baad", "before_food": "khane se pehle", "with_food": "khane ke saath", "empty_stomach": "khali pet"},
    "te-en": {"after_food": "bhojanam tarvata", "before_food": "bhojanam mundu", "with_food": "bhojanam tho paatu", "empty_stomach": "khaali kadupu"},
}
FOOD_RX = {"after_food": ("after food", "A/F"), "before_food": ("before food", "B/F"), "with_food": ("with food", "W/F"),
           "empty_stomach": ("empty stomach", "E/S")}
DURATION_UNIT_WORDS = {"en": {"day": "days", "week": "weeks", "month": "months"}, "hi-en": {"day": "din", "week": "hafte", "month": "mahine"},
                       "te-en": {"day": "rojulu", "week": "vaaralu", "month": "nelalu"}}
CUE_WORDS = {  # dictation change / status cues (specification 6 rule 5); only status cues the pilot renders
    "en": {"started": "start", "active": "continue", "changed": "change to", "stopped": "stop", "held": "hold", "historical": "was taking"},
    "hi-en": {"started": "shuru karo", "active": "jaari rakho", "changed": "badal do", "stopped": "band karo", "held": "rok do", "historical": "pehle leta tha"},
    "te-en": {"started": "modalu pettandi", "active": "konasaginchandi", "changed": "maarchandi", "stopped": "aapandi", "held": "aagandi", "historical": "mundu theesukunnaru"},
}
CUE_RX = {"started": "Start", "active": "Cont.", "changed": "Change to", "stopped": "STOP", "held": "HOLD", "historical": "Past:"}
FORM_WORD_RX = {"tablet": "Tab", "capsule": "Cap"}
FORM_WORD_SPOKEN = {"tablet": "tablet", "capsule": "capsule"}
UNIT_SPOKEN = {"mg": "milligram", "mcg": "microgram"}
NUMBER_WORDS = {
    0.5: "point five", 1: "one", 2: "two", 2.5: "two point five", 3: "three", 4: "four", 5: "five", 7: "seven", 10: "ten", 12: "twelve",
    12.5: "twelve point five", 14: "fourteen", 20: "twenty", 25: "twenty five", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty",
    75: "seventy five", 80: "eighty", 90: "ninety", 100: "one hundred", 125: "one twenty five", 150: "one fifty", 250: "two fifty",
    500: "five hundred", 650: "six fifty", 850: "eight fifty", 875: "eight seventy five", 1000: "one thousand",
}
# every token that belongs to a Hindi or Telugu phrase above; used for the per-dictation code-switch ratio (specification 7.3)
_foreign = set()
for _lang in ("hi-en", "te-en"):
    for _table in (FREQ_PHRASES[_lang], FOOD_PHRASES[_lang], CUE_WORDS[_lang], DURATION_UNIT_WORDS[_lang]):
        for _phrase in _table.values():
            _foreign.update(_phrase.split())
FOREIGN_TOKENS = frozenset(_foreign - {"and", "to"})

DOSE_CHOICES = (((1, "tab"), 8), ((2, "tab"), 1))
FOOD_CHOICES = (("after_food", 5), ("before_food", 2), ("with_food", 1), ("empty_stomach", 1))
DURATION_CHOICES = (((5, "day"), 1), ((7, "day"), 2), ((14, "day"), 2), ((30, "day"), 4), ((60, "day"), 1), ((90, "day"), 2), ((2, "week"), 1),
                    ((4, "week"), 1), ((1, "month"), 1), ((3, "month"), 1))
