from email.parser import BytesParser

import pytest

from pa import hearing
from pa.config import ASR


def test_multipart():
    body, kind = hearing.multipart({"model": "m", "language": "de"}, b"RIFF\x00\r\n--x")
    message = BytesParser().parsebytes(f"Content-Type: {kind}\r\n\r\n".encode() + body)
    parts = {p.get_param("name", header="content-disposition"): p for p in message.get_payload()}
    assert parts["model"].get_payload() == "m" and parts["language"].get_payload() == "de"
    assert parts["file"].get_filename() == "speech.wav"
    assert parts["file"].get_payload(decode=True) == b"RIFF\x00\r\n--x"  # the audio as it is, bytes and all


def test_missing_microphone(monkeypatch):
    ears = hearing.Ears(ASR(url="http://127.0.0.1:1/v1/audio/transcriptions", model="m", source="bluez_input.headset"))
    monkeypatch.setattr(hearing, "sources", lambda: ["alsa_input.usb"])
    with pytest.raises(hearing.Unheard, match="not connected"):
        ears.start()
