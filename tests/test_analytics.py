"""The assistant must return usable dashboard data and respect its query budget."""

import json
from unittest import TestCase
from unittest.mock import Mock

from routes.ai_agent.executor import run_conversation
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

    def test_final_turn_observes_the_fourth_read(self):
        query = dict(intent="Count plots", collection="plots", op="aggregate",
                     pipeline=[{"$count": "count"}])
        final = dict(type="text", title="Plots", summary="Two plots")
        client, plots = Mock(), Mock()
        plots.aggregate.return_value = [{"count": 2}]
        client.models.generate_content.side_effect = [
            *[Mock(text=json.dumps({"queries": [query]})) for _ in range(4)],
            Mock(text=json.dumps({"final": final})),
        ]
        answer, trace = run_conversation(client, "offline", [], "Count plots", {"plots": plots})
        self.assertEqual(answer, final)
        self.assertEqual(plots.aggregate.call_count, 4)
        observation = client.models.generate_content.call_args.kwargs["contents"][-1]
        self.assertIn('"count": 2', observation.parts[0].text)
        self.assertNotIn("data", trace[-1]["outcome"])
