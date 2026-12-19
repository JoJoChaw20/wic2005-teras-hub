"""Render the native provisioned dashboard in authenticated Chromium and capture evidence."""
import base64
import json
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

DEMO = sys.argv[1] == "demo"
a.OUT = OUT
a.PROJECT = "teras-phase1c-demo-4c8f12" if DEMO else "teras-phase1c-polish-90d2e1"
a.COMPOSE[2] = a.PROJECT
a.URL = "http://127.0.0.1:3300" if DEMO else "http://127.0.0.1:33309"
a.PASSWORD = Path(".cache", a.PROJECT, "grafana-password")
DASH = "/api/dashboards/uid/teras-c5-live"
TITLE = "Teras Hub | Network Operations"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

PANEL_INSPECTION = """(() => {
    const headers = Array.from(document.querySelectorAll('[data-testid*="Panel header"]'));
    const panels = headers.map(h => {
        const panel = h.closest('[data-gridid]') || h.closest('[data-panelid]') || h.closest('.react-grid-item');
        if (!panel) return {title:h.innerText};
        const box=panel.getBoundingClientRect();
        const tables=Array.from(panel.querySelectorAll('[role="table"], table'), t=>t.innerText);
        return {title:h.innerText, text:panel.innerText, tables, top:box.top, bottom:box.bottom};
    });
    return {text:document.body.innerText, height:window.innerHeight, width:window.innerWidth, panels};
})()"""


class Browser:
    def __init__(self, ws):
        self.ws = ws
        self.sequence = 0

    def call(self, method, **params):
        self.sequence += 1
        self.ws.send(json.dumps({"id": self.sequence, "method": method, "params": params}))
        while True:
            response = json.loads(self.ws.recv(timeout=20))
            if response.get("id") == self.sequence:
                assert "error" not in response, response.get("error")
                return response.get("result", {})

    def js(self, expression):
        r = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in r, "Browser evaluation failed"
        return r["result"].get("value")

    def login(self):
        self.call("Page.enable")
        self.call("Page.navigate", url=a.URL + "/login")
        a.wait(lambda: self.js("location.pathname === '/login' && document.readyState === 'complete'"), 30)
        login = json.dumps({"user": "teras-admin", "password": a.PASSWORD.read_text()})
        assert self.js("fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:"
                       + json.dumps(login) + "}).then(r=>r.ok)")

    def render(self, case, width, height, expected):
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
        self.call("Page.navigate", url=a.URL + "/d/teras-c5-live?from=now-15m&to=now&kiosk")
        filename = f"{case}-{width}x{height}"

        def visible():
            dom = self.js(PANEL_INSPECTION)
            if len(dom["panels"]) >= 9 and all(word in dom["text"] for word in expected):
                return dom
            return None

        try:
            result = a.wait(visible, 30)
        except AssertionError:
            self.screenshot(filename)
            a.write(filename, self.js(PANEL_INSPECTION))
            raise
        time.sleep(0.6)
        self.screenshot(filename)
        a.write(filename, result)
        assert (result["width"], result["height"]) == (width, height)
        print("PASS", filename, flush=True)

    def screenshot(self, name):
        screenshot = self.call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        (OUT / f"{name}.png").write_bytes(base64.b64decode(screenshot["data"]))


def check_structure():
    provisioned = a.wait(lambda: a.api(DASH)["dashboard"].get("title") == TITLE, 40)
    assert provisioned
    dashboard = a.api(DASH)["dashboard"]
    assert len(dashboard["panels"]) == 10
    pipeline = next(panel for panel in dashboard["panels"] if panel["id"] == 1)
    assert pipeline["fieldConfig"]["defaults"]["mappings"][0]["options"]["-1"]["text"] == "Unknown"
    assert all(panel["type"] in {"stat", "text", "timeseries", "table"} for panel in dashboard["panels"])
    checks = {p["title"]: [a.q(t["expr"]) for t in p.get("targets", [])] for p in dashboard["panels"]}
    assert all(series for targets in checks.values() for series in targets)
    a.write(("live" if DEMO else "synthetic") + "-provisioned-queries", checks)
    a.write(("live" if DEMO else "synthetic") + "-provisioned-dashboard", dashboard)
    return dashboard


def run(browser):
    a.wait(a.healthy, 90)
    check_structure()
    browser.login()
    common = ["Start-up tenant", "A1 → A2", "Automatic recovery disabled", "Connectivity & policy",
              "TCP 8080 handshake", "TCP 8081 handshake", "A2 identity",
              "Monitoring pipeline", "Observation age", "Probe history"]
    healthy = ["IPv4", "IPv6", "Available", "Expected denial", "Verified A2", "Ready", "Valid"]
    scenarios = (("live", 1, healthy),) if DEMO else (
        ("healthy", 1, healthy), ("unavailable", -1, ["Unavailable", "Stale / unavailable", "Unknown"]),
        ("invalid", 0, ["Invalid", "Unavailable", "Unknown"]), ("restored", 1, healthy),
        ("evicted", 1, healthy + ["100%"]))
    for case, validity, labels in scenarios:
        if not DEMO:
            mode = "partial" if case == "healthy" else case
            a.body("exec", a.PROJECT + "-fixture", "sh", "-c",
                   'printf "%s" "$1" > /tmp/scenario-new && mv /tmp/scenario-new /tmp/scenario',
                   "fixture", mode)

        def ready():
            if a.value("teras_live_history_valid") != validity:
                return False
            if case in ("healthy", "restored", "evicted"):
                size = {"healthy": 48, "restored": 24, "evicted": 96}[case]
                return a.value("teras_live_history_size") == size
            return True

        a.wait(ready, 40)
        freshness = a.q('teras_probe_result_stale{job="teras-live"}')
        assert len(freshness) == 6
        assert all(float(row["value"][1]) == int(validity != 1) for row in freshness)
        samples = a.q('{__name__=~"teras:live_.*"}')
        a.write(case + "-recording-rules", samples)
        for width, height in ((1920, 1080), (1366, 768)):
            browser.render(case, width, height, common + labels)


with tempfile.TemporaryDirectory(prefix="teras-noc-edge-", ignore_cleanup_errors=True) as profile:
    browser = subprocess.Popen([EDGE, "--headless=new", "--disable-background-networking", "--disable-component-update",
                                "--no-first-run", "--no-default-browser-check", "--no-proxy-server",
                                "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                                f"--user-data-dir={profile}", "about:blank"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        port_file = Path(profile, "DevToolsActivePort")
        a.wait(port_file.exists, 15)
        port = port_file.read_text().splitlines()[0]
        with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
            page = next(p for p in json.load(response) if p["type"] == "page")
        with connect(page["webSocketDebuggerUrl"], open_timeout=8, max_size=20 * 1024 * 1024) as ws:
            run(Browser(ws))
    finally:
        browser.terminate()
        browser.wait(timeout=15)
