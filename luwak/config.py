"""Settings come from the environment, note sources from a YAML file. Nothing personal has a default."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PUBLIC, PRIVATE = "public", "private"
# The strongest of Venice's private models that still answers within a minute or so (compared on 2026-12-28, see the runbook).
VENICE_MODEL = "z-ai-glm-5-4"


@dataclass(frozen=True)
class Source:
    name: str
    tier: str
    url: str = ""          # a git repository to clone, or
    path: str = ""         # a folder that is already there
    branch: str = ""
    token_env: str = ""    # name of the env var that holds a read-only token
    exclude: tuple[str, ...] = ()
    token: str = field(default="", repr=False)     # the token itself, for people added on the node; never from the YAML file


@dataclass
class Settings:
    data: Path = Path("/data")
    tz: str = "UTC"
    api_key: str = ""
    owners: tuple[str, ...] = ()
    guest: bool = False    # not the first person: see people.py
    house_group: str = ""  # who may control the house; blank: the first person only
    embed_url: str = ""
    claude_bin: str = "claude"
    claude_model: str = "sonnet"
    claude_daily: int = 100
    venice_url: str = "https://api.venice.ai/api/v1"
    venice_key: str = ""
    venice_model: str = VENICE_MODEL
    venice_effort: str = "max"
    venice_daily: int = 100
    web: str = "auto"
    web_daily: int = 50
    hass_url: str = ""
    hass_token: str = ""
    vikunja_url: str = ""
    vikunja_token: str = ""
    ntfy_url: str = ""
    ntfy_topic: str = "luwak-briefing"
    ntfy_token: str = ""
    speak_key: str = ""
    mail_host: str = ""
    mail_port: int = 993
    mail_user: str = ""
    mail_password: str = ""
    mail_folders: tuple[str, ...] = ("INBOX",)
    mail_senders: tuple[str, ...] = ()
    tally_url: str = ""
    tally_key: str = ""
    brief_at: str = "08:00"
    index_at: str = "03:30"
    sources: list[Source] = field(default_factory=list)

    @property
    def private_on(self) -> bool:
        # Someone without a vault still gets the private model, which can read the public notes and the web.
        return bool(self.venice_key and self.venice_model and self.owners
                    and (self.guest or any(s.tier == PRIVATE for s in self.sources)))


def load_sources(path: str) -> list[Source]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    out, seen = [], set()
    for item in raw.get("sources") or []:
        # No default tier: a source with a missing or misspelt tier stops luwak from starting,
        # because guessing wrong could send private notes to the wrong model.
        if item.get("tier") not in (PUBLIC, PRIVATE):
            raise ValueError(f"source {item.get('name')!r}: tier must be 'public' or 'private'")
        if bool(item.get("url")) == bool(item.get("path")):
            raise ValueError(f"source {item.get('name')!r}: give either url or path")
        if not item.get("name") or item["name"] in seen or "/" in item["name"] or item["name"].startswith("."):
            raise ValueError(f"source name {item.get('name')!r} is missing, repeated or not a plain name")
        # Something that needs a token to read is not public, whatever the file says.
        if item["tier"] == PUBLIC and item.get("token_env"):
            raise ValueError(f"source {item['name']!r}: a public source can't need a token")
        if "token" in item:
            raise ValueError(f"source {item['name']!r}: a token doesn't belong in this file; name its variable in token_env")
        seen.add(item["name"])
        out.append(Source(**{**item, "exclude": tuple(item.get("exclude") or ())}))
    # A public folder that overlaps a private one would hand the vault to the public model.
    for a in (s for s in out if s.path and s.tier == PUBLIC):
        for b in (s for s in out if s.path and s.tier == PRIVATE):
            pa, pb = Path(a.path).resolve(), Path(b.path).resolve()
            if pa == pb or pa in pb.parents or pb in pa.parents:
                raise ValueError(f"public source {a.name!r} overlaps private source {b.name!r}")
    return out


def from_env(env=os.environ) -> Settings:
    def g(name: str, default: str = "") -> str:
        return (env.get(f"LUWAK_{name}") or default).strip()

    s = Settings(
        data=Path(g("DATA", "/data")), tz=env.get("TZ") or "UTC",
        api_key=g("API_KEY"),
        owners=tuple(o.strip().lower() for o in g("OWNERS").split(",") if o.strip()),
        house_group=g("HOUSE_GROUP"), embed_url=g("EMBED_URL"),
        claude_bin=g("CLAUDE_BIN", "claude"), claude_model=g("CLAUDE_MODEL", "sonnet"),
        claude_daily=int(g("CLAUDE_DAILY", "100")),
        venice_url=g("VENICE_URL", "https://api.venice.ai/api/v1").rstrip("/"),
        venice_key=g("VENICE_KEY"), venice_model=g("VENICE_MODEL", VENICE_MODEL), venice_daily=int(g("VENICE_DAILY", "100")),
        venice_effort=g("VENICE_EFFORT", "max").lower(), web=g("WEB", "auto").lower(), web_daily=int(g("WEB_DAILY", "50")),
        hass_url=g("HASS_URL"), hass_token=g("HASS_TOKEN"),
        vikunja_url=g("VIKUNJA_URL").rstrip("/"), vikunja_token=g("VIKUNJA_TOKEN"),
        ntfy_url=g("NTFY_URL").rstrip("/"), ntfy_topic=g("NTFY_TOPIC", "luwak-briefing"), ntfy_token=g("NTFY_TOKEN"),
        mail_host=g("MAIL_HOST"), mail_port=int(g("MAIL_PORT", "993")),
        mail_user=g("MAIL_USER"), mail_password=g("MAIL_PASSWORD"),
        mail_folders=tuple(f.strip() for f in g("MAIL_FOLDERS", "INBOX").split(",") if f.strip()),
        mail_senders=tuple(a.strip().lower() for a in g("MAIL_SENDERS").split(",") if a.strip()),
        tally_url=g("TALLY_URL").rstrip("/"), tally_key=g("TALLY_KEY"),
        speak_key=g("SPEAK_KEY"), brief_at=g("BRIEF_AT", "08:00"),
        index_at=g("INDEX_AT", "03:30"),
        sources=load_sources(g("SOURCES", "/config/sources.yaml")),
    )
    if len(s.api_key) < 24:
        raise ValueError("LUWAK_API_KEY must be set and at least 24 characters")
    if not s.owners:
        raise ValueError("LUWAK_OWNERS must name the Open WebUI account that may use luwak")
    for name, at in (("LUWAK_INDEX_AT", s.index_at), ("LUWAK_BRIEF_AT", s.brief_at)):
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
            raise ValueError(f"{name} must be a time such as 03:30")
    if s.web not in ("auto", "ask", "off"):
        raise ValueError("LUWAK_WEB must be auto, ask or off")
    if s.venice_effort not in ("none", "minimal", "low", "medium", "high", "xhigh", "max"):
        raise ValueError("LUWAK_VENICE_EFFORT must be none, minimal, low, medium, high, xhigh or max")
    if s.speak_key and (len(s.speak_key) < 24 or s.speak_key == s.api_key):
        raise ValueError("LUWAK_SPEAK_KEY must be at least 24 characters and differ from LUWAK_API_KEY")
    return s
