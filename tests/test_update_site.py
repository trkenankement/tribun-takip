"""scripts/update_site.py: üç kulüp birlikte güncellenir; sorunlu kulübün yayını değişmez, diğerleri yayınlanır."""

import hashlib
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from club_calendar.build import write_outputs
from club_calendar.club import CLUBS
from club_calendar.http import SourceError
from club_calendar.models import BASKETBALL, FOOTBALL, TURKEY_TZ, Match
from club_calendar.published import read_published_file
from scripts import update_site

ROOT = Path(__file__).resolve().parents[1]
TODAY = datetime.now(TURKEY_TZ).replace(hour=20, minute=0, second=0, microsecond=0)

# Aboneler etkinlikleri UID ile tanır. Bu özetler, kulüplerin ayrı depolardan yayınlandığı dönemdeki UID'lerdir.
UID_SAMPLES = json.loads((ROOT / "tests" / "fixtures" / "published_uids.json").read_text(encoding="utf-8"))


def matches(club, count=6):
    return [
        Match(
            source="tff" if sport == FOOTBALL else "tbf", source_id=str(number), sport=sport, competition="Test",
            round_label="", start=TODAY + timedelta(days=number + 1), home=club.name, away=f"Rakip {number}",
        )
        for sport in (FOOTBALL, BASKETBALL)
        for number in range(count)
    ]


@pytest.fixture
def docs(tmp_path):
    folder = tmp_path / "docs"
    for key, club in CLUBS.items():
        write_outputs(folder / key, matches(club), TODAY - timedelta(days=1), club)
        (folder / key / "og.png").write_bytes(b"gorsel")
    (folder / "stats.json").write_text('{"stars": 7}', encoding="utf-8")
    return folder


def contents(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}


def fake_run(changes=None, fail=()):
    def run(out, club, *, session, now, recent, stats_file, extras, summary_sink):
        summary_sink(f"### {club.name} takvimi\n")
        if club.key in fail:
            return 1
        write_outputs(out, (changes or {}).get(club.key) or matches(club), now, club, stats_file)
        return 0
    return run


def update(docs, **options):
    return update_site.update(docs, recent=True, require_icalendar=False, **options)


def test_every_club_and_the_home_page_are_written(docs, tmp_path, monkeypatch):
    monkeypatch.setattr(update_site, "run", fake_run({"galatasaray": matches(CLUBS["galatasaray"], 7)}))

    assert update(docs, report_path=tmp_path / "rapor.json") == 0

    home = (docs / "index.html").read_text(encoding="utf-8")
    assert all(home.count(f"{club.name} - Rakip") == 2 for club in CLUBS.values())  # kulüp başına sıradaki iki maç
    for key, club in CLUBS.items():
        page = (docs / key / "index.html").read_text(encoding="utf-8")
        assert f"<title>{club.name} Maç Takvimi</title>" in page and "<strong>7</strong> yıldız" in page
        assert not (docs / key / "stats.json").exists()
        assert (docs / key / "og.png").read_bytes() == b"gorsel"
        assert len(read_published_file(docs / key / f"{key}-all.ics", club)) == (14 if key == "galatasaray" else 12)
    report = json.loads((tmp_path / "rapor.json").read_text(encoding="utf-8"))
    assert report["problems"] == [] and report["clubs"]["galatasaray"]["all"]["added"] == 2
    assert len(report["summaries"]) == 3


def test_unchanged_fixtures_leave_the_feeds_byte_for_byte_the_same(docs, monkeypatch):
    before = {name: digest for name, digest in contents(docs).items() if name.endswith(".ics")}
    monkeypatch.setattr(update_site, "run", fake_run())
    assert update(docs) == 0
    assert {name: digest for name, digest in contents(docs).items() if name.endswith(".ics")} == before


LAST_CHECK = "2026-12-28T06:07:00+03:00"


@pytest.fixture
def live_site(monkeypatch):
    """Yayındaki sitenin last_check.txt dosyaları; istenen adresleri döndürür."""
    requested = []
    monkeypatch.setattr(update_site, "get_html", lambda session, url: requested.append(url) or LAST_CHECK + "\n")
    return requested


def club_files(folder, key):
    return {name: digest for name, digest in contents(folder / key).items() if name != "last_check.txt"}


