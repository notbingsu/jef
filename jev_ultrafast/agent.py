"""The complete agent loop. Typed choices, observable state, bounded execution."""

import re
import time

from . import console
from .browser import Browser, StalePage
from .model import action_space, choose, field_context, field_text
from .questions import MAX_STEPS

# uncertain: Chrome never confirmed the last input, so it may or may not have happened. That run is over.
STOPPED = {"done", "blocked", "declined", "uncertain"}


def needs_approval(action, confirm):
    """True when a click/select target's observed label contains a confirm phrase as whole words."""
    return action["kind"] in {"click", "select"} and any(
        re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", action["label"], re.I) for phrase in confirm
    )


class Agent:
    def __init__(self, url, goals, *, rules=(), confirm=(), approve=None, background=False, browser=None):
        task = goals.strip() if isinstance(goals, str) else "\n".join(goals).strip()
        if not task:
            raise ValueError("Supply a task")
        # Skill rules reach the model; confirm phrases gate execution and never reach the model.
        self.rules = tuple(rules)
        self.confirm = tuple(confirm)
        self.approve = approve
        self.pending_text = None
        # A given browser (a warm tab) is the caller's to keep or close.
        self.browser = browser or Browser(url, background=background)
        try:
            page = self.browser.observe()
        except Exception:
            self.browser.close()
            raise
        self.state = dict(
            browser=self.browser,
            goal=task,
            page=page,
            decision=None,
            history=[],
            # The pages the run moved through: where it started, then each action that changed the URL.
            url_transitions=[{"step": 0, "from": None, "to": url}],
            status="ready",
            decisions=[],
            text_calls=[],
            elapsed_ms=0,
            started_at=None,
        )

    def snapshot(self):
        return {
            **{k: v for k, v in self.state.items() if k != "browser"},
            "elements": action_space(self.state["page"]["actions"])[0],
        }

    def command(self, name, body=None):
        body = body or {}
        state = self.state
        if name == "tick":
            try:
                self.command("predict", {})
                return self.command("act", {"fingerprint": state["page"]["fingerprint"]})
            except StalePage:
                state["decision"] = None
                state["status"] = "ready"
                state["page"] = state["browser"].observe()
                state["elapsed_ms"] = round((time.perf_counter() - state["started_at"]) * 1000)
                return self.snapshot()
        elif name == "predict":
            if not state["browser"]:
                raise ValueError("No browser attached")
            if state["started_at"] is None:
                state["started_at"] = time.perf_counter()
            if not state["browser"].fresh(state["page"]):
                state["page"] = state["browser"].observe()
            state["decision"] = None
            if state["status"] in STOPPED:
                raise ValueError("This run has stopped. Start a fresh run.")
            if len(state["decisions"]) >= MAX_STEPS * 2:
                raise ValueError("Reached the run's model-call budget")
            console.check()  # a safe point: nothing is in flight before a decision
            state["decision"] = choose(state["page"], state["goal"], state["history"], self.rules)
            state["decisions"].append(
                {
                    **state["decision"],
                    "fingerprint": state["page"]["fingerprint"],
                    "elapsed_ms": round((time.perf_counter() - state["started_at"]) * 1000),
                }
            )
            state["status"] = "predicted"
        elif name == "act":
            decision, page = state["decision"], state["page"]
            if not decision or body.get("fingerprint") != page["fingerprint"]:
                raise ValueError("Observe and choose before acting")
            # Consume once, before any mutation or model call. A retry cannot double-click.
            state["decision"] = None
            selected = decision["choice"]
            if selected in {"DONE", "BLOCKED"}:
                if not state["browser"].fresh(page):
                    state["status"] = "ready"
                    raise StalePage("Page changed since the decision. Choose again.")
                state["status"] = "done" if selected == "DONE" else "blocked"
                state["elapsed_ms"] = round((time.perf_counter() - state["started_at"]) * 1000)
                return self.snapshot()
            action = next(a for a in page["actions"] if a["id"] == selected)
            if len(state["history"]) >= MAX_STEPS:
                state["status"] = "blocked"
                raise ValueError(f"Stopped at the {MAX_STEPS}-action budget")
            # A safe point: the decision is consumed and nothing is sent yet, so stopping here leaves no half-action.
            console.check()
            # Without an approver, a gated action stops the run instead of executing.
            if needs_approval(action, self.confirm) and not (self.approve and self.approve(action, decision)):
                state["status"] = "declined"
                state["elapsed_ms"] = round((time.perf_counter() - state["started_at"]) * 1000)
                return self.snapshot()
            text, helper = None, None
            if action["kind"] == "fill":
                if not state["browser"].fresh(page):
                    raise StalePage("Page changed before text generation. Choose again.")
                context = field_context(state["goal"], action, page, state["history"], self.rules)
                if self.pending_text and self.pending_text[0] == context:
                    _, text, helper = self.pending_text
                else:
                    text, helper = field_text(context)
                    self.pending_text = (context, text, helper)
                    state["text_calls"].append({**helper, "field": action["label"], "value": text})
            # Browser.act checks freshness immediately before input, including after text generation or approval.
            try:
                state["browser"].act(action, page, text=text)
                confirmed = True
            except TimeoutError:
                # Chrome took the input but never answered: it may have landed. Log it as executed; never retry.
                confirmed = False
            self.pending_text = None
            state["elapsed_ms"] = round((time.perf_counter() - state["started_at"]) * 1000)
            # Record execution before observing. A stale post-action observation must not erase the action.
            state["history"].append(
                {
                    "step": len(state["history"]) + 1,
                    "action": action["label"],
                    "kind": action["kind"],
                    "choice": selected,
                    "probability": decision["probabilities"][selected],
                    "confidence": decision["confidence"],
                    "latency_ms": decision["latency_ms"],
                    "text": text,
                    "text_helper": helper["model"] if helper else None,
                    "text_latency_ms": helper["latency_ms"] if helper else 0,
                    "operation": decision["operation"],
                    "target": decision["target"],
                    "page_changed": None,
                    # The URL observed before the action; the one after stays null until a post-action read lands.
                    "url_before": page["url"],
                    "url_after": None,
                    "usage": decision["usage"],
                    "executed_ms": round((time.perf_counter() - state["started_at"]) * 1000),
                    "elapsed_ms": state["elapsed_ms"],
                    **({} if confirmed else {"unconfirmed": True}),
                }
            )
            if not confirmed:
                state["status"] = "uncertain"
                return self.snapshot()
            state["page"] = state["browser"].observe()
            state["elapsed_ms"] = round((time.perf_counter() - state["started_at"]) * 1000)
            step = state["history"][-1]
            step.update(
                page_changed=state["page"]["fingerprint"] != page["fingerprint"],
                url_after=state["page"]["url"],
                elapsed_ms=state["elapsed_ms"],
            )
            if step["url_after"] != step["url_before"]:
                state["url_transitions"].append(
                    {"step": step["step"], "from": step["url_before"], "to": step["url_after"]}
                )
            repeated = state["history"][-3:]
            state["status"] = (
                "blocked"
                if len(repeated) == 3 and all(h["page_changed"] is False and h["kind"] != "wait" for h in repeated)
                else "ready"
            )
        else:
            raise ValueError("Unknown command")
        return self.snapshot()

    def run(self):
        while self.state["status"] not in STOPPED:
            yield self.command("tick")

    def close(self):
        self.browser.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
