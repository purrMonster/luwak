"""GitHub reports a broken workflow only as a failed run, never on the pull request, so read them here."""
from pathlib import Path

import yaml


def test_workflows_are_valid_yaml():
    files = sorted((Path(__file__).parents[1] / ".github/workflows").glob("*.yml"))
    assert [f.name for f in files] == ["ci.yml", "release.yml"]
    for f in files:
        assert yaml.safe_load(f.read_text())["jobs"], f.name
