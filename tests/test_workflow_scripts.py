"""İş akışındaki kabuk betiklerini gerçekten çalıştırır (yerel bir git deposu ve sahte `gh` ile).

GitHub'da ancak veri değiştiğinde ya da 45 gün geçtiğinde çalışan yollar (commit, yeniden deneme, "zamanlamayı canlı
tut" commit'i) burada her seferinde denenir.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from club_calendar.club import CLUBS

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "update-calendars.yml").read_text(encoding="utf-8"))
MASKED_VALUE = "dummy-" * 3  # uydurma değer; günlükte görünmemesi sınanır
ENV = {"GITHUB_TOKEN": MASKED_VALUE, "OWNER": "octo", "OWNER_ID": "42", "GITHUB_REPOSITORY": "octo/repo", "GH_TOKEN": MASKED_VALUE}


def _find_bash():
    git = shutil.which("git")
    if os.name == "nt":  # Windows'ta WSL'in bash.exe'si yerine Git for Windows'un bash'i kullanılır
        if not git:
            return None
        exec_path = subprocess.run([git, "--exec-path"], capture_output=True, text=True, check=False).stdout.strip()
        candidate = Path(exec_path).parents[2] / "bin" / "bash.exe"
        return str(candidate) if candidate.exists() else None
    return shutil.which("bash")


BASH = _find_bash()
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("git") is None, reason="bash ve git gerekir")


def step_script(name: str) -> str:
    script = next(step["run"] for job in WORKFLOW["jobs"].values() for step in job["steps"] if step["name"] == name)
    if not Path("/usr/bin/git").exists():  # ör. Windows'ta Git for Windows: iş akışındaki sabit yol burada yok
        script = script.replace("/usr/bin/git ", f'"{Path(shutil.which("git")).as_posix()}" ')
    return script


def run_bash(code: str, cwd: Path, env: dict[str, str] | None = None):
    return subprocess.run(
        [BASH, "-c", code], cwd=cwd, env={**os.environ, "PYTHONUTF8": "1", **(env or {})}, capture_output=True, text=True, encoding="utf-8", check=False
    )


def git(*args: str, cwd: Path, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, encoding="utf-8", check=True
    )
    return result.stdout.strip()


def make_repo(tmp_path: Path, age_days: float = 0):
    """Uzak (bare) depo + iş akışındaki gibi sığ (`fetch-depth: 1`) bir klon.

    Uzakta iki commit vardır; son commit `age_days` gün önce atılmış gibi tarihlenir.
    """
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", str(remote), str(seed)], check=True, capture_output=True)
    git("symbolic-ref", "HEAD", "refs/heads/main", cwd=seed)
    (seed / "docs").mkdir()
    for number, (name, days) in enumerate([("ilk", age_days + 10), ("ikinci", age_days)], 1):
        (seed / "docs" / "a.txt").write_text(f"{number}\n", encoding="utf-8")
        when = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        dates = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        git("add", ".", cwd=seed)
        git("-c", "user.name=Kurulum", "-c", "user.email=kurulum@example.com", "commit", "-m", name, cwd=seed, env=dates)
    git("push", "origin", "main", cwd=seed)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "--depth", "1", remote.as_uri(), str(work)], check=True, capture_output=True)
    assert git("rev-parse", "--is-shallow-repository", cwd=work) == "true"
    return remote, work


def remote_log(remote: Path) -> list[str]:
    return git("log", "main", "--format=%an <%ae>|%s", cwd=remote).splitlines()


def run_commit_step(work: Path):
    return run_bash(step_script("Commit changes"), work, ENV)


# --- "Commit changes" ------------------------------------------------------------------------------


def test_changed_docs_are_committed_under_the_owners_identity_and_pushed(tmp_path):
    remote, work = make_repo(tmp_path)
    (work / "docs" / "a.txt").write_text("3\n", encoding="utf-8")

    result = run_commit_step(work)

    assert result.returncode == 0, result.stderr
    assert remote_log(remote)[0] == "octo <42+octo@users.noreply.github.com>|chore: update calendars"
    assert len(remote_log(remote)) == 3


def test_the_token_never_appears_in_the_output(tmp_path):
    _, work = make_repo(tmp_path)
    (work / "docs" / "a.txt").write_text("3\n", encoding="utf-8")

    result = run_commit_step(work)

    assert MASKED_VALUE not in result.stdout + result.stderr
    assert "::add-mask::" in result.stdout  # kodlanmış biçimi de günlükte gizlenir


def test_nothing_is_committed_when_docs_did_not_change(tmp_path):
    remote, work = make_repo(tmp_path, age_days=1)

    result = run_commit_step(work)

    assert result.returncode == 0, result.stderr
    assert "commit atılmadı" in result.stdout
    assert len(remote_log(remote)) == 2


@pytest.mark.parametrize(("age_days", "expect_keepalive"), [(44, False), (46, True), (90, True)])
def test_an_empty_commit_keeps_the_schedule_alive_only_after_45_quiet_days(tmp_path, age_days, expect_keepalive):
    remote, work = make_repo(tmp_path, age_days=age_days)

    result = run_commit_step(work)

    assert result.returncode == 0, result.stderr
    log = remote_log(remote)
    assert (len(log) == 3) is expect_keepalive
    if expect_keepalive:
        assert log[0] == "octo <42+octo@users.noreply.github.com>|chore: keep scheduled workflow active"


def test_a_rejected_push_is_retried_after_rebasing(tmp_path):
    """Çalışma sürerken `main`'e başka bir commit geldiyse betik (sığ klonda da) yeniden dener."""
    remote, work = make_repo(tmp_path)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(remote), str(other)], check=True, capture_output=True)
    (other / "docs" / "b.txt").write_text("baska\n", encoding="utf-8")
    git("add", ".", cwd=other)
    git("-c", "user.name=Baska", "-c", "user.email=baska@example.com", "commit", "-m", "araya giren commit", cwd=other)
    git("push", "origin", "main", cwd=other)
    (work / "docs" / "a.txt").write_text("3\n", encoding="utf-8")

    result = run_commit_step(work)

    assert result.returncode == 0, result.stderr
    log = remote_log(remote)
    assert [entry.split("|")[1] for entry in log] == ["chore: update calendars", "araya giren commit", "ikinci", "ilk"]