@pytest.mark.parametrize("failing", CLUBS)
@pytest.mark.parametrize("crash", [False, True])
def test_a_problem_with_one_club_does_not_stop_the_others(docs, tmp_path, monkeypatch, capsys, live_site, failing, crash):
    before = {key: club_files(docs, key) for key in CLUBS}
    changes = {key: matches(club, 7) for key, club in CLUBS.items()}
    run = fake_run(changes, fail=(failing,))

    def run_or_crash(out, club, **options):
        if crash and club.key == failing:
            (out / f"{club.key}-all.ics").write_text("yarım", encoding="utf-8")
            raise RuntimeError("beklenmedik")
        return run(out, club, **options)

    monkeypatch.setattr(update_site, "run", run_or_crash)

    assert update(docs, report_path=tmp_path / "rapor.json") == 0

    assert club_files(docs, failing) == before[failing]
    for key, club in CLUBS.items():
        assert len(read_published_file(docs / key / f"{key}-all.ics", club)) == (12 if key == failing else 14)
    # Sayfa, güncellenemeyen kulüp için gerçek son kontrol zamanını göstermeye devam eder.
    assert live_site == [f"{CLUBS[failing].pages_url}last_check.txt"]
    assert (docs / failing / "last_check.txt").read_text(encoding="utf-8").strip() == LAST_CHECK
    report = json.loads((tmp_path / "rapor.json").read_text(encoding="utf-8"))
    problem = "beklenmeyen hata: RuntimeError: beklenmedik" if crash else "takvim üretilemedi"
    assert report["problems"] == [f"{failing}: {problem}"] and report["failed"] == [failing]
    assert len(report["summaries"]) == (2 if crash else 3)
    assert f"{CLUBS[failing].name} güncellenmedi" in capsys.readouterr().out


def test_nothing_changes_when_every_club_fails(docs, monkeypatch, capsys, live_site):
    before = contents(docs)
    monkeypatch.setattr(update_site, "run", fake_run(fail=tuple(CLUBS)))
    assert update(docs) == 1
    assert contents(docs) == before and not live_site
    assert "son sağlam sürümü korunuyor" in capsys.readouterr().out


def test_an_unreadable_live_check_time_does_not_stop_the_update(docs, monkeypatch, capsys):
    def unavailable(session, url):
        raise SourceError("site yayında değil")
    monkeypatch.setattr(update_site, "get_html", unavailable)
    monkeypatch.setattr(update_site, "run", fake_run(fail=("besiktas",)))
    assert update(docs) == 0
    monkeypatch.setattr(update_site, "get_html", lambda *a: "<!doctype html>")
    assert update(docs) == 0
    assert capsys.readouterr().out.count("son kontrol zamanı okunamadı") == 2


def test_a_vanished_upcoming_match_is_reported_and_the_club_is_still_published(docs, monkeypatch, live_site, capsys):
    """Ertelenip tarihi silinen tek bir maç, takvimin geri kalanını bekletmez."""
    club = CLUBS["fenerbahce"]
    monkeypatch.setattr(update_site, "run", fake_run({"fenerbahce": matches(club)[:-1]}))
    assert update(docs) == 0
    assert len(read_published_file(docs / "fenerbahce" / "fenerbahce-all.ics", club)) == 11 and not live_site
    assert "takvimden çıkarıldı: Fenerbahçe - Rakip 5" in capsys.readouterr().out


def test_losing_most_upcoming_matches_still_stops_the_club(docs, monkeypatch, live_site):
    before = club_files(docs, "fenerbahce")
    monkeypatch.setattr(update_site, "run", fake_run({"fenerbahce": matches(CLUBS["fenerbahce"], count=2)}))
    assert update(docs) == 0
    assert club_files(docs, "fenerbahce") == before and len(live_site) == 1


def test_a_mistake_in_the_extra_matches_file_changes_nothing(docs, tmp_path, monkeypatch, capsys):
    before = contents(docs)
    broken = tmp_path / "ek-maclar.json"
    broken.write_text("[{]", encoding="utf-8")
    monkeypatch.setattr(update_site, "EXTRA_MATCHES", broken)
    monkeypatch.setattr(update_site, "run", fake_run())
    assert update(docs) == 1
    assert contents(docs) == before and "ek-maclar.json okunamadı" in capsys.readouterr().out


def test_a_damaged_published_feed_is_left_alone_and_the_home_page_is_still_written(docs, monkeypatch, live_site):
    feed = docs / "besiktas" / "besiktas-all.ics"
    feed.write_bytes(feed.read_bytes()[:400])
    before = club_files(docs, "besiktas")
    monkeypatch.setattr(update_site, "run", fake_run())
    assert update(docs) == 0
    assert club_files(docs, "besiktas") == before
    home = (docs / "index.html").read_text(encoding="utf-8")
    assert "Beşiktaş - Rakip" not in home and "Fenerbahçe - Rakip" in home


@pytest.mark.parametrize("key", CLUBS)
def test_event_identities_from_the_separate_repositories_are_kept(tmp_path, key):
    """Eski abonelerin gördüğü UID alanı ve dosya adları değişmez; aynı maç aynı UID ile yazılır."""
    club = CLUBS[key]
    assert club.uid_domain == f"{key}-calendar"
    source = tmp_path / f"{key}-all.ics"
    shutil.copy(ROOT / "docs" / key / source.name, source)
    published = read_published_file(source, club)
    write_outputs(tmp_path / "yeni", published, TODAY, club)
    rewritten = {f"{m.uid}@{club.uid_domain}" for m in read_published_file(tmp_path / "yeni" / source.name, club)}
    assert rewritten == {f"{m.uid}@{club.uid_domain}" for m in published}
    for sample in UID_SAMPLES[key]:
        match = Match(
            source=sample["source"], source_id=sample["source_id"], sport=sample["sport"], competition=sample["competition"],
            round_label="", start=TODAY, home=club.name, away="Rakip",
        )
        assert f"{match.uid}@{club.uid_domain}" == sample["uid"]
