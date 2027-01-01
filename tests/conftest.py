import pytest


@pytest.fixture(autouse=True)
def no_request_pause(monkeypatch):
    """Kaynak sitelere karşı kullanılan kibar bekleme testleri yavaşlatmasın."""
    monkeypatch.setattr("club_calendar.http.REQUEST_PAUSE_SECONDS", 0)


@pytest.fixture(autouse=True)
def isolate_runner_commands(monkeypatch):
    # Tests must not write to the real CI output or job summary.
    for variable in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "RUNNER_TEMP"):
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def runner_file(tmp_path, monkeypatch):
    def setup(variable):
        prefixes = {"GITHUB_OUTPUT": "set_output_", "GITHUB_STEP_SUMMARY": "step_summary_"}
        folder = tmp_path / "_runner_file_commands"
        folder.mkdir(exist_ok=True)
        target = folder / (prefixes[variable] + "12345678-1234-1234-1234-123456789abc")
        target.touch()
        monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
        monkeypatch.setenv(variable, str(target))
        return target

    return setup