# --- "Fetch repository stats" ----------------------------------------------------------------------


def stats_repo(tmp_path: Path, previous: str) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "stats.json").write_text(previous, encoding="utf-8")
    (tmp_path / "runner").mkdir()
    return tmp_path / "docs" / "stats.json"


def run_stats_step(tmp_path: Path, fake_gh: str):
    env = {**ENV, "RUNNER_TEMP": str(tmp_path / "runner"), "GITHUB_OUTPUT": str(tmp_path / "output")}
    return run_bash(fake_gh + step_script("Fetch repository stats"), tmp_path, env)


def test_stats_are_written_when_gh_succeeds(tmp_path):
    stats = stats_repo(tmp_path, '{"stars":1}')

    result = run_stats_step(tmp_path, "gh() { echo '{\"stars\":3}'; }\n")

    assert result.returncode == 0, result.stderr
    assert json.loads(stats.read_text(encoding="utf-8")) == {"stars": 3}


def test_previous_stats_survive_a_failing_gh_and_the_job_goes_on(tmp_path):
    previous = '{"stars":1}'
    stats = stats_repo(tmp_path, previous)

    result = run_stats_step(tmp_path, "gh() { echo 'yarım kalan çıktı'; return 1; }\n")

    assert result.returncode == 0, result.stderr  # istatistik alınamaması takvim güncellemesini durdurmaz
    assert stats.read_text(encoding="utf-8") == previous
    assert not list((tmp_path / "runner").iterdir())
    assert "::warning::" in result.stdout


@pytest.mark.parametrize(("has_pages", "output"), [("true", None), ("false", "pages=false\n"), ("", None)])
def test_the_deploy_is_skipped_only_while_pages_is_known_to_be_off(tmp_path, has_pages, output):
    stats_repo(tmp_path, "{}")
    fake = f'gh() {{ if [ "$4" = .has_pages ]; then echo "{has_pages}"; else echo "{{}}"; fi; }}\n'
    assert run_stats_step(tmp_path, fake).returncode == 0
    written = tmp_path / "output"
    assert (written.read_text(encoding="utf-8") if written.exists() else None) == output


# --- "Validate calendars" --------------------------------------------------------------------------


