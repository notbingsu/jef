"""jev.toml: jev's settings. None of them are secret; API keys stay in .env, which is git-ignored.

A missing file or key means the default. Unknown keys and values outside a key's choices are rejected, so a typo
fails loudly, as in skills/.
"""

import functools
import os
import tomllib
from pathlib import Path

DEFAULTS = {
    "trace": "full",
    "typesafe_model": "jev-latest",
    "text_model": "deepseek-chat",
    "text_model_base_url": "https://api.deepseek.com/v1",
    "text_model_reasoning": "low",
    # `jev` hands requests to a long-running `jev serve`, started on demand; --no-server runs one in-process.
    "server": True,
    "server_idle_minutes": 10,
    # A run stops at its next safe point after this long; nothing already sent is interrupted.
    "run_timeout_seconds": 180,
    # How long a question a run stopped on is kept, so the next request can be read as its answer.
    "memory_minutes": 5,
    # How long to wait for you to click Allow on Chrome's "Allow remote debugging?" prompt.
    "approval_wait_seconds": 120,
    # Numeric Telegram ids allowed to drive jev from a chat (jev-telegram). Empty means nobody, because a chat
    # request drives your logged-in Chrome and your calendar.
    "telegram_allowed": [],
    # Transcribing a chat's voice notes (jev-telegram). It is on when ASR_API_KEY is set, since there is nothing
    # else to turn on. The model's own limit is 30 seconds; a longer note is refused rather than cut.
    "asr_model": "glm-asr-2512",
    "asr_base_url": "https://api.z.ai/api/paas/v4",
    "asr_max_seconds": 30,
    # Proper nouns to bias recognition towards: "moomoo" and "LinkedIn" are not words a general model expects.
    "asr_hotwords": [],
}
CHOICES = {"trace": ("full", "low", "off"), "text_model_reasoning": ("low", "none")}
# What a list setting holds, since an empty default cannot say: an item's type, what makes one valid, and how to
# say so when it is not.
ITEMS = {
    "telegram_allowed": (int, lambda item: item > 0, "a list of positive whole numbers"),
    "asr_hotwords": (str, lambda item: bool(item.strip()), "a list of non-empty strings"),
}
# These were environment variables. One left in .env would now be ignored without a word, so it is an error instead.
MOVED = {
    "TYPESAFE_MODEL": "typesafe_model",
    "TEXT_MODEL": "text_model",
    "TEXT_MODEL_BASE_URL": "text_model_base_url",
    "TEXT_MODEL_REASONING": "text_model_reasoning",
}


def path():
    return Path.cwd() / "jev.toml"


@functools.cache
def read(file):
    if moved := [name for name in MOVED if name in os.environ]:
        raise ValueError(
            "Move these settings from .env to jev.toml: "
            + ", ".join(f"{name} → {MOVED[name]}" for name in moved)
            + ". Only API keys belong in .env."
        )
    try:
        data = tomllib.loads(file.read_text()) if file.is_file() else {}
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{file}: {error}") from None
    if unknown := set(data) - set(DEFAULTS):
        raise ValueError(f"{file}: unknown keys {sorted(unknown)}; allowed {sorted(DEFAULTS)}")
    for key, value in data.items():
        # The default's type is the setting's type; bool is checked exactly, since True is also an int.
        kind = type(DEFAULTS[key])
        if kind is bool and type(value) is not bool:
            raise ValueError(f"{file}: {key} must be true or false")
        if kind is int and (type(value) is not int or value <= 0):
            raise ValueError(f"{file}: {key} must be a positive whole number")
        if kind is str and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{file}: {key} must be a non-empty string")
        if kind is list:
            item, valid, says = ITEMS[key]
            if not isinstance(value, list) or any(type(v) is not item or not valid(v) for v in value):
                raise ValueError(f"{file}: {key} must be {says}")
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError(f"{file}: {key} must be one of {', '.join(CHOICES[key])}")
    return {**DEFAULTS, **data}


def get(key):
    return read(path())[key]
