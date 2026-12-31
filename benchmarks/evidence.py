"""Check the review decision matrix, holding the clock and image predictions fixed."""

from itertools import product
from unittest.mock import patch

from utils import verificationPipeline as pipeline

DISTANCES = [(0, True), (49, True), (51, False), (125, False)]
CAPTURES = [
    ("2026-10-20 12:00:00", True),
    ("2026-10-19 12:00:01", True),
    ("2026-10-19 12:00:00", False),
    ("2026-10-20 12:00:01", False),
    ("invalid", False),
]
PREDICTIONS = [("floor", True), ("roof", False), (None, False)]


def evaluate():
    plot = dict(latitude=21, longitude=80)
    stages = {"floor": {}, "roof": {}}
    cases = 0
    with patch.object(pipeline, "nowIST", return_value="2026-10-20 12:00:00"):
        for location, capture, photo in product(DISTANCES, CAPTURES, PREDICTIONS):
            metres, near = location
            timestamp, recent = capture
            prediction, matched = photo
            evidence = dict(latitude=21 + metres / 111195, longitude=80, capturedAt=timestamp,
                            currentStage="floor", docs=["s3://fixture/uploads/photo.jpg"])
            with patch.object(pipeline, "classify_stage", return_value=prediction):
                result = pipeline.run_verification_pipeline(evidence, plot, stages)
            expected = (near, recent, matched)
            flags = (result["geoFlag"], result["timeFlag"], result["stageFlag"])
            if (flags != expected or result["flag"] != (not all(expected))
                    or result["fraudScore"] != expected.count(False)):
                raise AssertionError((location, capture, photo, result))
            cases += 1
    print(f"{cases} review decisions passed")


if __name__ == "__main__":
    evaluate()
