"""A recording with several audio stream claims: the same facts twice are one
reading, and claims that differ are named, never chosen between."""
from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import enrich
import propose


def record(number: int, shape: str, **payload: object) -> dict:
    return {"object_id": f"urn:uuid:00000000-0000-4000-8000-{number:012}", "revision_id": f"sha256:{number:064}",
            "shape": shape, "payload": payload}


FACTS = {"stream_index": 0, "sample_rate": 48000, "sample_count": 480000}


class Reader:
    def __init__(self, claims: dict[str, list[dict]], artifacts: list[dict]):
        self.root, self.records, self.claims = Path("/nowhere"), artifacts, claims
        self.heads = {a["object_id"]: a for a in artifacts}

    def head(self, object_id: str) -> dict:
        return self.heads[object_id]

    def citation(self, contract: object) -> None:
        pass

    def claims_about(self, artifact: dict, contract: object) -> list[dict]:
        return self.claims[artifact["object_id"]]


class SeveralStreams(unittest.TestCase):
    def setUp(self) -> None:
        self.twice, self.differs = record(1, "artifact"), record(2, "artifact")
        self.same = [record(11, "claim", **FACTS), record(12, "claim", **FACTS)]
        self.other = [record(21, "claim", **FACTS), record(22, "claim", **{**FACTS, "sample_count": 479999})]
        self.reader = Reader({self.twice["object_id"]: self.same, self.differs["object_id"]: self.other},
                             [self.twice, self.differs])

    def test_all_reads_the_first_of_two_that_agree_and_names_a_recording_whose_claims_differ(self) -> None:
        args = argparse.Namespace(all=True, artifact=None, stream=None, region=None, proposers="beats")
        used = []

        def one(reader: object, artifact: dict, stream: dict, *rest: object) -> dict:
            used.append((artifact["object_id"], stream["object_id"]))
            return {"artifact": propose.pin(artifact), "status": "committed"}

        with patch.object(propose, "propose_artifact", one), patch.object(propose, "bank_of"):
            code, answer = propose.run(args, {}, self.reader, None, enrich.stream_claims, enrich.choose_stream)
        self.assertEqual((code, answer["status"]), (0, "committed"))
        self.assertEqual(used, [(self.twice["object_id"], self.same[0]["object_id"])])
        self.assertEqual([a["status"] for a in answer["artifacts"]], ["committed", "nothing_proposed"])
        # The worker's journal keeps only the whole answer's detail, so the recording is named there.
        self.assertIn(self.differs["object_id"], answer["detail"])
        self.assertNotIn(self.twice["object_id"], answer["detail"])

    def test_one_recording_is_read_the_same_way(self) -> None:
        self.assertIs(enrich.choose_stream(self.reader, self.twice, None), self.same[0])
        self.assertIs(enrich.choose_stream(self.reader, self.twice, self.same[1]["object_id"]), self.same[1])
        with self.assertRaisesRegex(enrich.CommandError, "name one with --stream"):
            enrich.choose_stream(self.reader, self.differs, None)


if __name__ == "__main__":
    unittest.main()
