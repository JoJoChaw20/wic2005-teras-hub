"""Render the authenticated Grafana dashboard in a disposable headless Edge profile."""
import base64
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from websockets.sync.client import connect

from acceptance import OUT, PASSWORD, URL

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def capture(phase):
    with tempfile.TemporaryDirectory(prefix="teras-phase1c-browser-", ignore_cleanup_errors=True) as profile:
        browser = subprocess.Popen(
            [EDGE, "--headless=new", "--disable-background-networking", "--disable-component-update",
             "--no-first-run", "--no-default-browser-check", "--no-proxy-server",
             "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
             f"--user-data-dir={profile}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            port_file = Path(profile, "DevToolsActivePort")
            for _ in range(60):
                if port_file.exists():
                    break
                time.sleep(0.25)
            port = port_file.read_text().splitlines()[0]
            with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=4) as response:
                page = next(target for target in json.load(response) if target["type"] == "page")
            with connect(page["webSocketDebuggerUrl"], open_timeout=8, max_size=20 * 1024 * 1024) as ws:
                sequence = 0

                def command(method, **params):
                    nonlocal sequence
                    sequence += 1
                    ws.send(json.dumps({"id": sequence, "method": method, "params": params}))
                    while True:
                        reply = json.loads(ws.recv(timeout=15))
                        if reply.get("id") == sequence:
                            if "error" in reply:
                                raise RuntimeError(reply["error"])
                            return reply.get("result", {})

                def js(expression):
                    reply = command("Runtime.evaluate", expression=expression,
                                    awaitPromise=True, returnByValue=True)
                    if "exceptionDetails" in reply:
                        raise RuntimeError("Browser expression failed")
                    return reply["result"].get("value")

                def wait_js(expression):
                    for _ in range(40):
                        result = js(expression)
                        if result:
                            return result
                        time.sleep(0.5)
                    raise AssertionError("Browser page did not reach expected state")

                def screenshot(name):
                    image = command("Page.captureScreenshot", format="png", captureBeyondViewport=False)
                    (OUT / f"grafana-{name}.png").write_bytes(base64.b64decode(image["data"]))

                command("Page.enable")
                command("Emulation.setDeviceMetricsOverride", width=1600, height=1140,
                        deviceScaleFactor=1, mobile=False)
                command("Page.navigate", url=URL + "/login")
                wait_js("location.pathname === '/login' && document.readyState === 'complete'")
                data = json.dumps({"user": "teras-admin", "password": PASSWORD.read_text()})
                assert js("fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},body:"
                          + json.dumps(data) + "}).then(r=>r.ok)")
                command("Page.navigate", url=URL + "/d/teras-c5-live?from=now-15m&to=now&refresh=5s")
                wait_js("document.title.includes('Teras Hub C5 Live Monitoring')")
                wait_js("document.querySelectorAll('[data-testid*=\"Panel header\"]').length >= 10")
                time.sleep(4)
                diagnostic = js("({text: document.body.innerText, testIds: "
                                "Array.from(document.querySelectorAll('[data-testid]'), e=>e.dataset.testid)"
                                ".filter(v=>/panel|scroll/i.test(v)).slice(0,100)})")
                (OUT / f"grafana-{phase}-dom-selectors.json").write_text(
                    json.dumps(diagnostic, indent=2), encoding="utf-8")
                if phase in ("normal", "restored"):
                    expected = ["Expected denial", "Verified A2", "Fresh", "ipv4", "ipv6", "Healthy"]
                    missing = [label for label in expected if label.casefold() not in diagnostic["text"].casefold()]
                    assert not missing, missing
                time.sleep(2)
                screenshot(phase)
                visible = {}
                for offset in (0, 450):
                    js(f"(() => {{ const p = document.querySelector('[data-testid*=\"Panel header\"]'); "
                       "let e = p; while (e && e !== document.body && "
                       "!((e.scrollHeight > e.clientHeight + 100) && "
                       "['auto','scroll'].includes(getComputedStyle(e).overflowY))) e=e.parentElement; "
                       f"if (e && e !== document.body) e.scrollTop={offset}; else window.scrollTo(0,{offset}); "
                       "return true; })()")
                    time.sleep(1)
                    evidence = js("Object.fromEntries(Array.from(document.querySelectorAll('[data-testid*=\"Panel header\"]'), "
                                  "e=>[e.dataset.testid,e.innerText]))")
                    visible.update(evidence)
                    if phase == "normal" and offset:
                        screenshot(f"normal-{offset}")
                (OUT / f"grafana-{phase}-rendered-panels.json").write_text(
                    json.dumps(visible, indent=2, ensure_ascii=False), encoding="utf-8")
                if phase.startswith("failure") or phase == "alerts":
                    command("Page.navigate", url=URL + "/alerting/list")
                    wait_js("document.body.innerText.includes('Teras live monitoring')")
                    js("Array.from(document.querySelectorAll('button')).find(e => e.textContent.trim()==='List')?.click()")
                    time.sleep(2)
                    screenshot("alert-state-details")
                if phase == "alerts":
                    command("Page.navigate", url=URL + "/alerting/grafana/teras-live-collector/view")
                    wait_js("document.body.innerText.includes('Live collector unavailable or stale')")
                    time.sleep(2)
                    screenshot("collector-alert-restored")
        finally:
            browser.terminate()
            browser.wait(timeout=12)


if __name__ == "__main__":
    capture(sys.argv[1])
