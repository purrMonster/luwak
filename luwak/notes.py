"""Fetch the note sources and cut Markdown into passages, one per heading section."""
from __future__ import annotations

import base64
import fnmatch
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from .config import PRIVATE, Source

MAX_CHARS = 1400
MAX_FILE = 2_000_000
SKIP_DIRS = {".git", ".obsidian", ".trash", "node_modules", "_noai"}
PRIVATE_LINE = re.compile(r"^\s*[\"']?(private|local[_-]only)[\"']?\s*:(?!\s*[\"']?(false|no|off)\b)", re.M | re.I)
ISO = re.compile(r"(?<!\d)20\d\d-\d\d-\d\d(?!\d)")
DATED = ("updated", "modified", "last_activity", "date", "created")      # a note's own date, the best one first
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


@dataclass(frozen=True)
class Passage:
    source: str
    tier: str
    path: str
    heading: str
    text: str
    day: str = ""          # 2026-12-24, if a heading, the file's name or its properties say so


class SyncError(Exception):
    pass


def _git(args: list[str], token: str = "") -> None:
    # The token travels in the environment, not on the command line, so `ps` never shows it.
    env = {"PATH": os.environ.get("PATH", ""), "HOME": "/tmp", "GIT_TERMINAL_PROMPT": "0"}
    for k in ("HTTPS_PROXY", "https_proxy", "SSL_CERT_FILE", "GIT_SSL_CAINFO"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        # Git would repeat this header to wherever a redirect points, so redirects are refused.
        env |= {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
                "GIT_CONFIG_KEY_1": "http.followRedirects", "GIT_CONFIG_VALUE_1": "false"}
    try:
        p = subprocess.run(["git", *args], env=env, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SyncError(f"git {args[0]}: {type(exc).__name__}") from exc
    if p.returncode:
        raise SyncError(f"git failed: {p.stderr.strip()[-200:]}")


def sync(src: Source, root: Path) -> Path:
    if src.path:
        folder = Path(src.path)
        if not folder.is_dir():
            raise SyncError(f"{src.name}: folder not found")
        return folder
    dest = root / src.name
    token = src.token or (os.environ.get(src.token_env, "") if src.token_env else "")
    if src.token_env and not token:
        raise SyncError(f"{src.name}: {src.token_env} is not set")
    if (dest / ".git").is_dir():
        for lock in (dest / ".git").glob("*.lock"):        # left by a power cut; luwak runs one git at a time
            lock.unlink(missing_ok=True)
        _git(["-C", str(dest), "fetch", "--depth", "1", "--", src.url, src.branch or "HEAD"], token)
        _git(["-C", str(dest), "reset", "--hard", "FETCH_HEAD"])
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _git(["clone", "--depth", "1", *(["--branch", src.branch] if src.branch else []), "--", src.url, str(dest)], token)
    return dest


def _flags(text: str) -> dict:
    """The flags in properties that can't be read as YAML."""
    return {m[1]: True for m in PRIVATE_LINE.finditer(text)}


def _front(text: str) -> tuple[dict, str, str]:
    """(metadata, frontmatter text, body). Properties that can't be read but mention a private flag count as private."""
    text = text.lstrip("\ufeff \t\r\n")                    # a byte-order mark or blank line must not hide the flag
    if not re.match(r"---[ \t]*(\n|$)", text):
        return {}, "", text
    parts = re.split(r"^---[ \t]*$", text, maxsplit=2, flags=re.M)
    if len(parts) < 3:                                      # never closed
        return _flags(text), "", text
    try:
        meta = yaml.safe_load(parts[1])
    except (yaml.YAMLError, ValueError, RecursionError):      # ValueError: a date such as 2026-02-30
        meta = None
    if not isinstance(meta, dict):
        meta = _flags(parts[1])
    return meta, parts[1].strip(), parts[2]


def _kept_back(meta: dict, tier: str) -> bool:
    """`private` keeps a note from the public model. `local_only` keeps it from every model, because both are in the cloud."""
    flags = ("local_only",) if tier == PRIVATE else ("private", "local_only")
    for key, value in meta.items():
        if str(key).strip().lower().replace("-", "_") in flags:
            if value is not None and str(value).strip().lower() not in ("false", "no", "off", "0", ""):
                return True
    return False


def day_of(text) -> str:
    """The first real date in it."""
    for found in ISO.findall(str(text)):
        try:
            return date.fromisoformat(found).isoformat()
        except ValueError:
            continue
    return ""


def _split(text: str) -> list[str]:
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        para = para.strip("\n")
        while len(para) > MAX_CHARS:                       # one giant list or table: cut at a line end
            cut = para.rfind("\n", 0, MAX_CHARS)
            cut = cut if cut > MAX_CHARS // 3 else MAX_CHARS
            if cur:
                out.append(cur)
                cur = ""
            out.append(para[:cut])
            para = para[cut:].lstrip("\n")
        if cur and len(cur) + len(para) > MAX_CHARS:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{para}" if cur else para
    return [c for c in [*out, cur] if c.strip()]


def passages(src: Source, rel: str, text: str) -> list[Passage]:
    meta, front, body = _front(text)
    if _kept_back(meta, src.tier):
        return []
    keys = {str(k).strip().lower(): v for k, v in meta.items()}
    whole = day_of(rel) or next(filter(None, (day_of(keys.get(k, "")) for k in DATED)), "")
    out = [Passage(src.name, src.tier, rel, "(properties)", front[:MAX_CHARS], whole)] if front else []
    trail: list[tuple[int, str]] = []
    buf: list[str] = []
    fence = False

    def flush():
        body = "\n".join(buf).strip()
        if body:
            head = " > ".join(t for _, t in trail) or rel
            day = next(filter(None, (day_of(t) for _, t in reversed(trail))), whole)
            out.extend(Passage(src.name, src.tier, rel, head, c, day) for c in _split(body))
        buf.clear()

    for line in body.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else HEADING.match(line)
        if m:
            flush()
            level = len(m[1])
            trail = [t for t in trail if t[0] < level] + [(level, m[2])]
        else:
            buf.append(line)
    flush()
    return out


def read_source(src: Source, folder: Path) -> list[Passage]:
    out: list[Passage] = []
    base = folder.resolve()
    for here, dirs, files in os.walk(base):                # os.walk does not follow linked folders
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            p = Path(here) / name
            rel = p.relative_to(base).as_posix()
            if not name.lower().endswith(".md") or p.is_symlink() or p.stat().st_size > MAX_FILE:
                continue
            if any(fnmatch.fnmatch(rel, pat) for pat in src.exclude):
                continue
            out.extend(passages(src, rel, p.read_text(encoding="utf-8", errors="replace")))
    return out
