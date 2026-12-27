"""The default transcription backend shells out to the OperatorOS entry point.

A fake `_shared/scripts/transcribe.py` under a temp OPERATOROS_ROOT writes the
canonical JSON, so these tests never load an ASR model.
"""

import json
import os
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from src.utils import media_analysis as ma

FAKE_ENTRY_POINT = textwrap.dedent(
    '''
    import argparse, json, os, pathlib
    p = argparse.ArgumentParser()
    p.add_argument("media")
    p.add_argument("--output_dir", required=True)
    p.add_argument("--engine", default="cohere")
    p.add_argument("--no-fallback", action="store_true")
    a = p.parse_args()
    out = {
        "language": "en",
        "duration": 2.5,
        "segments": [
            {"id": 0, "start": 0.0, "end": 1.2, "text": "Hello there.",
             "words": [{"start": 0.0, "end": 0.5, "word": " Hello"},
                       {"start": 0.6, "end": 1.2, "word": " there."}]},
            {"id": 1, "start": 1.4, "end": 2.5, "text": "Second line.",
             "words": [{"start": 1.4, "end": 1.9, "word": " Second"},
                       {"start": 2.0, "end": 2.5, "word": " line."}]},
        ],
        "asr_provenance": {"engine": a.engine, "model": "fake-" + a.engine},
    }
    stem = pathlib.Path(a.media).stem
    pathlib.Path(a.output_dir, stem + ".json").write_text(json.dumps(out))
    '''
)


class OperatorOSTranscriptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "OperatorOS")
        script_dir = os.path.join(self.root, "_shared", "scripts")
        os.makedirs(script_dir)
        with open(os.path.join(script_dir, "transcribe.py"), "w") as handle:
            handle.write(FAKE_ENTRY_POINT)
        self.media = os.path.join(self.tmp.name, "clip one.wav")
        with open(self.media, "wb") as handle:
            handle.write(b"\0")
        clip_dir = os.path.join(self.tmp.name, "analysis", "clip")
        self.artifacts = {
            "analysis_json": os.path.join(clip_dir, "analysis.json"),
            "transcript_json": os.path.join(clip_dir, "transcript.json"),
            "transcript_srt": os.path.join(clip_dir, "transcript.srt"),
            "transcript_vtt": os.path.join(clip_dir, "transcript.vtt"),
        }
        self.env = mock.patch.dict(
            os.environ, {"OPERATOROS_ROOT": self.root, "OPERATOROS_PYTHON": sys.executable}
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_capabilities_report_operatoros_as_the_only_default_backend(self):
        caps = ma.detect_capabilities()
        self.assertTrue(caps["transcription"]["available"])
        self.assertEqual(caps["transcription"]["backends"], ["operatoros"])
        self.assertEqual(caps["transcription"]["default_backend"], "operatoros")
        self.assertTrue(caps["tools"]["operatoros"]["available"])

    def test_capabilities_unavailable_when_entry_point_missing(self):
        with mock.patch.dict(os.environ, {"OPERATOROS_ROOT": os.path.join(self.tmp.name, "nope")}):
            caps = ma.detect_capabilities()
        self.assertFalse(caps["transcription"]["available"])
        self.assertEqual(caps["transcription"]["backends"], [])
        self.assertIn("transcription", ma.install_guidance(caps)["missing"])

    def test_default_backend_reads_canonical_json(self):
        payload = ma._transcribe(self.media, self.artifacts, {"transcription": {}}, {})
        self.assertTrue(payload["success"], payload)
        self.assertEqual(payload["backend"], "operatoros")
        self.assertEqual(payload["language"], "en")
        self.assertEqual(payload["asr_provenance"], {"engine": "cohere", "model": "fake-cohere"})
        self.assertEqual(payload["text"], "Hello there. Second line.")
        self.assertEqual([w["word"] for w in payload["words"]], ["Hello", "there.", "Second", "line."])
        self.assertNotIn("probability", payload["words"][0])
        self.assertEqual(payload["segments"][1]["words"][0], {"word": "Second", "start": 1.4, "end": 1.9})
        with open(self.artifacts["transcript_json"]) as handle:
            self.assertEqual(json.load(handle)["backend"], "operatoros")
        self.assertTrue(os.path.isfile(self.artifacts["transcript_srt"]))

    def test_parakeet_runs_only_when_named(self):
        payload = ma._transcribe(
            self.media, self.artifacts, {"transcription": {"engine": "parakeet"}}, {}
        )
        self.assertEqual(payload["asr_provenance"]["engine"], "parakeet")

    def test_word_timestamps_false_drops_words(self):
        payload = ma._transcribe(
            self.media, self.artifacts, {"transcription": {"word_timestamps": False}}, {}
        )
        self.assertNotIn("words", payload)
        self.assertNotIn("words", payload["segments"][0])

    def test_missing_entry_point_is_a_clear_error_not_a_whisper_fallback(self):
        with mock.patch.dict(os.environ, {"OPERATOROS_ROOT": os.path.join(self.tmp.name, "nope")}):
            caps = {"transcription": {"available": True, "backends": ["whisper_cli"]}}
            payload = ma._transcribe(self.media, self.artifacts, {"transcription": {}}, caps)
        self.assertFalse(payload["success"])
        self.assertEqual(payload["backend"], "operatoros")
        self.assertIn("OPERATOROS_ROOT", payload["reason"])

    def test_whisper_backends_are_refused(self):
        for backend in ("whisper_cli", "mlx_whisper", "whisper_cpp"):
            payload = ma._transcribe(
                self.media, self.artifacts,
                {"transcription": {"backend": backend, "allow_model_download": True}}, {},
            )
            self.assertEqual((payload["success"], payload["status"]), (False, "refused"), backend)

    def test_unknown_engine_is_rejected(self):
        payload = ma._transcribe(
            self.media, self.artifacts, {"transcription": {"engine": "whisperx"}}, {}
        )
        self.assertFalse(payload["success"])
        self.assertIn("unknown OperatorOS engine", payload["error"])


if __name__ == "__main__":
    unittest.main()
