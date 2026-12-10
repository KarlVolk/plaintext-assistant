"""Speaking to the chat: a server of OpenAI's transcription API (POST /v1/audio/transcriptions),
started separately, turns a recording into text. The microphone is open only while recording
(pw-record), so a Bluetooth headset is back in its high-quality profile after."""

import json
import os
import signal
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from pa.config import ASR


class Unheard(Exception):
    """Why there is no text: the problem, for the user."""


class Ears:
    """Records between `start` and `stop`, which returns the text."""

    def __init__(self, asr: ASR):
        self.asr = asr
        self.recording: subprocess.Popen | None = None
        self.wav = Path(tempfile.gettempdir()) / f"pa-{os.getpid()}.wav"

    def start(self) -> None:
        """Open the microphone and record, until `stop` or `cancel`."""
        if self.asr.source and self.asr.source not in sources():  # pw-record would fall back to the default, unheard
            raise Unheard(f"microphone not connected: {self.asr.source}")
        self.recording = subprocess.Popen(
            ["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16",
             *(["--target", self.asr.source] if self.asr.source else []), str(self.wav)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def cancel(self) -> None:
        """Close the microphone, keeping nothing."""
        if self.recording:
            self.recording.send_signal(signal.SIGINT)  # pw-record finishes the file and exits
            self.recording.wait(timeout=5)
            self.recording = None
        self.wav.unlink(missing_ok=True)

    def stop(self) -> str:
        """Close the microphone and return what was said."""
        self.recording.send_signal(signal.SIGINT)
        self.recording.wait(timeout=5)
        self.recording = None
        try:
            audio = self.wav.read_bytes()
        finally:
            self.wav.unlink(missing_ok=True)
        fields = {"model": self.asr.model, "response_format": "json"} | ({"language": self.asr.language} if self.asr.language else {})
        body, kind = multipart(fields, audio)
        request = urllib.request.Request(self.asr.url, data=body, headers={"Content-Type": kind})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                text = json.load(response)["text"].strip()
        except urllib.error.HTTPError as e:
            raise Unheard(f"asr: {e.code} {e.read().decode(errors='replace')}") from e
        except (urllib.error.URLError, OSError) as e:
            raise Unheard(f"asr: no server at {self.asr.url} ({e})") from e
        if not text:
            raise Unheard("nothing understood")
        return text

    def close(self) -> None:
        """Close the microphone."""
        self.cancel()


def sources() -> list[str]:
    """The PipeWire sources there are now, by name."""
    out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True).stdout
    return [line.split("\t")[1] for line in out.splitlines() if "\t" in line]


def multipart(fields: dict[str, str], audio: bytes) -> tuple[bytes, str]:
    """A multipart/form-data body with `fields` and `audio` as the file (a WAV), and its content type."""
    boundary = uuid.uuid4().hex
    head = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
                   for name, value in fields.items())
    head += f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="speech.wav"\r\nContent-Type: audio/wav\r\n\r\n'
    return head.encode() + audio + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"
