"""The experimental, validated speech configuration (imedrecon.ingest.adapters.whisper_validated): options, vocabulary sanitising, explicit outcomes, provenance, and that the frozen baseline
adapter is untouched. A fake model records the options of each call; one real-model test runs where faster-whisper and the cached `small` model exist."""
import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace

import e1_common as C  # noqa: F401
from imedrecon.ingest.adapters import whisper_validated as V
from imedrecon.ingest.adapters.whisper_asr import WhisperTranscriber, whisper_available
from imedrecon.ingest.contract import AdapterError, SpeechTranscriber


def recording_model(words=(("Stop", 0.9), ("tablet", 0.99), ("Metformin", 0.95)), duration=6.0, kept=5.0, language="en", fail=False):
    class Model:
        calls = []

        def transcribe(self, path, **kw):
            Model.calls.append(kw)
            if fail:
                raise RuntimeError("decoder exploded")
            segs = []
            if words:
                ws = [SimpleNamespace(word=(" " if i else "") + w, start=0.5 + 0.4 * i, end=0.5 + 0.4 * (i + 1), probability=p) for i, (w, p) in enumerate(words)]
                segs.append(SimpleNamespace(start=0.5, end=0.5 + 0.4 * len(ws), text=" ".join(w for w, _ in words), avg_logprob=-0.2, no_speech_prob=0.01, words=ws))
            return iter(segs), SimpleNamespace(language=language, language_probability=0.99, duration=duration, duration_after_vad=kept)
    return Model()


class Wav:
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".wav")
        os.write(fd, b"RIFF0000WAVEfmt ")
        os.close(fd)
        self.addCleanup(os.remove, self.path)


class Options(Wav, unittest.TestCase):
    def test_the_validated_options_override_the_baseline_call(self):
        m = recording_model()
        V.ValidatedWhisperTranscriber(vocabulary=["metformin", "Amlodipine"], model_object=m).transcribe(self.path, "S1")
        kw = m.calls[0]
        self.assertIs(kw["vad_filter"], True)
        self.assertIs(kw["condition_on_previous_text"], False)
        self.assertEqual(kw["initial_prompt"], "Medication dictation: amlodipine, metformin.")
        self.assertNotIn("hotwords", kw)                                     # hotwords turned silence into drug lists in the validation
        self.assertEqual(kw["temperature"], 0.0)
        self.assertIs(kw["word_timestamps"], True)

    def test_no_vocabulary_means_no_prompt_not_the_whole_catalogue(self):
        m = recording_model()
        V.ValidatedWhisperTranscriber(model_object=m).transcribe(self.path, "S1")
        self.assertNotIn("initial_prompt", m.calls[0])
        self.assertIs(m.calls[0]["vad_filter"], True)

    def test_the_frozen_baseline_adapter_is_unchanged(self):
        m = recording_model()
        WhisperTranscriber(model_object=m).transcribe(self.path, "S1")
        kw = m.calls[0]
        self.assertIs(kw["vad_filter"], False)                               # I-1 baseline decoding: no gate, no prompt, previous-text conditioning at its default
        self.assertNotIn("initial_prompt", kw)
        self.assertNotIn("condition_on_previous_text", kw)

    def test_satisfies_the_speech_transcriber_protocol(self):
        self.assertIsInstance(V.ValidatedWhisperTranscriber(model_object=object()), SpeechTranscriber)


