"""Elle eklenen maçlar (ek-maclar.json)."""

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest

from club_calendar import build, extras
from club_calendar.club import CLUBS
from club_calendar.models import BASKETBALL, FOOTBALL, TURKEY_TZ, Match
from club_calendar.providers import Provider

NOW = datetime(2026, 12, 30, 16, tzinfo=TURKEY_TZ)
SEMI_FINAL = {
    "kimlik": "super-kupa-2026-yari-final-2", "spor": "futbol", "kupa": "Süper Kupa", "tur": "Yarı Final",
    "tarih": "2027-01-05", "saat": "20:30", "ev_sahibi": "Trabzonspor", "deplasman": "Fenerbahçe",
    "yer": "Isonem Park, İzmir", "baglanti": "https://www.tff.org/default.aspx?pageID=267",
}
FENERBAHCE = CLUBS["fenerbahce"]
BASE = [
    Match("tff" if sport == FOOTBALL else "tbf", f"{sport}{n}", sport, "Test Ligi", "", date(2027, 2, n + 1), "Fenerbahçe", f"Rakip {n}")
    for sport in (FOOTBALL, BASKETBALL) for n in range(6)
]


def load(tmp_path, *items):
    path = tmp_path / extras.FILENAME
    path.write_text(json.dumps(items), encoding="utf-8")
    return extras.load(path)


def test_the_file_in_the_repository_is_valid():
    assert isinstance(extras.load(Path(__file__).resolve().parents[1] / extras.FILENAME), list)


def test_an_extra_match_is_read_with_its_time_and_goes_only_to_its_teams(tmp_path):
    (match,) = matches = load(tmp_path, SEMI_FINAL)
    assert match.start == datetime(2027, 1, 5, 20, 30, tzinfo=TURKEY_TZ) and match.sport == FOOTBALL
    assert [key for key, club in CLUBS.items() if extras.for_club(matches, club, NOW.date())] == ["fenerbahce"]
    assert extras.for_club(matches, FENERBAHCE, date(2027, 7, 1)) == []  # geçen sezonun maçı
    assert not load(tmp_path, {**SEMI_FINAL, "saat": ""})[0].time_confirmed


@pytest.mark.parametrize(("change", "message"), [
    ({"tarih": "05.01.2027"}, "1. maç"), ({"saat": "25:00"}, "1. maç"), ({"spor": "voleybol"}, "spor"),
    ({"kimlik": "Süper Kupa"}, "kimlik"), ({"kupa": "Süper Lig"}, "kupa"), ({"deplasman": ""}, "eksik alan: deplasman"),
    ({"saaat": "20:30"}, "bilinmeyen alan: saaat"), ({"sonuc": "2 - 1"}, "sonuc"), ({"baglanti": "javascript:x"}, "baglanti"),
    ({"yer": 5}, "yer"),
])
def test_a_wrong_entry_is_explained(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        load(tmp_path, {**SEMI_FINAL, **change})


def test_an_id_is_used_once(tmp_path):
    with pytest.raises(ValueError, match="iki kez"):
        load(tmp_path, SEMI_FINAL, SEMI_FINAL)


def published_after(out, matches, extra, *, now=NOW):
    provider = Provider("kaynak", "kaynak", lambda *a: list(matches), owns=lambda m: m.source != "extra")
    assert build.run(out, FENERBAHCE, providers=[provider], session=object(), now=now, extras=extra) == 0
    return {m.uid: m for m in build.read_published_file(out / "fenerbahce-all.ics", FENERBAHCE)}


def test_a_source_that_lists_the_match_later_updates_the_same_event(tmp_path):
    extra = load(tmp_path, SEMI_FINAL)
    uid = extra[0].uid
    assert published_after(tmp_path, BASE, extra)[uid].away == "Fenerbahçe"

    # TFF tablosu saat vermez, stadı kısaltır; sonucu verir.
    listed = Match("tff", "987", FOOTBALL, "Süper Kupa", "", date(2027, 1, 5), "Trabzonspor", "Fenerbahçe",
                   venue="Isonem Park", result="1-2")
    result = published_after(tmp_path, [*BASE, listed], extra, now=datetime(2027, 1, 6, 12, tzinfo=TURKEY_TZ))
    assert len(result) == len(BASE) + 1
    assert (result[uid].result, result[uid].start, result[uid].venue) == ("1-2", extra[0].start, "Isonem Park, İzmir")

    # Aynı takımların lig maçı ya da başka bir tarihteki kupa maçı ayrı kalır.
    for other in (replace(listed, competition="Trendyol Süper Lig"), replace(listed, start=date(2027, 1, 12))):
        assert extras.adopt([other], extra) == [other]


def test_a_match_removed_from_the_file_leaves_the_calendar(tmp_path):
    extra = load(tmp_path, SEMI_FINAL)
    published_after(tmp_path, BASE, extra)
    assert extra[0].uid not in published_after(tmp_path, BASE, [])
