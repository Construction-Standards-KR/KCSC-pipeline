from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_fetch import candidates, parse_listing, pick_revision, select_current, write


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
