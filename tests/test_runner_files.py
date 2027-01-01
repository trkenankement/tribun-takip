import pytest

from club_calendar.runner_files import command_file


@pytest.mark.parametrize("variable", ["GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"])
def test_runner_command_files_are_optional(variable):
    assert command_file(variable) is None


@pytest.mark.parametrize("variable", ["GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"])
def test_runner_command_file_uses_runner_directory(variable, runner_file):
    expected = runner_file(variable).resolve()
    assert command_file(variable) == expected


def test_runner_command_requires_runner_context(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    with pytest.raises(ValueError, match="RUNNER_TEMP"):
        command_file("GITHUB_OUTPUT")
