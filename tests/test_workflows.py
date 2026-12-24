"""GitHub reports a broken workflow only as a failed run, never on the pull request, so read them here."""
import os
import tomllib
from pathlib import Path

import yaml

from luwak import __version__


def test_workflows_are_valid_yaml():
    files = sorted((Path(__file__).parents[1] / ".github/workflows").glob("*.yml"))
    assert [f.name for f in files] == ["ci.yml", "release.yml"]
    for f in files:
        assert yaml.safe_load(f.read_text())["jobs"], f.name


def test_a_release_tag_names_the_version_in_the_code():
    """The release runs these tests first, so a tag made before the merge publishes nothing."""
    root = Path(__file__).parents[1]
    assert tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"] == __version__
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        assert os.environ["GITHUB_REF_NAME"] == f"v{__version__}"
