"""One SQLite file per tier. Keyword search (FTS5) and meaning (embeddings), merged by rank.

A few thousand passages fit in memory, so comparing against every vector takes milliseconds
and no vector database is needed.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np

from .notes import Passage, day_of

QUERY_PREFIX = "Represent this sentence for searching relevant passages: "   # bge models expect it
STOP = set("a an and are as at be by did do does for from had has have how i in is it its me my of on or our "
           "that the their there this to was we were what when where which who why will with you your".split())
RRF_K = 60
PER_FILE = 3


@dataclass(frozen=True)
class Hit:
    passage: Passage
    score: float


class Embedder:
    """Client for the embedding-worker on the same node: POST /embed {"texts": [...]}."""

    def __init__(self, url: str, client: httpx.Client | None = None):
        self.url = url.rstrip("/")
        self.client = client or httpx.Client(timeout=120)

    def __call__(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 32):
            r = self.client.post(f"{self.url}/embed", json={"texts": texts[i:i + 32]})
            r.raise_for_status()
            out.extend(r.json()["embeddings"])
        return np.asarray(out, dtype=np.float32)


def _sha(p: Passage) -> str:
    return hashlib.sha256("\0".join((p.source, p.path, p.heading, p.text)).encode()).hexdigest()


class Store:
    def __init__(self, file: Path, tier: str, embed=None):
        file.parent.mkdir(parents=True, exist_ok=True)
        self.tier, self.embed, self.lock = tier, embed, threading.Lock()
        self.db = sqlite3.connect(file, check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS p(id INTEGER PRIMARY KEY, sha TEXT UNIQUE, source TEXT, path TEXT,
                heading TEXT, text TEXT, vec BLOB);
            CREATE VIRTUAL TABLE IF NOT EXISTS f USING fts5(path, heading, text, tokenize='porter unicode61');
        """)
        have = {r[1] for r in self.db.execute("PRAGMA table_info(p)")}
        for col, kind in (("day", "TEXT DEFAULT ''"), ("pos", "INTEGER DEFAULT 0")):      # new in 0.3.2; the next read fills them
            if col not in have:
                self.db.execute(f"ALTER TABLE p ADD COLUMN {col} {kind}")
        self._load()

    def _load(self):
        sizes = self.db.execute("SELECT length(vec), count(*) FROM p WHERE vec IS NOT NULL GROUP BY 1").fetchall()
        if len(sizes) > 1:                  # the embedding model changed halfway: start its vectors again
            with self.db:
                self.db.execute("UPDATE p SET vec=NULL")
        rows = self.db.execute("SELECT id, vec FROM p WHERE vec IS NOT NULL ORDER BY id").fetchall()
        self.ids = [r[0] for r in rows]
        self.mat = np.stack([np.frombuffer(r[1], dtype=np.float32) for r in rows]) if rows else None

    def counts(self) -> dict:
        with self.lock:
            n, v = self.db.execute("SELECT count(*), count(vec) FROM p").fetchone()
        return {"passages": n, "with_meaning": v}

    def replace(self, source: str, items: list[Passage]) -> dict:
        """Make `items` the whole content of one source. Unchanged passages keep their vector."""
        if any(p.tier != self.tier for p in items):
            raise ValueError(f"a passage from another tier was offered to the {self.tier} index")
        want = {_sha(p): p for p in items}
        with self.lock, self.db:
            have = dict(self.db.execute("SELECT sha, id FROM p WHERE source=?", (source,)))
            for sha in have.keys() - want.keys():
                self.db.execute("DELETE FROM p WHERE id=?", (have[sha],))
                self.db.execute("DELETE FROM f WHERE rowid=?", (have[sha],))
            for sha in want.keys() - have.keys():
                p = want[sha]
                cur = self.db.execute("INSERT INTO p(sha,source,path,heading,text) VALUES(?,?,?,?,?)",
                                      (sha, p.source, p.path, p.heading, p.text))
                self.db.execute("INSERT INTO f(rowid,path,heading,text) VALUES(?,?,?,?)",
                                (cur.lastrowid, f"{p.source} {p.path}", p.heading, p.text))
            # Not part of the fingerprint, so a new date or place in the file costs no new vector.
            self.db.executemany("UPDATE p SET day=?, pos=? WHERE sha=?", [(p.day, i, sha) for i, (sha, p) in enumerate(want.items())])
        return {"added": len(want.keys() - have.keys()), "removed": len(have.keys() - want.keys())}

    def drop_except(self, sources: set[str]):
        """Forget sources that were removed from the configuration."""
        with self.lock, self.db:
            for (s,) in self.db.execute("SELECT DISTINCT source FROM p").fetchall():
                if s not in sources:
                    self.db.execute("DELETE FROM f WHERE rowid IN (SELECT id FROM p WHERE source=?)", (s,))
                    self.db.execute("DELETE FROM p WHERE source=?", (s,))
            self._load()

    def fill_vectors(self) -> str:
        """Embed what has no vector yet. If the worker is down, keyword search still works."""
        with self.lock:
            todo = self.db.execute("SELECT id, source, path, heading, text FROM p WHERE vec IS NULL").fetchall()
        problem = ""
        if todo and self.embed:
            try:
                for i in range(0, len(todo), 128):
                    part = todo[i:i + 128]
                    vecs = self.embed([f"{s} {path} {h}\n{t}" for _, s, path, h, t in part])
                    with self.lock, self.db:
                        self.db.executemany("UPDATE p SET vec=? WHERE id=?",
                                            [(v.astype(np.float32).tobytes(), r[0]) for v, r in zip(vecs, part)])
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                problem = f"embedding worker: {type(exc).__name__}"
        with self.lock:
            self._load()
        return problem

    def recent(self, since: str, until: str, k: int = 20) -> list[Passage]:
        """What is dated in these days. The start of every entry comes before the rest of any, and files take turns, so a
        long runbook can't fill all the places."""
        with self.lock:
            rows = self.db.execute("SELECT source, path, heading, text, day FROM p WHERE day BETWEEN ? AND ? "
                                   "ORDER BY day DESC, source, path, heading = '(properties)', pos", (since, until)).fetchall()
        entries, files, ranked = {}, {}, []
        for row in rows:
            trail = row[2].split(" > ")
            top = next((i for i, t in enumerate(trail) if day_of(t)), -1)
            file, entry = row[:2], (*row[:2], row[4], *trail[:top + 1])
            if entry not in entries:
                entries[entry] = [files.get(file, 0), 0]
                files[file] = files.get(file, 0) + 1
            nth, part = entries[entry]
            entries[entry][1] += 1
            ranked.append((part, nth, Passage(row[0], self.tier, *row[1:])))
        ranked.sort(key=lambda r: r[:2])            # stable, so the newest stays first
        return [p for *_, p in ranked[:k]]

    def search(self, query: str, k: int = 8, mode: str = "hybrid") -> list[Hit]:
        ranks: list[list[int]] = []
        if mode in ("hybrid", "keyword"):
            terms = [w for w in re.findall(r"\w+", query.lower()) if w not in STOP]
            if terms:
                match = " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))
                with self.lock:
                    ranks.append([r[0] for r in self.db.execute(
                        "SELECT rowid FROM f WHERE f MATCH ? ORDER BY bm25(f, 3.0, 2.0, 1.0) LIMIT 60", (match,))])
        if mode in ("hybrid", "meaning") and self.embed and self.mat is not None:
            try:
                q = self.embed([QUERY_PREFIX + query])[0]
                with self.lock:
                    if self.mat is not None:
                        order = np.argsort(-(self.mat @ q))[:60]
                        ranks.append([self.ids[i] for i in order])
            except (httpx.HTTPError, KeyError, ValueError):
                pass
        score: dict[int, float] = {}
        for lst in ranks:
            for pos, i in enumerate(lst):
                score[i] = score.get(i, 0.0) + 1 / (RRF_K + pos + 1)
        hits, per_file = [], {}
        with self.lock:
            for i in sorted(score, key=lambda i: (-score[i], i)):
                row = self.db.execute("SELECT source, path, heading, text, day FROM p WHERE id=?", (i,)).fetchone()
                if not row or per_file.get(row[:2], 0) >= PER_FILE:
                    continue
                per_file[row[:2]] = per_file.get(row[:2], 0) + 1
                hits.append(Hit(Passage(row[0], self.tier, *row[1:]), score[i]))
                if len(hits) == k:
                    break
        return hits
