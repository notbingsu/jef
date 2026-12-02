# Roadmap

<!-- Items run top to bottom. The agent works the first item that is not done and records progress on the item itself. Parked is never worked. Format rules: the run-roadmap skill. -->

## Goal

jef (jev-ultrafast) is a plain-language browser agent: a request is routed with TypeSafe to a TOML skill, which runs the loop page -> indexed elements -> operation + target -> execution. It has a long-running server, a thin `jev` client and a Telegram front end.

## Constraints

- Review: human   <!-- human | auto (auto is reserved, not built yet) -->
- Stack: python (uv)
- Check: .venv/bin/ruff check .
- Check: .venv/bin/pytest
- Check: node --check jev_ultrafast/snapshot.js
- Check: uv build
- Never run: jev, jev-telegram, and any server, bot, browser agent, or script that uses trading, messaging, calendar-or-google, paid-api, or browser, because it acts on real accounts, money, or messages
- Never run: deploys, migrations against real data, and anything that sends messages or moves money
- Override: bstack may commit to bstack/* branches, push them and open PRs, overriding AGENTS.md: "Do not commit or push unless the user requests it." It never merges.
- Never read: .env
- Never read: config/client_secrets.json
- Never read: config/token.json
- Never read: any other file that holds a credential
- Note: Follow the rules in AGENTS.md

<!-- Keys: Review, Stack, Check (one command each, run by the verifier), Never run, Never read, Override, Note. The builder and verifier read this section before they act. Edit it freely. -->

## Items

<!--
Add items in this shape. The example is indented so nothing parses it.
Status is todo | doing | review | done | blocked. The agent fills in Base, PR and Notes.

    ### [1] Short imperative title
    - Status: todo
    - Why: one line on what this unlocks
    - Done when: a checkable predicate, e.g. GET /health returns 200 with {"ok":true}
    - Verify: `command that exits 0 on success` (optional)
    - Base:
    - PR:
    - Notes:
-->

### [1] Record URL transitions per action in the run trace
- Status: review
- Why: A trace only keeps each step's post-action URL (agent.py overwrites the pre-action one), so the pages a run moved through can't be read back.
- Done when: every executed action in a trace's history has `url_before` and `url_after`, taken from the page observed before the action and the page observed after it. The run record has a `url_transitions` list of `{step, from, to}` entries, starting at the skill's URL and holding only steps where the URL changed. A `low` trace keeps both. If the post-action observation fails, `url_after` stays null and the executed action is still logged. A test covers a click that changes the URL and one that doesn't.
- Verify: `.venv/bin/pytest tests/test_agent.py`
- Base: main @ 835d927f79d11ee901b3195427c3683cdd3061a2
- PR: https://github.com/notbingsu/jef/pull/1
- Notes: Use the URLs `Browser.observe()` already returns. No new CDP calls, no heavy imports in the client path (see AGENTS.md). Never retry a mutation; log execution before observing.

## Inbox

Ideas and follow-ups the agent finds. You triage them into Items.

- No CI config found, so every check is shown in full on each PR.

## Parked

Not on the roadmap. The agent never works these. Move a line up into Items when you choose.
