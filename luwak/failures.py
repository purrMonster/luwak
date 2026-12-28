"""What luwak couldn't do, kept on this machine so that it can be fixed later.

A message to the private half can hold anything, so its words are left out of the report unless the owner asks for
them. Nothing here is sent anywhere. The briefing's contents are never written down, only which part of it failed.

On the node: python -m luwak.failures [--full]
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__

KEEP_DAYS, KEEP, SHOW = 90, 1000, 40
KINDS = {"wrong": "You said these were wrong", "house": "House commands that weren't carried out", "refused": "Orders luwak can't carry out",
         "notes": "Not found in the notes", "model": "The model couldn't answer", "web": "Web searches that failed", "briefing": "Parts of the briefing that failed",
         "money": "Money questions without an answer",
         "inside": "Errors inside luwak"}


def _line(text: str, limit: int = 300) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit - 1] + "…" if len(text) > limit else text


class Failures:
    def __init__(self, file: Path):
        self.file, self.lock = file, threading.Lock()

    def _read(self) -> list[dict]:
        try:
            lines = self.file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                d = json.loads(line)
                out.append({**d, "at": datetime.fromisoformat(d["at"])})
            except (ValueError, KeyError, TypeError):        # a line cut off by a power cut
                continue
        return out

    def _write(self, items: list[dict]):
        tmp = self.file.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.writelines(json.dumps({**d, "at": d["at"].isoformat()}, ensure_ascii=False) + "\n" for d in items)
        tmp.replace(self.file)

    def add(self, now: datetime, kind: str, text: str, answer: str, secret: bool):
        """`secret`: the words came from the private half."""
        with self.lock:
            try:
                kept = [d for d in self._read() if d["at"] > now - timedelta(days=KEEP_DAYS)][-(KEEP - 1):]
                self._write([*kept, {"at": now, "kind": kind, "text": _line(text), "answer": _line(answer), "secret": secret,
                                     "version": __version__}])
            except OSError:
                pass                # a full disk must not cost the answer

    def drop(self, secret_only: bool = False) -> int:
        with self.lock:
            had = self._read()
            left = [d for d in had if secret_only and not d["secret"]]
            if len(left) < len(had):
                self._write(left)
            return len(had) - len(left)

    def report(self, full: bool = False) -> str:
        with self.lock:
            items = self._read()
        if not items:
            return "No failures are written down."
        day = lambda t: f"{t.day} {t:%b}"
        out = [f"**luwak {__version__}: {len(items)} failure{'s' * (len(items) != 1)}, {day(items[0]['at'])} to {day(items[-1]['at'])}**"]
        hidden, shown = 0, 0
        for kind, title in KINDS.items():
            groups: dict[tuple, list[dict]] = {}
            for d in reversed(items):
                if d["kind"] == kind:
                    secret = d["secret"] and not full
                    hidden += secret
                    groups.setdefault(("(private message)", "") if secret else (d["text"], d["answer"]), []).append(d)
            if not groups:
                continue
            out.append(f"\n**{title}**")
            for (text, answer), same in groups.items():
                if shown == SHOW:
                    break
                shown += 1
                times = f", {len(same)} times" if len(same) > 1 else ""
                said = f"\n  luwak: {answer}" if answer else ""
                out.append(f"- {day(same[0]['at'])} {same[0]['at']:%H:%M} ({same[0]['version']}{times}): {text or '(no message)'}{said}")
        if shown == SHOW:
            out.append(f"\nOnly {SHOW} are shown.")
        if hidden:
            out.append(f"\n{hidden} from your private chats {'is' if hidden == 1 else 'are'} listed without the words. "
                       "\"failures in full\" shows them, in a luwak-private chat only.")
        elif full and any(d["secret"] for d in items):
            out.append("\nThis has words from your private chats. Read it, and take out what you don't want to share, before you paste it anywhere.")
        return "\n".join(out)


if __name__ == "__main__":
    print(Failures(Path(os.environ.get("LUWAK_DATA") or "/data") / "failures.jsonl").report("--full" in sys.argv[1:]))
