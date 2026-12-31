"""The assistant must return usable dashboard data and respect its query budget."""

import json
from unittest import TestCase

from routes.ai_agent.protocol import EnvelopeError, parse_agent_envelope


class AnalyticsTests(TestCase):
    def test_chart_requires_a_numeric_value_for_each_bar(self):
        chart = dict(type="bar_chart", title="Plots", summary="One village", xKey="village",
                     bars=[dict(key="count", label="Plots")], data=[dict(village="A", count=2)])
        self.assertEqual(parse_agent_envelope(json.dumps({"final": chart}))["final"], chart)
        chart["data"][0]["count"] = "unknown"
        with self.assertRaises(EnvelopeError):
            parse_agent_envelope(json.dumps({"final": chart}))
