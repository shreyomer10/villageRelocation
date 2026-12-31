"""Critical review boundaries, without a network or a database."""

from unittest import TestCase
from unittest.mock import patch

from utils import verificationPipeline as pipeline


@patch.object(pipeline, "nowIST", return_value="2026-10-20 12:00:00")
class EvidenceTests(TestCase):
    def test_capture_window(self, now):
        self.assertTrue(pipeline.validate_time("2026-10-19 12:00:01"))
        self.assertFalse(pipeline.validate_time("2026-10-19 12:00:00"))
        self.assertFalse(pipeline.validate_time("2026-10-20 12:00:01"))

    def test_missing_photo_needs_review_even_at_the_plot(self, now):
        evidence = dict(latitude=21, longitude=80, capturedAt=now(), currentStage="floor")
        result = pipeline.run_verification_pipeline(evidence, evidence, {})
        self.assertTrue(result["geoFlag"])
        self.assertTrue(result["timeFlag"])
        self.assertFalse(result["stageFlag"])
        self.assertTrue(result["flag"])
        self.assertEqual(result["fraudScore"], 1)
