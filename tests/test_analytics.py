"""The assistant must return usable dashboard data and respect its query budget."""

import json
from unittest import TestCase
from unittest.mock import Mock

from routes.ai_agent.query import execute_query
from routes.ai_agent.protocol import EnvelopeError, parse_agent_envelope


class AnalyticsTests(TestCase):
    def test_chart_requires_a_numeric_value_for_each_bar(self):
        chart = dict(type="bar_chart", title="Plots", summary="One village", xKey="village",
                     bars=[dict(key="count", label="Plots")], data=[dict(village="A", count=2)])
        self.assertEqual(parse_agent_envelope(json.dumps({"final": chart}))["final"], chart)
        chart["data"][0]["count"] = "unknown"
        with self.assertRaises(EnvelopeError):
            parse_agent_envelope(json.dumps({"final": chart}))

    def test_family_reporting_uses_dashboard_source_and_a_bounded_projection(self):
        families = Mock()
        families.aggregate.return_value = [{"familyId": "A"}]
        query = dict(op="find", collection="families", filter={})
        result = execute_query({"testing": families}, query)
        self.assertEqual(result["data"], [{"familyId": "A"}])
        stages = families.aggregate.call_args.args[0]
        self.assertNotIn("mukhiyaName", stages[0]["$project"])
        self.assertEqual(stages[-1], {"$limit": 501})
