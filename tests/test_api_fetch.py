from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_fetch import ApiBackpressure, candidates, get_json, parse_listing, pick_revision, select_current, write
from source_model import KEYWORD_EXTRACTOR


class ApiFetchTests(unittest.TestCase):
    def setUp(self):
        self.listing = parse_listing([
            {"codeType": "KDS", "code": "143110", "no": 11},
            {"codeType": "KCS", "code": "142001", "no": 12},
        ])

    def test_revisions_precede_uncollected_books(self):
        with TemporaryDirectory() as root:
            archive = Path(root)
            target = archive / "KDS" / "KDS143110" / "index.json"
            write(target, {"revisions": [{"source_id": 10}]})
            results = candidates(self.listing, archive, {}, set(), False)
            self.assertEqual([result["source_id"] for result in results], [11, 12])
            write(target, {"revisions": [{"source_id": 11}]})
            self.assertEqual(len(candidates(self.listing, archive, {}, set(), False)), 1)

    def test_rejects_a_body_from_the_wrong_edition(self):
        with self.assertRaisesRegex(ValueError, "different edition"):
            select_current([{"codeType": "KDS", "code": "143110", "no": 10, "list": [{}]}], self.listing["KDS143110"])

    def test_matches_historical_metadata_by_identity(self):
        rows = [
            {"kcsc_cd": "KDS 14 31 10", "doc_info_seq": 10, "rvsn_ymd": "2024-01-01"},
            {"kcsc_cd": "KDS 14 31 10", "doc_info_seq": 11, "rvsn_ymd": "2025-01-01"},
        ]
        revision, history = pick_revision({"result": {"docInfo": rows}}, self.listing["KDS143110"])
        self.assertEqual(revision.key, "2025-01-01-11")
        self.assertEqual([row["source_id"] for row in history], [11, 10])

    def test_full_run_excludes_only_the_editions_already_attempted(self):
        with TemporaryDirectory() as root:
            results = candidates(self.listing, Path(root), {}, set(), False, attempted={("KDS143110", 11)})
            self.assertEqual([entry["source_id"] for entry in results], [12])

    def test_rate_limit_is_a_stop_signal_without_a_request_url(self):
        session = Mock()
        session.get.return_value.status_code = 429
        with self.assertRaisesRegex(ApiBackpressure, "^API HTTP 429$"):
            get_json(session, "https://example.org", key="test")

    def test_refresh_selects_only_current_previously_archived_editions(self):
        with TemporaryDirectory() as root:
            archive = Path(root)
            old = archive / "KDS" / "KDS143110" / "index.json"
            current = archive / "KCS" / "KCS142001" / "index.json"
            write(old, {"revisions": [{"source_id": 10, "api_body_sha256": "old"}]})
            entry = {"source_id": 12, "api_body_sha256": "saved"}
            write(current, {"revisions": [entry]})
            ready = candidates(self.listing, archive, {}, set(), False, refresh_keywords=True)
            self.assertEqual([row["source_id"] for row in ready], [12])
            write(current, {"revisions": [entry | {"keywords_extractor": KEYWORD_EXTRACTOR}]})
            self.assertEqual(candidates(self.listing, archive, {}, set(), False, refresh_keywords=True), [])

    def test_review_only_skips_unavailable_and_superseded_editions(self):
        attempts = {
            "KDS143110": {"status": "compiler_review", "listing": self.listing["KDS143110"]},
            "KCS142001": {"status": "api_unavailable", "listing": self.listing["KCS142001"]},
        }
        with TemporaryDirectory() as root:
            picked = candidates(self.listing, Path(root), attempts, set(), False, review_only=True)
            self.assertEqual([entry["source_id"] for entry in picked], [11])
            attempts["KDS143110"]["listing"] = {"source_id": 10}
            self.assertEqual(candidates(self.listing, Path(root), attempts, set(), False, review_only=True), [])
