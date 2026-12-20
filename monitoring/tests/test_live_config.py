import json
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def load(relative_path):
    return yaml.safe_load((ROOT / relative_path).read_text(encoding="utf-8"))


class LiveConfigTests(unittest.TestCase):
    def test_live_dashboard_targets_the_provisioned_source_without_demo_metrics(self):
        dashboard = json.loads((ROOT / "grafana/live-dashboards/teras-c5-live.json").read_text())
        uid = load("grafana/provisioning/datasources/prometheus.yml")["datasources"][0]["uid"]
        self.assertEqual(dashboard["uid"], "teras-c5-live")
        self.assertEqual(len(dashboard["panels"]), 13)
        expressions = [target["expr"] for panel in dashboard["panels"] for target in panel["targets"]]
        self.assertTrue(any("teras_research_service_health" in expr for expr in expressions))
        self.assertTrue(any("teras_research_observation_age_seconds" in expr for expr in expressions))
        for panel in dashboard["panels"]:
            self.assertTrue(panel["description"])
            for target in panel["targets"]:
                self.assertEqual(target["datasource"]["uid"], uid)
                self.assertIn('job="teras-live"', target["expr"])
                self.assertNotIn("loss_ratio", target["expr"])
            if panel["type"] == "timeseries":
                self.assertIs(panel["fieldConfig"]["defaults"]["custom"]["spanNulls"], False)

    def test_six_alert_conditions_have_one_local_receiver_and_resolution(self):
        config = load("grafana/live-alerting/teras.yml")
        recording = {row["record"] for row in load("prometheus/live-rules.yml")["groups"][0]["rules"]}
        rules = config["groups"][0]["rules"]
        self.assertEqual(len(rules), 8)
        self.assertEqual({alert["data"][0]["model"]["expr"] for alert in rules}, recording)
        self.assertEqual({alert["labels"]["category"] for alert in rules}, {"infrastructure", "service", "policy"})
        self.assertTrue(all(alert["for"] == "30s" for alert in rules))
        receivers = config["contactPoints"][0]["receivers"]
        self.assertEqual(len(receivers), 1)
        self.assertEqual(receivers[0]["settings"]["url"], "http://127.0.0.1:9876/alerts")
        self.assertIs(receivers[0]["disableResolveMessage"], False)

    def test_live_compose_publishes_only_loopback_grafana_and_mounts_read_only_snapshot(self):
        compose = load("docker-compose.live.yml")
        services = compose["services"]
        self.assertIs(compose["networks"]["management"]["internal"], True)
        self.assertEqual(services["grafana"]["networks"], ["management", "dashboard"])
        self.assertEqual(services["prometheus"]["networks"], ["management"])
        self.assertEqual(services["exporter"]["networks"], ["management"])
        self.assertIs(compose["volumes"]["runtime"]["external"], True)
        self.assertEqual(services["exporter"]["volumes"], ["runtime:/monitor:ro"])
        self.assertEqual(services["notifications"]["network_mode"], "service:grafana")
        for name, service in services.items():
            self.assertFalse(service.get("privileged", False))
            self.assertEqual(service["cap_drop"], ["ALL"])
            self.assertNotIn("docker.sock", str(service))
            if name != "grafana":
                self.assertNotIn("ports", service)
        self.assertTrue(services["grafana"]["ports"][0].startswith("127.0.0.1:"))
        self.assertEqual(services["grafana"]["environment"]["GF_AUTH_ANONYMOUS_ENABLED"], "false")
