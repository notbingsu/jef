"""Turning a voice note into words, offline: a fake transcription endpoint in place of the network, and real
ffmpeg only where a test says so. No paid calls.
"""

import io
import shutil
import subprocess
import wave

import httpx
import pytest

from jev_ultrafast import config, voice

TOKEN = "sk-secret-key"


def settings(tmp_path, text):
    file = tmp_path / "jev.toml"
    file.write_text(text)
    config.read.cache_clear()
    return file


def answering(reply, record=None):
    """A transport that answers every POST with `reply`, which is a Response or an exception to raise."""

    def handle(request):
        if record is not None:
            record.append(request)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return httpx.MockTransport(handle)


def served(monkeypatch, reply, record=None):
    monkeypatch.setenv("ASR_API_KEY", TOKEN)
    monkeypatch.setattr(voice, "CLIENT", httpx.Client(transport=answering(reply, record)))


def ok(text):
    return httpx.Response(200, json={"id": "1", "created": 1, "request_id": "r", "model": "glm-asr-2512", "text": text})


def samples(seconds, rate=voice.RATE):
    return b"\x00\x01" * int(seconds * rate)


# --- what is available ------------------------------------------------------------------------------------


def test_voice_is_off_until_the_key_is_set(monkeypatch):
    monkeypatch.delenv("ASR_API_KEY", raising=False)
    assert "ASR_API_KEY" in voice.missing()
    monkeypatch.setenv("ASR_API_KEY", "   ")  # set but empty is not set
    assert "ASR_API_KEY" in voice.missing()


def test_voice_says_which_half_is_missing(monkeypatch):
    monkeypatch.setenv("ASR_API_KEY", TOKEN)
    monkeypatch.setattr(voice.shutil, "which", lambda name: None)
    assert "ffmpeg" in voice.missing()
    monkeypatch.setattr(voice.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    assert voice.missing() is None


# --- the duration cap -------------------------------------------------------------------------------------


def test_a_note_over_the_cap_is_refused_in_words(tmp_path, monkeypatch):
    settings(tmp_path, "asr_max_seconds = 30\n")
    monkeypatch.setattr(config, "path", lambda: tmp_path / "jev.toml")
    assert voice.cap(29) is None
    assert voice.cap(30) is None  # the cap itself is allowed
    assert "1m15s" in voice.cap(75) and "30s" in voice.cap(75)
    assert voice.cap(None) is None  # a message that claims no duration is settled by the decoded audio


def test_the_decoded_length_is_what_the_cap_is_held_to(tmp_path, monkeypatch):
    """The duration in a message is whatever the sending client claimed, so the samples decide."""
    settings(tmp_path, "asr_max_seconds = 5\n")
    monkeypatch.setattr(config, "path", lambda: tmp_path / "jev.toml")
    monkeypatch.setattr(voice, "decode", lambda audio: (samples(9), 9.0))
    monkeypatch.setattr(voice, "transcribe", lambda sound: pytest.fail("an over-long note must not be sent"))
    with pytest.raises(ValueError, match="9s"):
        voice.transcript(b"ogg")


# --- the WAV this builds ----------------------------------------------------------------------------------


def test_the_wav_header_says_what_the_samples_are():
    """ffmpeg writing WAV to a pipe cannot seek back to fill its sizes in, so the stdlib writes the header."""
    sound = voice.wrap(samples(1.5))
    with wave.open(io.BytesIO(sound), "rb") as file:
        assert (file.getnchannels(), file.getsampwidth(), file.getframerate()) == (1, 2, voice.RATE)
        assert file.getnframes() == int(1.5 * voice.RATE)
    assert sound.startswith(b"RIFF") and b"WAVE" in sound[:16]


# --- the transcript ---------------------------------------------------------------------------------------


def test_a_transcript_is_the_words_and_the_model_is_the_configured_one(tmp_path, monkeypatch):
    settings(tmp_path, 'asr_model = "glm-asr-2512"\nasr_base_url = "https://api.z.ai/api/paas/v4"\n')
    monkeypatch.setattr(config, "path", lambda: tmp_path / "jev.toml")
    sent = []
    served(monkeypatch, ok("Move the dentist to 5.30pm"), sent)
    assert voice.transcribe(b"wav") == "Move the dentist to 5.30pm"
    request = sent[0]
    assert str(request.url) == "https://api.z.ai/api/paas/v4/audio/transcriptions"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    body = request.content
    assert b'name="model"' in body and b"glm-asr-2512" in body
    assert b'name="stream"' in body and b"false" in body
    assert b'filename="voice.wav"' in body


def test_hotwords_ride_along_only_when_they_are_set(tmp_path, monkeypatch):
    settings(tmp_path, 'asr_hotwords = ["moomoo", "LinkedIn"]\n')
    monkeypatch.setattr(config, "path", lambda: tmp_path / "jev.toml")
    sent = []
    served(monkeypatch, ok("how is my moomoo doing"), sent)
    voice.transcribe(b"wav")
    assert sent[0].content.count(b'name="hotwords"') == 2
    settings(tmp_path, "")
    sent.clear()
    voice.transcribe(b"wav")
    assert b"hotwords" not in sent[0].content


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, json={"id": "1"}),  # no text at all
        httpx.Response(200, json={"text": None}),
        httpx.Response(200, json={"text": 42}),
        httpx.Response(200, json={"text": "   "}),
        httpx.Response(200, json=["text"]),  # not an object
        httpx.Response(200, text="not json"),
    ],
)
def test_an_answer_without_usable_words_transcribes_nothing(monkeypatch, reply):
    served(monkeypatch, reply)
    with pytest.raises(ValueError, match="nothing was transcribed|nothing was heard"):
        voice.transcribe(b"wav")


