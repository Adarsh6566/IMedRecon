"""Limits and provenance of the experimental speech adapter that the deployment relies on: a recording over the duration limit is refused BEFORE the model is touched, a recording whose
length cannot be determined is refused (the limit cannot be applied), and the digest of the weights that were loaded is recorded."""
import io
import os
import tempfile
import unittest
import wave

import e1_common as C  # noqa: F401
from imedrecon.ingest.adapters import whisper_validated as V
from imedrecon.ingest.contract import AdapterError

from test_whisper_validated import recording_model


def wav_file(seconds, rate=8000):
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(2 * rate * seconds))
    return path


class DurationLimit(unittest.TestCase):
    def test_a_wav_header_gives_the_length_without_decoding(self):
        p = wav_file(7)
        self.addCleanup(os.remove, p)
        self.assertAlmostEqual(V.audio_seconds(p), 7.0, places=3)

    def test_a_longer_recording_is_refused_before_the_model_is_used(self):
        p = wav_file(61)
        self.addCleanup(os.remove, p)
        m = recording_model()
        with self.assertRaises(V.AudioTooLong) as cm:
            V.ValidatedWhisperTranscriber(model_object=m, max_audio_seconds=60).transcribe(p, "S1")
        self.assertEqual(cm.exception.code, "audio_too_long")
        self.assertIsInstance(cm.exception, AdapterError)                      # callers that only know AdapterError still see an explicit failure
        self.assertEqual(m.calls, [])                                          # the model was never asked: the limit is decided first

    def test_a_recording_at_the_limit_is_read(self):
        p = wav_file(60)
        self.addCleanup(os.remove, p)
        src = V.ValidatedWhisperTranscriber(model_object=recording_model(), max_audio_seconds=60).transcribe(p, "S1")
        self.assertTrue(src.units)

    def test_without_a_limit_nothing_is_probed(self):
        p = wav_file(61)
        self.addCleanup(os.remove, p)
        self.assertTrue(V.ValidatedWhisperTranscriber(model_object=recording_model()).transcribe(p, "S1").units)

    def test_a_recording_whose_length_cannot_be_determined_is_refused_not_waved_through(self):
        fd, p = tempfile.mkstemp(suffix=".wav")
        os.write(fd, b"RIFF\x00\x00\x00\x00WAVE" + os.urandom(500))
        os.close(fd)
        self.addCleanup(os.remove, p)
        self.assertIsNone(V.audio_seconds(p))
        m = recording_model()
        with self.assertRaises(AdapterError) as cm:
            V.ValidatedWhisperTranscriber(model_object=m, max_audio_seconds=60).transcribe(p, "S1")
        self.assertIn("could not be determined", str(cm.exception))
        self.assertEqual(m.calls, [])


class WeightsDigest(unittest.TestCase):
    def test_the_digest_of_the_loaded_weights_is_recorded_when_asked(self):
        p = wav_file(3)
        self.addCleanup(os.remove, p)
        from unittest import mock
        with mock.patch.object(V, "model_digest", return_value="ab" * 32):
            with_digest = V.ValidatedWhisperTranscriber(model_object=recording_model(), digest_model=True).transcribe(p, "S1")
            without = V.ValidatedWhisperTranscriber(model_object=recording_model()).transcribe(p, "S1")
        self.assertIn("model.bin sha256 " + "ab" * 32, " | ".join(with_digest.notes))
        self.assertNotIn("model.bin sha256", " | ".join(without.notes))
        self.assertLessEqual(len(with_digest.engine_version), 64)

    def test_the_digest_is_unknown_not_invented_when_there_is_no_such_model(self):
        self.assertEqual(V.model_digest("no-such-model-xyz"), "unknown")


if __name__ == "__main__":
    unittest.main()
