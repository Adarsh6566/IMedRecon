import os
import subprocess
import sys
import unittest

import e1_common as C
from imedrecon import schema as S
from imedrecon.pilot.generate import dataset_hash, generate_pilot
from imedrecon.rng import DetRng

GOLDEN = os.path.join(C.ROOT, "tests", "golden", "pilot_seed0_n20.sha256")


class RngTests(unittest.TestCase):
    def test_same_key_same_stream(self):
        a, b = DetRng(1, "x", 2), DetRng(1, "x", 2)
        self.assertEqual([a.random() for _ in range(20)], [b.random() for _ in range(20)])

    def test_different_streams_differ(self):
        self.assertNotEqual([DetRng(1, "x").random() for _ in range(3)], [DetRng(1, "y").random() for _ in range(3)])
        self.assertNotEqual(DetRng(1, "x").random(), DetRng(2, "x").random())

    def test_child_does_not_depend_on_call_order(self):
        r1, r2 = DetRng(5, "p"), DetRng(5, "p")
        r1.random()
        r1.random()
        self.assertEqual(r1.child("a").random(), r2.child("a").random())

    def test_randint_is_inclusive_and_uniform_enough(self):
        r = DetRng(3, "u")
        draws = [r.randint(2, 5) for _ in range(4000)]
        self.assertEqual(set(draws), {2, 3, 4, 5})
        for v in (2, 3, 4, 5):
            self.assertTrue(800 < draws.count(v) < 1200)

    def test_random_in_unit_interval_and_chance_edges(self):
        r = DetRng(3, "c")
        self.assertTrue(all(0.0 <= r.random() < 1.0 for _ in range(500)))
        self.assertFalse(any(r.chance(0.0) for _ in range(200)))
        self.assertTrue(all(r.chance(1.0) for _ in range(200)))

    def test_weighted_and_shuffled(self):
        r = DetRng(9, "w")
        self.assertEqual({r.weighted([("a", 1), ("b", 0)]) for _ in range(50)}, {"a"})
        s = r.shuffled(list(range(30)))
        self.assertEqual(sorted(s), list(range(30)))
        self.assertNotEqual(s, list(range(30)))


class GeneratorDeterminism(unittest.TestCase):
    def test_two_runs_are_byte_identical(self):
        self.assertEqual(S.dataset_to_json(generate_pilot(0, 20)), S.dataset_to_json(generate_pilot(0, 20)))

    def test_seed_changes_the_data(self):
        self.assertNotEqual(dataset_hash(generate_pilot(0, 6)), dataset_hash(generate_pilot(1, 6)))

    def test_patient_content_does_not_depend_on_the_number_of_patients(self):
        small, big = generate_pilot(0, 5), C.dataset()
        for a, b in zip(small.patients, big.patients):
            ja, jb = S.to_jsonable(a), S.to_jsonable(b)
            ja.pop("split")
            jb.pop("split")
            self.assertEqual(ja, jb)

    def test_hash_matches_the_golden_file(self):
        with open(GOLDEN, encoding="utf-8") as fh:
            expected = fh.read().strip()
        self.assertEqual(dataset_hash(C.dataset()), expected,
                         "generator output changed; if the change is intended, regenerate with: python -m imedrecon.pilot and update tests/golden/")

    def test_independent_of_pythonhashseed(self):
        env_base = dict(os.environ, PYTHONPATH=C.SRC)
        out = []
        for seed in ("1", "2"):
            env = dict(env_base, PYTHONHASHSEED=seed)
            r = subprocess.run([sys.executable, "-m", "imedrecon.pilot", "--patients", "20"], capture_output=True, text=True, env=env, cwd=C.ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            out.append(r.stdout)
        self.assertEqual(out[0], out[1])
        self.assertIn(dataset_hash(C.dataset()), out[0])

    def test_no_use_of_python_random_or_time(self):
        root = os.path.join(C.SRC, "imedrecon")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        text = fh.read()
                    for banned in ("import random", "from random", "import time", "datetime.now", "datetime.today", "uuid"):
                        self.assertNotIn(banned, text, f + " uses " + banned)

    def test_only_standard_library_imports(self):
        import ast
        root = os.path.join(C.SRC, "imedrecon")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if not f.endswith(".py"):
                    continue
                with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                    tree = ast.parse(fh.read())
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        mods = [a.name.split(".")[0] for a in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.level == 0:
                        mods = [node.module.split(".")[0]]
                    else:
                        continue
                    for m in mods:
                        self.assertTrue(m in sys.stdlib_module_names or m == "imedrecon", "%s imports %s" % (f, m))


if __name__ == "__main__":
    unittest.main()
