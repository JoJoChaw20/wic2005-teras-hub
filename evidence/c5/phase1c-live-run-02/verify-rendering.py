"""Collect real browser evidence against a synthetic-only Grafana project."""
import base64
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from websockets.sync.client import connect

OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT.parent / "phase1c-live-run-01"))
import acceptance as a

a.OUT = OUT
a.PROJECT = "teras-phase1c-grafana02-7a9b13"
a.COMPOSE[2] = a.PROJECT
a.URL = "http://127.0.0.1:33309"
a.PASSWORD = Path(os.environ["C5_GRAFANA_PASSWORD_FILE"])
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
FIXTURE = a.PROJECT + "-fixture"
DASHBOARD_API = "/api/dashboards/uid/teras-c5-live"


class Browser:
    def __init__(self, ws):
        self.ws = ws
        self.sequence = 0

    def command(self, method, **params):
        self.sequence += 1
        self.ws.send(json.dumps({"id": self.sequence, "method": method, "params": params}))
        while True:
            reply = json.loads(self.ws.recv(timeout=15))
            if reply.get("id") == self.sequence:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply.get("result", {})

    def js(self, expression):
        response = self.command("Runtime.evaluate", expression=expression,
                                awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in response, "Browser expression failed"
        return response["result"].get("value")

    def screenshot(self, scenario):
        image = self.command("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        (OUT / f"grafana-{scenario}.png").write_bytes(base64.b64decode(image["data"]))

    def panel(self):
        return self.js("""(() => {
            const p = document.querySelector('[data-testid="stat-panel-3"]');
            if (!p || !p.innerText.includes('History validation and utilization')) return null;
            return {text: p.innerText, entries: Array.from(p.querySelectorAll('*'))
              .filter(e => !e.children.length && e.textContent.trim())
              .map(e => ({text: e.textContent.trim(), color: getComputedStyle(e).color}))};
        })()""")


def rounded_gray(color):
    channels = [int(c) for c in re.findall(r"\d+", color)[:3]]
    return len(channels) == 3 and max(channels) - min(channels) <= 9


def render(browser, scenario, value, validity):
    browser.command("Page.navigate", url=a.URL + "/d/teras-c5-live?from=now-5m&to=now")
    def ready():
        result = browser.panel()
        return result if result and value in result["text"] else None
    try:
        result = a.wait(ready, 20)
    except AssertionError:
        a.write(f"grafana-{scenario}-diagnostic", {"panel": browser.panel()})
        browser.screenshot(scenario + "-diagnostic")
        raise
    dom = browser.js("""({text: document.body.innerText,
        headers: Array.from(document.querySelectorAll('[data-testid*="Panel header"]'), e => e.innerText)})""")
    a.write(f"grafana-{scenario}-rendered", {"panel": result, "dashboard": dom})
    browser.screenshot(scenario)
    assert len(dom["headers"]) == 10, dom["headers"]
    if validity is not None:
        assert validity in result["text"]
    candidates = [entry["color"] for entry in result["entries"]
                  if entry["text"] == value or entry["text"] == value.rstrip("%")]
    assert candidates and any(rounded_gray(color) for color in candidates), result
    if validity in ("Valid", "Invalid"):
        indicator = next(entry for entry in result["entries"] if entry["text"] == validity)
        assert not rounded_gray(indicator["color"]), indicator
    if value != "Unavailable":
        expected = ("Healthy", "ipv4", "ipv6", "Expected denial", "Verified A2", "Fresh", "ICMP RTT", "Observation age")
        assert all(label.casefold() in dom["text"].casefold() for label in expected)
    else:
        assert not re.search(r"\d+\s*%", result["text"])


def set_mode(mode):
    a.body("exec", FIXTURE, "sh", "-c",
           'printf "%s" "$1" > /tmp/scenario-next && mv /tmp/scenario-next /tmp/scenario',
           "fixture", mode)


def exercise(browser):
    provisioned = a.wait(lambda: a.api(DASHBOARD_API), 90)
    repo = json.loads(Path("monitoring/grafana/live-dashboards/teras-c5-live.json").read_text(encoding="utf-8-sig"))
    panel = next(panel for panel in provisioned["dashboard"]["panels"] if panel["id"] == 3)
    expected_panel = next(panel for panel in repo["panels"] if panel["id"] == 3)
    assert panel["targets"] == expected_panel["targets"]
    assert panel["fieldConfig"] == expected_panel["fieldConfig"]
    earlier = json.loads((OUT.parent / "phase1c-live-run-01/grafana-alert-definitions.json").read_text())
    current = a.api("/api/v1/provisioning/alert-rules")
    fields = ("uid", "title", "condition", "data", "for", "noDataState", "execErrState", "labels", "annotations")
    def definitions(rules):
        return {rule["uid"]: {field: rule.get(field) for field in fields} for rule in rules}
    assert len(current) == 6 and definitions(earlier) == definitions(current)
    a.write("provisioned-dashboard", provisioned["dashboard"])
    a.write("unchanged-alert-definitions", definitions(current))
    browser.command("Page.enable")
    browser.command("Emulation.setDeviceMetricsOverride", width=1600, height=1140, deviceScaleFactor=1, mobile=False)
    browser.command("Page.navigate", url=a.URL + "/login")
    a.wait(lambda: browser.js("location.pathname === '/login' && document.readyState === 'complete'"), 25)
    login = json.dumps({"user": "teras-admin", "password": a.PASSWORD.read_text()})
    assert browser.js("fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:"
                      + json.dumps(login) + "}).then(r=>r.ok)")
    scenarios = (
        ("partial", 48, 0, 1, "50%", "Valid"),
        ("full", 96, 0, 1, "100%", "Valid"),
        ("evicted", 96, 6, 1, "100%", "Valid"),
        ("unavailable", None, None, -1, "Unavailable", "Unavailable"),
        ("invalid", None, None, 0, "Unavailable", "Invalid"),
        ("missing-series", None, None, None, "Unavailable", None),
        ("restored", 24, 0, 1, "25%", "Valid"),
    )
    valid_expr, utilization = [target["expr"] for target in panel["targets"]]
    for name, count, evicted, validity, value, state in scenarios:
        if name == "missing-series":
            a.body(*a.COMPOSE, "stop", "exporter")
        else:
            set_mode(name)
            if name == "restored":
                a.body(*a.COMPOSE, "start", "exporter")

        def ready_metrics():
            query = {key: a.q(expr) for key, expr in {
                "validity": valid_expr, "utilization": utilization, "size": "teras_live_history_size",
                "evicted": "teras_live_history_evicted", "signals": '{__name__=~"teras:live_.*"}',
                "up": 'up{job="teras-live"}',
            }.items()}
            def number(key):
                rows = query[key]
                return float(rows[0]["value"][1]) if len(rows) == 1 else math.nan

            signals = {row["metric"]["__name__"].removeprefix("teras:live_"): float(row["value"][1])
                       for row in query["signals"]}
            active = {"exporter_unavailable"} if validity is None else (
                {"collector_unavailable", "history_invalid"} if validity == 0 else (
                {"collector_unavailable"} if validity == -1 else set()))
            if len(signals) != 6 or {name for name, value in signals.items() if value == 1} != active:
                return None
            if validity is None:
                if query["validity"] or query["size"] or number("up") != 0:
                    return None
            elif number("validity") != validity or number("up") != 1:
                return None
            if count is None:
                if len(query["utilization"]) != 1 or not math.isnan(number("utilization")):
                    return None
            elif (number("size"), number("evicted"), number("utilization")) != (count, evicted, count / 96 * 100):
                return None
            return query

        readings = a.wait(ready_metrics, 45)
        a.write(f"prometheus-{name}", readings)
        render(browser, name, value, state)
        print("PASS", name, value, state, flush=True)

    checks = {}
    for pane in provisioned["dashboard"]["panels"]:
        checks[pane["title"]] = {target["refId"]: a.q(target["expr"]) for target in pane["targets"]}
        assert all(values for values in checks[pane["title"]].values()), pane["title"]
    a.write("all-dashboard-queries-restored", checks)
    metrics = {
        'up{job="teras-live"}': [1],
        "teras_live_collector_up": [1],
        "teras_live_worker_up": [1],
        "teras_live_listeners_up": [1],
        "teras_probe_link_up": [1, 1],
        "teras_probe_rtt_milliseconds": [1.25, 1.25],
        "teras_live_service_up": [1, 1],
        "teras_live_policy_denial": [1, 1],
        'teras_live_endpoint_identity{port="8080"}': [1, 1],
        "teras_probe_result_stale": [0] * 6,
    }
    for expr, values in metrics.items():
        assert sorted(float(row["value"][1]) for row in a.q(expr)) == sorted(values), expr
    ages = a.q("teras_live_observation_age_seconds")
    assert len(ages) == 6 and all(0 < float(row["value"][1]) < 20 for row in ages)
    print("PASS all ten panels, dashboard query values and six unchanged Grafana rules", flush=True)


with tempfile.TemporaryDirectory(prefix="teras-grafana-run02-", ignore_cleanup_errors=True) as profile:
    edge = subprocess.Popen([EDGE, "--headless=new", "--disable-background-networking", "--disable-component-update",
                             "--no-first-run", "--no-default-browser-check", "--no-proxy-server",
                             "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                             f"--user-data-dir={profile}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        port_file = Path(profile, "DevToolsActivePort")
        a.wait(port_file.exists, 15)
        port = port_file.read_text().splitlines()[0]
        with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
            page = next(tab for tab in json.load(response) if tab["type"] == "page")
        with connect(page["webSocketDebuggerUrl"], open_timeout=8, max_size=20 * 1024 * 1024) as ws:
            exercise(Browser(ws))
    finally:
        edge.terminate()
        edge.wait(timeout=15)
