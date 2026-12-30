import json
from datetime import datetime

import pytest
from helpers import BESIKTAS

from club_calendar import build
from club_calendar.models import BASKETBALL, FOOTBALL, TURKEY_TZ, Match
from club_calendar.providers import Provider
from club_calendar.site import render_index
from club_calendar.stats import load_stars

NOW = datetime(2026, 9, 20, 15, 0, tzinfo=TURKEY_TZ)


def write(path, payload):
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    return path


@pytest.mark.parametrize("stars", [0, 3])
def test_a_valid_star_count_is_loaded(tmp_path, stars):
    assert load_stars(write(tmp_path / "stats.json", {"stars": stars})) == stars


def test_missing_file_means_no_count(tmp_path):
    assert load_stars(tmp_path / "stats.json") is None


@pytest.mark.parametrize(
    "payload",
    ["not json", "[]", "null", {}, *({"stars": value} for value in ("3", 3.5, True, -1, None, "<script>alert(1)</script>"))],
)
def test_anything_but_a_plain_non_negative_integer_is_rejected(tmp_path, payload):
    assert load_stars(write(tmp_path / "stats.json", payload)) is None


def test_page_shows_only_the_star_count_and_only_in_the_footer():
    page = render_index([], NOW, BESIKTAS, 3)
    footer = page[page.index("<footer>"):]
    assert "<span id=\"stats\"> · GitHub'da <strong>3</strong> yıldız</span>" in footer
    assert 'id="stats"' not in page[: page.index("<footer>")]  # ekranın üst kısmında sayı yok


def test_page_without_stats_shows_no_stats_line():
    assert 'id="stats"' not in render_index([], NOW, BESIKTAS)
    assert 'id="stats"' not in render_index([], NOW, BESIKTAS, 0)


def _matches(sport, count, source):
    return [
        Match(
            source=source,
            source_id=str(i),
            sport=sport,
            competition="Test",
            round_label="",
            start=datetime(2026, 10, 1 + i, 20, 0, tzinfo=TURKEY_TZ),
            home="Beşiktaş",
            away=f"Rakip {i}",
        )
        for i in range(count)
    ]


@pytest.mark.parametrize(("content", "line"), [({"stars": 7}, "<strong>7</strong> yıldız"), ("{bozuk", None)])
def test_build_shows_the_star_count_and_survives_a_broken_file(tmp_path, content, line):
    stats = write(tmp_path / "stats.json", content)
    providers = [
        Provider("f", "futbol", lambda session, today, club: _matches(FOOTBALL, 6, "tff")),
        Provider("b", "basketbol", lambda session, today, club: _matches(BASKETBALL, 6, "tbf")),
    ]

    assert build.run(tmp_path, BESIKTAS, providers=providers, session=object(), now=NOW, stats_file=stats) == 0

    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert line in page if line else 'id="stats"' not in page