def test_a_transcript_too_long_to_be_a_request_is_refused(monkeypatch):
    served(monkeypatch, ok("word " * (voice.LETTERS // 2)))
    with pytest.raises(ValueError, match="too long"):
        voice.transcribe(b"wav")


def test_a_refusal_is_not_billed_twice(monkeypatch):
    """A transcription changes nothing, so a dropped connection is retried; a refusal never is."""
    sent = []
    served(monkeypatch, httpx.Response(400, json={"code": 1210, "message": "bad request"}), sent)
    with pytest.raises(ValueError, match="HTTP 400"):
        voice.transcribe(b"wav")
    assert len(sent) == 1


def test_a_dropped_connection_is_retried_once(monkeypatch):
    sent = []
    served(monkeypatch, httpx.ConnectError("connection refused"), sent)
    with pytest.raises(ValueError, match="could not be reached"):
        voice.transcribe(b"wav")
    assert len(sent) == 2


def test_no_failure_tells_the_chat_a_key(monkeypatch):
    """httpx puts the URL in its own messages, and a URL on this path can carry a token."""
    for reply in (httpx.ConnectError("x"), httpx.Response(401, json={"code": 401, "message": "bad key"})):
        served(monkeypatch, reply)
        with pytest.raises(ValueError) as raised:
            voice.transcribe(b"wav")
        assert TOKEN not in str(raised.value)


# --- ffmpeg -----------------------------------------------------------------------------------------------


def test_decoding_is_a_fixed_argv_with_no_shell(monkeypatch, tmp_path):
    settings(tmp_path, "asr_max_seconds = 30\n")
    monkeypatch.setattr(config, "path", lambda: tmp_path / "jev.toml")
    seen = {}

    def run(argv, **kwargs):
        seen["argv"], seen["kwargs"] = argv, kwargs
        return subprocess.CompletedProcess(argv, 0, samples(2), b"")

    monkeypatch.setattr(voice.subprocess, "run", run)
    pcm, seconds = voice.decode(b"ogg bytes")
    assert seconds == 2 and len(pcm) == len(samples(2))
    assert seen["argv"][0] == voice.FFMPEG and all(isinstance(word, str) for word in seen["argv"])
    assert "shell" not in seen["kwargs"]  # never a shell: these bytes came off the network
    assert seen["kwargs"]["input"] == b"ogg bytes" and seen["kwargs"]["timeout"] == voice.DECODE_SECONDS
    # -t bounds what a file claiming to be short can make ffmpeg decode.
    assert seen["argv"][seen["argv"].index("-t") + 1] == "31"


def test_audio_ffmpeg_cannot_read_transcribes_nothing(monkeypatch):
    monkeypatch.setattr(
        voice.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, b"", b"invalid data")
    )
    with pytest.raises(ValueError, match="could not be read as audio"):
        voice.decode(b"not audio")


def test_a_decode_that_hangs_is_given_up_on(monkeypatch):
    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(voice.subprocess, "run", hang)
    with pytest.raises(ValueError, match="too long to decode"):
        voice.decode(b"ogg")


def test_a_missing_ffmpeg_is_a_sentence_not_a_traceback(monkeypatch):
    monkeypatch.setattr(voice.subprocess, "run", lambda argv, **kw: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(ValueError, match="ffmpeg could not be run"):
        voice.decode(b"ogg")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_real_ffmpeg_turns_opus_into_samples_this_can_wrap(tmp_path, monkeypatch):
    """The one test that runs ffmpeg: a note Telegram's own encoding produces, decoded and measured."""
    settings(tmp_path, "asr_max_seconds = 30\n")
    monkeypatch.setattr(config, "path", lambda: tmp_path / "jev.toml")
    note = tmp_path / "note.ogg"
    made = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
         "-c:a", "libopus", "-b:a", "24k", str(note)],
        capture_output=True,
    )
    if made.returncode != 0:  # a build without libopus cannot make the fixture this needs
        pytest.skip("this ffmpeg has no libopus encoder")
    pcm, seconds = voice.decode(note.read_bytes())
    assert 1.9 < seconds < 2.2
    with wave.open(io.BytesIO(voice.wrap(pcm)), "rb") as file:
        assert file.getframerate() == voice.RATE and file.getnchannels() == 1
