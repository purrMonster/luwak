"""Everything here runs offline: notes are made up, and the models are stand-ins that record what they were sent."""
import json
import stat
import sys

import numpy as np
import pytest

from luwak.brain import Brain
from luwak.config import PRIVATE, PUBLIC, Settings, Source

KEY = "test-key-that-is-long-enough"
OWNER = "owner@example.test"
CANARY = "marmalade-telescope-4471"      # appears only in the private notes


def fake_embed(texts):
    """Same words, same direction. Enough to test the plumbing, not search quality."""
    out = np.zeros((len(texts), 64), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in t.lower().split():
            out[i, sum(map(ord, w)) % 64] += 1
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-6)


@pytest.fixture
def notes_dirs(tmp_path):
    pub, priv = tmp_path / "pub", tmp_path / "vault"
    pub.mkdir(), priv.mkdir()
    (pub / "runbook.md").write_text("# Runbook\n\n## Backup\n\nThe backup runs nightly with restic on cellar.\n")
    (priv / "diary.md").write_text(f"# Diary\n\n## Backup plans\n\nThe backup password hint is {CANARY}.\n")
    (priv / "locked.md").write_text("---\nprivate: true\n---\n# Locked\n\nzebra-locked-note about the backup\n")
    return pub, priv


@pytest.fixture
def fake_claude(tmp_path):
    """A program called `claude` that writes down everything it was given, then answers from passage 1."""
    seen, prog = tmp_path / "claude-saw.jsonl", tmp_path / "claude"
    prog.write_text(f"""#!{sys.executable}
import json, os, sys
with open({str(seen)!r}, "a") as f:
    f.write(json.dumps({{"stdin": sys.stdin.read(), "argv": sys.argv, "env": dict(os.environ)}}) + "\\n")
print(json.dumps({{"result": "It runs nightly [1].", "is_error": False}}))
""")
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    return prog


@pytest.fixture
def claude_saw(tmp_path):
    file = tmp_path / "claude-saw.jsonl"
    return lambda: [json.loads(x) for x in file.read_text().splitlines()] if file.exists() else []


@pytest.fixture
def settings(tmp_path, notes_dirs, fake_claude):
    pub, priv = notes_dirs
    return Settings(data=tmp_path / "data", tz="Asia/Kolkata", api_key=KEY, owners=(OWNER,),
                    claude_bin=str(fake_claude), venice_key="venice-secret", venice_model="private-model",
                    sources=[Source("pub", PUBLIC, path=str(pub)), Source("vault", PRIVATE, path=str(priv))])


@pytest.fixture
def brain(settings):
    b = Brain(settings, embed=fake_embed)
    b.reindex()
    return b
