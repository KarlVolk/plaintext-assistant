"""Settings from config.toml at the project root."""

import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "config.toml"
EXAMPLE = ROOT / "config.example.toml"


@dataclass
class LLM:
    url: str
    model: str
    reasoning: str = "off"  # off, or the template's reasoning_effort: low, medium, xhigh
    temperature: float = 0.7
    language: str = "English"  # the model's replies; the interface (dashboard, CLI) is not translated
    tools: bool = False  # commands as native tool calls instead of ```sh blocks; both kept while models are compared


@dataclass
class ASR:
    url: str  # a server of OpenAI's transcription API, started separately: http://.../v1/audio/transcriptions
    model: str  # as the server names it
    language: str | None = None  # what is spoken: de, en, ...; none: the server guesses
    source: str | None = None  # the microphone, a PipeWire source (pactl list short sources); none: the system's default


@dataclass
class Colors:
    active: str | None = None  # #rrggbb: what you are in (a running appointment, a question); none: the palette's blue
    attention: str | None = None  # #rrggbb: what needs acting on (overdue, a note); none: the palette's orange


@dataclass
class Config:
    data: Path
    formats: Path  # the format definitions; default: the project's formats/
    logs: Path
    llm: LLM
    dashboard: list[str]
    asr: ASR | None  # no [asr] section, or on = false: no speaking to the chat
    colors: Colors
    path: Path  # config.toml itself, for optional modules that read their own section


def create(path: Path = PATH) -> bool:
    """Copy the example to config.toml, if there is none yet; whether it did."""
    if path.exists():
        return False
    shutil.copy(EXAMPLE, path)
    return True


def load(path: Path = PATH) -> Config:
    if not path.exists():
        raise SystemExit(f"{path} is missing: `pa init` creates it from {EXAMPLE.name}")
    raw = tomllib.loads(path.read_text())
    asr = None
    if "asr" in raw and raw["asr"].pop("on", True):
        asr = ASR(**raw["asr"])
    return Config(data=(path.parent / Path(raw["data"]).expanduser()).resolve(),
                  formats=(path.parent / Path(raw.get("formats", "formats")).expanduser()).resolve(), logs=(path.parent / raw["logs"]).resolve(), llm=LLM(**raw["llm"]),
                  dashboard=raw.get("dashboard", []), asr=asr,
                  colors=Colors(**raw.get("colors", {})), path=path)
