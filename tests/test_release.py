import re
import tomllib
from pathlib import Path

import yaml

from club_calendar import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_consistent_release_version():
    with (ROOT / "pyproject.toml").open("rb") as file:
        version = tomllib.load(file)["project"]["version"]
    assert version == __version__
    assert re.fullmatch(r"[0-9]{4}\.(0[1-9]|[1-9][0-9])", version)
    assert f"## {version} " in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def test_manual_release_is_separate_and_least_privileged():
    workflow = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
    assert set(workflow.get("on", workflow.get(True))) == {"workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    verify = workflow["jobs"]["verify"]
    publish = workflow["jobs"]["publish"]
    assert verify["if"] == publish["if"] == "github.ref == 'refs/heads/main'"
    assert publish["needs"] == "verify"
    assert publish["permissions"] == {"contents": "write"}
    assert len(publish["steps"]) == 2
    assert "gh release create" in publish["steps"][1]["run"]
    assert "python" not in publish["steps"][1]["run"]
    assert "pip install" not in publish["steps"][1]["run"]
