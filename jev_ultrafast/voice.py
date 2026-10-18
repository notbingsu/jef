"""A voice note, as the words it says.

Speaking is not a skill and not a run: it is another way to say the same request, so a note is turned into text
here, in the chat front end, and becomes the exact argv a typed message becomes. The server never learns that voice
exists, which is what keeps routing, the pending question, every confirmation and every trace unchanged.

Telegram records voice notes as OGG/Opus; GLM-ASR takes .wav or .mp3 and at most 30 seconds. So ffmpeg decodes the
note to raw samples, which this writes a WAV header onto — raw rather than `-f wav`, because WAV written to a pipe
carries placeholder sizes in its header that a strict reader may reject, and because the decoded length is the only
honest duration: the one in the message is whatever the sending client claimed.

Like the rest of the client path, this imports nothing heavy, and nothing here ever touches the disk: the audio
lives in memory for the length of one request and the transcript is all that survives it.
"""

import io
import os
import shutil
import subprocess
import time
import wave

import httpx

from . import config

FFMPEG = "ffmpeg"
RATE = 16000  # mono 16-bit, so a second is 32 kB and the API's 30 are under a megabyte
WIDTH = 2
BYTES = 25_000_000  # the API's own cap on one file
LETTERS = 2000  # a transcript longer than this is not a request anyone spoke on purpose
DECODE_SECONDS = 30
TIMEOUT = 60
# A dropped connection, as opposed to a refusal: the same distinction model.py draws, kept here rather than
# imported, because that module pulls in the model SDKs and this one is on the client path.
TRANSIENT = (httpx.ConnectError, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)
CLIENT = httpx.Client(timeout=TIMEOUT)


def missing():
    """Why a voice note cannot be transcribed here, or None when it can. The key being set is the switch: there is
    nothing else to turn on, and a chat that says which half is missing is better than a setting to forget."""
    if not os.environ.get("ASR_API_KEY", "").strip():
        return "voice needs ASR_API_KEY in .env; nothing was transcribed."
    if not shutil.which(FFMPEG):
        return "voice needs ffmpeg on PATH (brew install ffmpeg); nothing was transcribed."
    return None


def clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def cap(seconds):
    """How a note that is too long to transcribe is refused, or None. Asked twice: once of the length the message
    claims, before anything is downloaded, and once of the audio itself, which is the one that is true."""
    limit = config.get("asr_max_seconds")
    if seconds and seconds > limit:
        return f"that voice message is {clock(seconds)}; the limit is {clock(limit)} — say it shorter, or type it."
    return None


def decode(audio):
    """OGG/Opus bytes → (16 kHz mono samples, seconds). The audio arrived over the network, so ffmpeg gets a fixed
    argv and no shell, no stdin of its own, a deadline, and `-t` so that a file claiming to be short cannot have it
    decode an hour of anything."""
    limit = config.get("asr_max_seconds")
    try:
        done = subprocess.run(
            [
                FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error",
                "-i", "pipe:0",
                "-t", str(limit + 1),  # one second past the cap, so an over-long note is caught rather than cut
                "-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(RATE), "-ac", "1", "pipe:1",
            ],
            input=audio,
            capture_output=True,
            timeout=DECODE_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("that voice message took too long to decode; nothing was transcribed.") from None
    except OSError:
        raise ValueError("ffmpeg could not be run; nothing was transcribed.") from None
    samples = done.stdout
    if done.returncode != 0 or not samples:
        raise ValueError("that voice message could not be read as audio; nothing was transcribed.")
    if len(samples) > BYTES:
        raise ValueError("that voice message is too large to transcribe; nothing was transcribed.")
    return samples, len(samples) / (RATE * WIDTH)


def wrap(samples):
    """A WAV file around decoded samples. The stdlib writes the header, so its sizes are right."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(WIDTH)
        file.setframerate(RATE)
        file.writeframes(samples)
    return buffer.getvalue()


def post(url, key, fields, sound):
    """POST the audio. A transcription changes nothing, so a dropped connection or a busy provider is retried once;
    a refusal never is, since an identical second call would only be billed again. Errors are raised as plain
    sentences, because httpx puts the URL in its own messages and a URL on this path can carry a token."""
    for attempt in range(2):
        try:
            response = CLIENT.post(
                url,
                data=fields,
                files={"file": ("voice.wav", sound, "audio/wav")},
                headers={"Authorization": f"Bearer {key}"},
            )
        except TRANSIENT:
            if attempt:
                break
            continue
        except httpx.HTTPError:
            break
        if response.status_code in {429, 503, 529} and not attempt:
            time.sleep(0.5)
            continue
        if response.is_error:
            raise ValueError(f"transcription returned HTTP {response.status_code}; nothing was transcribed.")
        try:
            return response.json()
        except ValueError:
            raise ValueError("transcription sent no usable answer; nothing was transcribed.") from None
    raise ValueError("the transcription service could not be reached; nothing was transcribed.")


def transcribe(sound):
    """One WAV's transcript, checked: the answer must carry a non-empty `text`, and nothing else is read out of it.
    A model writes these words, so they are a request's details and never anything executable."""
    key = os.environ.get("ASR_API_KEY", "").strip()
    fields = {"model": config.get("asr_model"), "stream": "false"}
    if hotwords := config.get("asr_hotwords"):
        fields["hotwords"] = hotwords  # repeated form fields, which is how this API takes an array
    answer = post(config.get("asr_base_url").rstrip("/") + "/audio/transcriptions", key, fields, sound)
    said = answer.get("text") if isinstance(answer, dict) else None
    if not isinstance(said, str) or not said.strip():
        raise ValueError("nothing was heard in that voice message; say it again, or type it.")
    said = " ".join(said.split())
    if len(said) > LETTERS:
        raise ValueError("that transcript is too long to run as a request; type it instead.")
    return said


def transcript(audio):
    """What a voice note says: decoded, held to the duration cap, and transcribed."""
    samples, seconds = decode(audio)
    if why := cap(seconds):
        raise ValueError(why)
    return transcribe(wrap(samples))