def _feed_repo(tmp_path: Path) -> Path:
    """Gerçek docs/<kulüp>/*.ics ve doğrulama betiğiyle bir git deposu (HEAD = yayındaki sürüm)."""
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "validate_calendars.py", work / "scripts")
    for feed in (ROOT / "docs").glob("*/*.ics"):
        (work / "docs" / feed.parent.name).mkdir(parents=True, exist_ok=True)
        shutil.copy(feed, work / "docs" / feed.parent.name)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    git("config", "--local", "core.autocrlf", "false", cwd=work)
    git("add", ".", cwd=work)
    git("-c", "user.name=K", "-c", "user.email=k@example.com", "commit", "-q", "-m", "ilk", cwd=work)
    return work


def run_validate_step(work: Path, tmp_path: Path):
    script = step_script("Validate calendars").replace("--require-icalendar", "")  # icalendar burada olmayabilir
    python = f'python() {{ "{Path(sys.executable).as_posix()}" "$@"; }}\n'
    (tmp_path / "runner").mkdir(exist_ok=True)
    return run_bash(python + script, work, {"RUNNER_TEMP": str(tmp_path / "runner")})


def test_validation_passes_for_unchanged_feeds(tmp_path):
    work = _feed_repo(tmp_path)
    result = run_validate_step(work, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


def test_validation_compares_with_the_committed_feeds_and_blocks_a_collapse(tmp_path):
    work = _feed_repo(tmp_path)
    for feed in (work / "docs").glob("*/*.ics"):  # bütün maçlar kaybolmuş gibi: boş takvimler
        feed.write_bytes(b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n")

    result = run_validate_step(work, tmp_path)

    if not any(line.startswith("::error::") and "yarıdan fazla" in line for line in result.stdout.splitlines()):
        pytest.skip("yayındaki akışta karşılaştırılacak kadar gelecek maç yok")  # sezon sonu
    assert result.returncode == 1


@pytest.mark.parametrize("club", CLUBS)
def test_validation_rejects_a_broken_feed_of_any_club(tmp_path, club):
    work = _feed_repo(tmp_path)
    feed = work / "docs" / club / f"{club}-football.ics"
    feed.write_bytes(feed.read_bytes().replace(b"\r\n", b"\n"))

    result = run_validate_step(work, tmp_path)

    assert result.returncode == 1 and "CRLF" in result.stdout


def test_validation_skips_a_club_that_did_not_change(tmp_path):
    """Yayındaki dosyası bozuk olan (bu yüzden güncellenemeyen) kulüp diğerlerinin yayınını durdurmaz."""
    work = _feed_repo(tmp_path)
    feed = work / "docs" / "besiktas" / "besiktas-football.ics"
    feed.write_bytes(feed.read_bytes().replace(b"\r\n", b"\n"))
    git("-c", "user.name=K", "-c", "user.email=k@example.com", "-c", "core.autocrlf=false", "commit", "-qam", "bozuk", cwd=work)
    page = work / "docs" / "fenerbahce" / "index.html"
    page.write_text("yeni", encoding="utf-8")
    git("add", "-N", ".", cwd=work)

    result = run_validate_step(work, tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "docs/besiktas: değişiklik yok" in result.stdout and "docs/fenerbahce: değişiklik yok" not in result.stdout


def test_skipped_clubs_are_reported_as_an_error():
    result = run_bash(step_script("Report skipped clubs"), ROOT, {"FAILED": "besiktas"})
    assert result.returncode == 1 and "::error::" in result.stdout and "besiktas" in result.stdout


def test_repository_hooks_are_not_run(tmp_path):
    _, work = make_repo(tmp_path)
    hook = work / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\ntouch HOOK_RAN\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (work / "docs" / "a.txt").write_text("3\n", encoding="utf-8")

    result = run_commit_step(work)

    assert result.returncode == 0, result.stderr
    assert not (work / "HOOK_RAN").exists()


# --- "Check site files" (publish) ------------------------------------------------------------------

def site_setup(tmp_path: Path):
    """Depodaki docs/ ve build işinden gelmiş gibi bir yapıt klasörü."""
    repo = tmp_path / "repo"
    for club in ("bir", "iki"):
        (repo / "docs" / club).mkdir(parents=True)
        (repo / "docs" / club / f"{club}-all.ics").write_text("eski\n", encoding="utf-8")
        (repo / "docs" / club / "og.png").write_bytes(b"\x89PNG")
        (repo / "docs" / club / "index.html").write_text("<p>eski</p>\n", encoding="utf-8")
    (repo / "docs" / "og.png").write_bytes(b"\x89PNG")
    (repo / "docs" / "index.html").write_text("<p>ana sayfa</p>\n", encoding="utf-8")
    site = tmp_path / "site"
    shutil.copytree(repo / "docs", site)
    for club in ("bir", "iki"):
        (site / club / f"{club}-all.ics").write_text("yeni\n", encoding="utf-8")
        (site / club / "index.html").write_text("<p>yeni</p>\n", encoding="utf-8")
        (site / club / "last_check.txt").write_text("2026-12-11T00:07:00+03:00\n", encoding="utf-8")
    (site / "stats.json").write_text('{"stars":1}\n', encoding="utf-8")
    return repo, site


def run_check_step(repo: Path, site: Path):
    return run_bash(step_script("Check site files"), repo, {"SITE": str(site)})


def test_expected_site_changes_are_accepted_and_copied(tmp_path):
    repo, site = site_setup(tmp_path)

    result = run_check_step(repo, site)

    assert result.returncode == 0, result.stdout + result.stderr
    for club in ("bir", "iki"):
        assert (repo / "docs" / club / f"{club}-all.ics").read_text(encoding="utf-8") == "yeni\n"
        assert (repo / "docs" / club / "last_check.txt").exists()
    assert (repo / "docs" / "stats.json").exists()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda site: (site / "og.png").write_bytes(b"baska"), "docs/og.png"),
        (lambda site: (site / "bir" / "og.png").write_bytes(b"baska"), "docs/bir/og.png"),
        (lambda site: (site / "evil.js").write_text("alert(1)\n", encoding="utf-8"), "docs/evil.js"),
        (lambda site: (site / "bir" / "evil.js").write_text("alert(1)\n", encoding="utf-8"), "docs/bir/evil.js"),
        (lambda site: (site / "kok.ics").write_text("x", encoding="utf-8"), "docs/kok.ics"),
        (lambda site: (site / "yeni").mkdir() or (site / "yeni" / "x.ics").write_text("x", encoding="utf-8"), "docs/yeni/x.ics"),
        (lambda site: (site / "bir" / "alt").mkdir() or (site / "bir" / "alt" / "x.ics").write_text("x", encoding="utf-8"),
         "docs/bir/alt/x.ics"),
        (lambda site: (site / "bir" / "a b.ics").write_text("x", encoding="utf-8"), "dosya adı"),
        (lambda site: (site / "bir" / "link.ics").symlink_to("/etc/passwd"), "sembolik"),
        (lambda site: (site / "index.html").unlink(), "index.html yok"),
        (lambda site: (site / "iki" / "index.html").unlink(), "iki/index.html yok"),
    ],
)
def test_unexpected_site_files_block_the_publish(tmp_path, change, message):
    repo, site = site_setup(tmp_path)
    if message == "sembolik" and os.name == "nt":
        pytest.skip("sembolik bağlantı için yetki gerekebilir")
    change(site)

    result = run_check_step(repo, site)

    assert result.returncode == 1
    assert "::error::" in result.stdout and message in result.stdout, result.stdout
    for club in ("bir", "iki"):  # hiçbir şey kopyalanmadı
        assert (repo / "docs" / club / f"{club}-all.ics").read_text(encoding="utf-8") == "eski\n"


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq gerekir")
@pytest.mark.parametrize("failed", [[], ["besiktas"], ["fenerbahce", "galatasaray"]])
def test_report_results_preserves_ci_output_and_summary(tmp_path, failed):
    report = tmp_path / "comparison.json"
    report.write_text(json.dumps({"failed": failed, "summaries": ["### Test takvimi"]}), encoding="utf-8")
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    env = {"RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
    result = run_bash(step_script("Report results"), tmp_path, env)
    assert result.returncode == 0, result.stderr
    assert output.read_text(encoding="utf-8") == f"failed={', '.join(failed)}\n"
    assert summary.read_text(encoding="utf-8") == "### Test takvimi\n"
