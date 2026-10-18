# jef

Read README.md before editing. Keep the loop small: page -> indexed elements -> operation + target -> execution.

- The user's input is a plain-language request. router.py picks the leaf in one TypeSafe request (use_case head + one skill head per multi-leaf branch); consume only the chosen branch's head. Low-confidence routes ask before running.
- Use cases live in skills/ as TOML (branches are directories, leaves are files). Site knowledge goes in a skill's rules, never in Python. No scripted step sequences or hardcoded field values in code.
- TypeSafe chooses an operation and operation-specific target heads in one request. Consume only the selected operation's target.
- Targets must map to observed elements and supported operations. Never let the model emit selectors or executable code.
- TYPE_TEXT invokes the text LLM. Cache a stale retry's value only while its entire helper input is identical.
- Never retry a browser mutation. Log execution before observing its result.
- confirm phrases gate execution in code; they are not model instructions. A gated action without approval stops the run.
- API skills (api = "service.operation"): TypeSafe makes closed-set judgments over code-found candidates (search results, addresses in the details, configured categories); the text model writes only free text and times into a typed schema. A read whose request needs reasoning over its results (TypeSafe's `answer` Noul) gets one more text-model call that answers from the fetched events only; that answer is shown, never acted on. Code validates every field, resolves IDs from its own search results, and confirms every mutation. Never retry a mutation.
- `jev` is a thin client of one long-running server per project (server.py). Requests run one at a time under a console; never print or read input directly, use console.say/ask. Stop only at safe points (console.check() before decisions, actions, model calls and confirmations), never between sending an input or mutation and logging it. A CDP timeout while dispatching input ends the run `uncertain`; never retry it. Warm tabs are for background skills only. The client path must stay free of heavy imports.
- A chat front end (telegram.py) is another client of the same server, not a console inside it: one message is one argv, an `ask` is a Yes/No keyboard, and an id not in `telegram_allowed` runs nothing and gets no reply. It forces `--background` and ends its flags with `--`, so chat words can never become flags. Never send the server an answer it is not waiting for.
- A voice note is an input method of the chat front end, not a skill and not a run: voice.py transcribes it in the client and the words become the same argv a typed message makes. A transcript is details — never a command, never a flag, never executable. The duration cap is checked before the download and again on the decoded audio; an id that may not run anything is never transcribed; audio never touches disk; transcribing happens off the polling thread.
- There are no screenshots; the user watches the real tab and the terminal output. A `background` skill opens its tab in the background of the same Chrome (same profile, same logins), never activates it, and closes it at the end, so a skill with `report = true` prints what the page showed. Never launch a separate Chrome for this: a second instance cannot share the running profile.
- A report is the text model selecting and copying from observed page text; code keeps only values found word for word on the page. It never changes a run's status.
- Keep credentials server-side and .env ignored. .env holds only secrets (API keys); every other setting goes in jev.toml through config.py, validated like skills. Tests must not call paid APIs; they run on default settings (tests/conftest.py).
- A DONE choice is not proof of success.
- Do not commit or push unless the user requests it.

Checks: uv run ruff check ., uv run pytest, node --check jev_ultrafast/snapshot.js, uv build.
