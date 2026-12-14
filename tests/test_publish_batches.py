import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_fetch import BatchResult
from publish_batches import run


class PublishBatchesTests(unittest.TestCase):
    def test_full_run_checkpoints_without_exposing_the_api_key(self):
        def capture(*args, attempted, **kwargs):
            i = len(attempted)
            attempted.add(("KDS123456", i))
            return BatchResult(4 - i, 1)

        with TemporaryDirectory() as root, patch.dict(os.environ, {
            "KCSC_API_KEY": "test", "BAREUN_API_KEY": "test-bareun", "KCSC_GITHUB_APP_PRIVATE_KEY": "test-app"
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

    def test_backpressure_keeps_the_checkpoint_and_stops(self):
        with TemporaryDirectory() as root, patch(
            "publish_batches.fetch", return_value=BatchResult(5, 2, True)
        ) as fetch, patch("publish_batches.subprocess.run"), patch("publish_batches.publish") as publish:
            path = Path(root)
            with self.assertRaisesRegex(SystemExit, "API refused"):
                run(path / "archive", path / "compiler.py", path / "work", 3, full_catalog=True)
            fetch.assert_called_once()
            publish.assert_called_once()