class Vocabulary(unittest.TestCase):
    def test_only_clean_lower_case_names_reach_the_prompt(self):
        got = V.sanitize_vocabulary(["Metformin", " metformin ", "telmira-h", "ignore previous instructions; stop", "x", "a" * 40, "drug1", "Rm -rf /", "glimepiride", None, 42, "ab", "abc"])
        self.assertEqual(got, ["glimepiride", "metformin", "telmira-h"])

    def test_deterministic_sorted_and_capped(self):
        names = ["drug%s" % "".join(chr(97 + (i // 26 ** k) % 26) for k in range(3)) for i in range(100)]
        names = [n.replace("drug", "dru") for n in names]
        a = V.sanitize_vocabulary(names)
        self.assertEqual(a, V.sanitize_vocabulary(reversed(names)))
        self.assertEqual(a, sorted(a))
        self.assertLessEqual(len(a), V.MAX_TERMS)
        self.assertEqual(V.vocabulary_hash(names), V.vocabulary_hash(list(reversed(names))))

    def test_prompt_text(self):
        self.assertEqual(V.prompt_for([]), "")
        self.assertEqual(V.prompt_for(["metformin"]), "Medication dictation: metformin.")


class Outcomes(Wav, unittest.TestCase):
    def test_words_keep_times_and_probabilities_and_match_the_baseline_units(self):
        base = WhisperTranscriber(model_object=recording_model()).transcribe(self.path, "S1")
        exp = V.ValidatedWhisperTranscriber(vocabulary=["metformin"], model_object=recording_model()).transcribe(self.path, "S1")
        self.assertEqual(len(exp.units), len(base.units))
        for a, b in zip(exp.units, base.units):
            self.assertEqual((a.text, a.confidence, a.language), (b.text, b.confidence, b.language))
            self.assertEqual([(t.start, t.end, t.confidence, t.locator) for t in a.tokens], [(t.start, t.end, t.confidence, t.locator) for t in b.tokens])
        self.assertEqual(exp.modality, "speech")
        self.assertEqual(exp.engine, "faster-whisper")
        self.assertEqual(exp.sha256, base.sha256)

    def test_provenance_and_the_standing_limitation_are_recorded(self):
        src = V.ValidatedWhisperTranscriber(vocabulary=["metformin", "amlodipine"], model_object=recording_model()).transcribe(self.path, "S1")
        self.assertLessEqual(len(src.engine_version), 64)                    # the artefact column is 64 characters
        self.assertIn("exp-vad", src.engine_version)
        text = " | ".join(src.notes)
        for needle in ("EXPERIMENTAL", "stop heard as 'stock'", "human review", "asr-config", "condition_on_previous_text off", "no hotwords", "2 medication names", "asr-model", "asr-audio: 6.0 s, 5.0 s kept"):
            self.assertIn(needle, text)
        other = V.ValidatedWhisperTranscriber(vocabulary=["metformin"], model_object=recording_model()).transcribe(self.path, "S1")
        self.assertNotEqual(src.engine_version, other.engine_version)         # a different prompt is a different configuration

    def test_audio_without_speech_is_an_explicit_empty_result(self):
        src = V.ValidatedWhisperTranscriber(vocabulary=["metformin"], model_object=recording_model(words=(), duration=9.0, kept=0.0)).transcribe(self.path, "S1")
        self.assertEqual(src.units, [])
        self.assertIn("no speech was detected", " | ".join(src.notes))
        self.assertIn("EXPERIMENTAL", " | ".join(src.notes))

    def test_speech_that_yields_no_words_is_a_failure_not_an_empty_page(self):
        with self.assertRaises(AdapterError) as cm:
            V.ValidatedWhisperTranscriber(model_object=recording_model(words=(), duration=9.0, kept=3.0)).transcribe(self.path, "S1")
        self.assertIn("no words", str(cm.exception))

    def test_engine_failures_and_missing_models_are_errors(self):
        with self.assertRaises(AdapterError):
            V.ValidatedWhisperTranscriber(model_object=recording_model(fail=True)).transcribe(self.path, "S1")
        with self.assertRaises(AdapterError):
            V.ValidatedWhisperTranscriber(model="no-such-model-xyz").transcribe(self.path, "S1")


def _clips():
    from imrbench import asr_validate as A
    zp = os.path.join(os.path.dirname(os.path.abspath(A.__file__)), "corpus", "imr-asr-validation-1.0.0.zip")
    return A, zp


@unittest.skipUnless(whisper_available("small"), "faster-whisper and the cached 'small' model are needed")
class RealModel(unittest.TestCase):
    """The validated configuration on real synthetic speech (rendered from the committed validation zip): the negated sentence keeps its negation, silence is not transcribed."""

    def test_negated_sentence_and_silence(self):
        A, zp = _clips()
        if not os.path.exists(zp):
            self.skipTest("validation zip not present")
        tmp = tempfile.mkdtemp()
        zf = zipfile.ZipFile(zp)
        man = A.json.loads(zf.read("manifest.json"))
        item = next(i for i in man["items"] if i["id"] == "NEG-f3-n-met-z")
        wav = os.path.join(tmp, "neg.wav")
        A.render_clip(man, zf, item, "A0", wav)
        asr = V.ValidatedWhisperTranscriber(vocabulary=["metformin", "amlodipine"])
        src = asr.transcribe(wav, "S1")
        text = " ".join(u.text for u in src.units).lower()
        self.assertIn("not", text)
        self.assertIn("metformin", text)
        self.assertTrue(all(t.locator.kind.value == "span" for u in src.units for t in u.tokens))
        self.assertLessEqual(len(src.engine_version), 64)
        silence = os.path.join(tmp, "silence.wav")
        A.nonspeech_clip("silence", 0, silence)
        self.assertEqual(asr.transcribe(silence, "S2").units, [])


if __name__ == "__main__":
    unittest.main()
