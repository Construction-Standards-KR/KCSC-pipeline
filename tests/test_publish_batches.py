import os
from subprocess import CalledProcessError, CompletedProcess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_fetch import BatchResult
from publish_batches import run, run_formula_ocr, run_formula_review


class PublishBatchesTests(unittest.TestCase):
    def test_full_run_checkpoints_without_exposing_the_api_key(self):
        def capture(*args, attempted, **kwargs):
            i = len(attempted)
            attempted.add(("KDS123456", i))
            return BatchResult(4 - i, 1)

        with TemporaryDirectory() as root, patch.dict(os.environ, {
            "KCSC_API_KEY": "test", "BAREUN_API_KEY": "test-bareun",
            "KCSC_GITHUB_APP_PRIVATE_KEY": "test-app", "GEMINI_API_KEY": "test-gemini"
        }), patch(
            "publish_batches.fetch", side_effect=capture
        ), patch("publish_batches.subprocess.run") as compiler, patch("publish_batches.publish") as publish:
            path = Path(root)
            run(path / "archive", path / "compiler.py", path / "work", 1, full_catalog=True)
            self.assertEqual(compiler.call_count, 4)
            self.assertEqual(publish.call_count, 4)
            self.assertNotIn("KCSC_API_KEY", compiler.call_args.kwargs["env"])
            self.assertNotIn("KCSC_API_KEY", publish.call_args.args[1])
            self.assertEqual(compiler.call_args.kwargs["env"]["BAREUN_API_KEY"], "test-bareun")
            self.assertNotIn("BAREUN_API_KEY", publish.call_args.args[1])
            self.assertNotIn("KCSC_GITHUB_APP_PRIVATE_KEY", compiler.call_args.kwargs["env"])
            self.assertNotIn("KCSC_GITHUB_APP_PRIVATE_KEY", publish.call_args.args[1])
            self.assertFalse(list((path / "work").iterdir()))
            self.assertNotIn("GEMINI_API_KEY", compiler.call_args.kwargs["env"])
            self.assertNotIn("GEMINI_API_KEY", publish.call_args.args[1])

    def test_ocr_failure_still_publishes_completed_results_and_isolates_keys(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "gemini", "KCSC_API_KEY": "kcsc", "BAREUN_API_KEY": "bareun"}), \
                patch("publish_batches.subprocess.run", return_value=CompletedProcess(["ocr"], 1, stdout='{"submitted": 12, "error": "OCR failed"}')) as ocr, \
                patch("publish_batches.publish") as publish:
            with self.assertRaises(CalledProcessError):
                run_formula_ocr(Path("archive"), Path("compiler") / "compile_api.py", 12)
            self.assertEqual(ocr.call_args.kwargs["env"]["GEMINI_API_KEY"], "gemini")
            self.assertNotIn("KCSC_API_KEY", ocr.call_args.kwargs["env"])
            self.assertNotIn("BAREUN_API_KEY", ocr.call_args.kwargs["env"])
            self.assertNotIn("GEMINI_API_KEY", publish.call_args.args[1])
            publish.assert_called_once()

    def test_ocr_does_not_publish_when_markdown_rendering_fails(self):
        failure = CompletedProcess(["ocr"], 1, stdout="")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "gemini"}), \
                patch("publish_batches.subprocess.run", return_value=failure), \
                patch("publish_batches.publish") as publish:
            with self.assertRaises(CalledProcessError):
                run_formula_ocr(Path("archive"), Path("compiler") / "compile_api.py", 12)
            publish.assert_not_called()

    def test_ocr_checkpoints_and_stops_when_the_archive_is_exhausted(self):
        first = CompletedProcess(["ocr"], 0, stdout='{"submitted": 36}')
        second = CompletedProcess(["ocr"], 0, stdout='{"submitted": 1}')
        with patch.dict(os.environ, {"GEMINI_API_KEY": "gemini"}), \
                patch("publish_batches.subprocess.run", side_effect=[first, second]) as ocr, \
                patch("publish_batches.publish") as publish:
            run_formula_ocr(Path("archive"), Path("compiler") / "compile_api.py", 100)
            self.assertEqual([call.args[0][-2:] for call in ocr.call_args_list],
                             [["--limit", "36"], ["--limit", "36"]])
            self.assertEqual(publish.call_count, 2)

    def test_cached_latex_renders_without_a_gemini_key(self):
        with patch.dict(os.environ, {}, clear=True), patch("publish_batches.subprocess.run") as render, \
                patch("publish_batches.publish") as publish:
            run_formula_ocr(Path("archive"), Path("compiler") / "compile_api.py", 0)
            self.assertEqual(render.call_args.args[0][-1], "--render-only")
            self.assertNotIn("GEMINI_API_KEY", render.call_args.kwargs["env"])
            publish.assert_called_once()

    def test_formula_review_publishes_a_report_without_api_keys(self):
        with patch.dict(os.environ, {"KCSC_API_KEY": "test", "GEMINI_API_KEY": "test"}), \
                patch("publish_batches.subprocess.run") as audit, patch("publish_batches.publish") as publish:
            run_formula_review(Path("archive"), Path("compiler") / "compile_api.py")
            self.assertEqual(audit.call_args.args[0][-4:], [
                "--archive", "archive/data", "--output", "archive/data/_inventory/formula_review.json",
            ])
            self.assertNotIn("KCSC_API_KEY", audit.call_args.kwargs["env"])
            self.assertNotIn("GEMINI_API_KEY", audit.call_args.kwargs["env"])
            self.assertTrue(audit.call_args.kwargs["check"])
            publish.assert_called_once()

    def test_backpressure_keeps_the_checkpoint_and_stops(self):
        with TemporaryDirectory() as root, patch(
            "publish_batches.fetch", return_value=BatchResult(5, 2, True)
        ) as fetch, patch("publish_batches.subprocess.run"), patch("publish_batches.publish") as publish:
            path = Path(root)
            with self.assertRaisesRegex(SystemExit, "API refused"):
                run(path / "archive", path / "compiler.py", path / "work", 3, full_catalog=True)
            fetch.assert_called_once()
            publish.assert_called_once()
