"""M4: drive cli.run_browser end to end with an offline fake Browser and scripted choices. No Chrome, no models."""
import json
import os
import sys
from pathlib import Path

from jev_ultrafast import agent as loop
from jev_ultrafast import cli
from jev_ultrafast.browser import StalePage, fingerprint
from jev_ultrafast.skills import Skill

START = "https://example.test/"


def page(url):
    p = {"url": url, "title": "T", "text": "T", "scroll": {"y": 0},
         "actions": [{"id": "e3", "kind": "click", "label": "Go", "role": "button", "value": "", "node": 20},
                     {"id": "wait", "kind": "wait", "label": "Wait"}]}
    p["fingerprint"] = fingerprint(p)
    return p


class FakeBrowser:
    script = []  # post-action observations: a URL, or an exception to raise
    act_error = None
    tab = "fake"

    def __init__(self, url, background=False):
        self.url = url
        self.first = True

    def observe(self):
        if self.first:
            self.first = False
            return page(self.url)
        nxt = FakeBrowser.script.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        self.url = nxt
        return page(nxt)

    def fresh(self, _p):
        return True

    def act(self, action, page, text=None):
        if FakeBrowser.act_error:
            raise FakeBrowser.act_error

    def close(self):
        pass


def scenario(name, choices, script, act_error=None, mode="low"):
    FakeBrowser.script, FakeBrowser.act_error = list(script), act_error
    seq = list(choices)

    def choose(page, goal, history, rules):
        c = seq.pop(0)
        return {"choice": c, "operation": "DONE" if c == "DONE" else "CLICK", "target": None if c == "DONE" else "1",
                "confidence": 1.0, "probabilities": {c: 1.0}, "latency_ms": 1, "usage": {}}

    loop.choose = choose
    skill = Skill(path=f"m4/{name}", task="Search.", url=START)
    try:
        out = cli.run_browser(skill, "", close=True, background=False, trace=mode)
        status = out.get("status") if isinstance(out, dict) else out
    except Exception as e:  # noqa: BLE001
        status = f"raised {type(e).__name__}: {e}"
    path = sorted(Path("artifacts/runs/m4", name).glob("*.json"))[-1]
    trace = json.loads(path.read_text())
    print(f"=== {name} (trace={mode}) -> {status}")
    print("history:", json.dumps([{k: h.get(k) for k in ("step", "action", "url_before", "url_after", "page_changed", "unconfirmed")} for h in trace["history"]], indent=1))
    print("url_transitions:", json.dumps(trace["url_transitions"]))
    print("history keys present (step 1):", sorted(trace["history"][0].keys()) if trace["history"] else None)
    print()


loop.Browser = FakeBrowser
scenario("moves_then_stays_low", ["e3", "e3", "DONE"], [START + "results", START + "results"], mode="low")
scenario("moves_then_stays_full", ["e3", "e3", "DONE"], [START + "results", START + "results"], mode="full")
scenario("three_hops_back_low", ["e3", "e3", "DONE"], [START + "a", START], mode="low")
scenario("stale_post_observe_low", ["e3", "DONE"], [StalePage("changed"), START + "after"], mode="low")
scenario("observe_crash_low", ["e3"], [RuntimeError("tab gone")], mode="low")
scenario("act_timeout_low", ["e3"], [], act_error=TimeoutError("cdp"), mode="low")
