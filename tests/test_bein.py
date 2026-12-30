import copy
import json
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from helpers import BESIKTAS

from club_calendar import build, ics
from club_calendar.http import SourceError
from club_calendar.models import BASKETBALL, FOOTBALL, TURKEY_TZ, Match
from club_calendar.providers import bein, tbf
from club_calendar.providers._league_history import by_week, league_history
from club_calendar.published import read_published

DAY = date(2026, 11, 30)
KICKOFF = datetime(2026, 11, 30, 21, tzinfo=TURKEY_TZ)
MATCH = Match(
    "tff", "1234", FOOTBALL, "Trendyol Süper Lig", "13. Hafta",
    DAY, "Beşiktaş", "Galatasaray",
)
ROWS = [
    {
        "homeTeam": {"name": "Beşiktaş"},
        "awayTeam": {"name": "Galatasaray"},
        "round": 13,
        "matchDate": "2026-11-30T18:00:00",
        "liteMatchStatus": "preMatch",
        "venue": "Tüpraş Stadyumu",
    },
    {
        "homeTeam": {"name": "Kocaelispor"},
        "awayTeam": {"name": "Samsunspor"},
        "round": 13,
        "matchDate": "2026-11-29T16:00:00",
    },
]


def published(matches):
    """Yayınlanan takvim dosyasından geri okunan maçlar."""
    return read_published(ics.render_calendar(matches, "Futbol", "Test", BESIKTAS, stamp=KICKOFF), BESIKTAS)


def test_fallback_updates_confirmed_kickoff_without_changing_published_uid():
    old = league_history(published([MATCH]), DAY)[13]
    updated = bein._updated_match(old, ROWS, 13, BESIKTAS)

    assert updated.start == KICKOFF
    assert updated.uid == MATCH.uid
    assert updated.source == "bein"
    assert updated.venue == "Tüpraş Stadyumu"


def test_league_history_holds_only_this_seasons_league_weeks():
    others = [
        replace(MATCH, source_id="2", competition="Ziraat Türkiye Kupası", round_label="2. Tur"),
        replace(MATCH, source_id="3", sport=BASKETBALL, round_label="14. Hafta"),
        replace(MATCH, source_id="4", round_label="15. Hafta", start=date(2026, 5, 1)),
    ]
    assert league_history(published([MATCH, *others]), DAY).keys() == {13}
    with pytest.raises(SourceError, match="iki kez"):
        by_week([MATCH, replace(MATCH, source_id="5")])


def test_fallback_keeps_provisional_fixture_all_day():
    rows = copy.deepcopy(ROWS)
    rows[1]["matchDate"] = rows[0]["matchDate"]
    assert bein._updated_match(MATCH, rows, 13, BESIKTAS) == MATCH


def test_fallback_rejects_a_different_opponent():
    rows = copy.deepcopy(ROWS)
    rows[0]["awayTeam"]["name"] = "Trabzonspor"
    with pytest.raises(SourceError, match="eşleşmesi"):
        bein._updated_match(MATCH, rows, 13, BESIKTAS)


def test_fallback_updates_a_final_score():
    rows = copy.deepcopy(ROWS)
    rows[0].update(liteMatchStatus="matchEnded", score={"homeScore": 0, "awayScore": 2})

    updated = bein._updated_match(MATCH, rows, 13, BESIKTAS)
    assert updated.start == KICKOFF
    assert updated.result == "0-2"


@pytest.mark.parametrize("recent, expected", [(True, [13]), (False, list(range(1, 35)))])
def test_backup_refresh_uses_the_same_scope_and_keeps_all_events(monkeypatch, recent, expected):
    history = {
        week: replace(MATCH, source_id=str(week), round_label=f"{week}. Hafta", start=date(2027, 3, 1))
        for week in range(1, 35)
    }
    history[13] = replace(history[13], start=DAY)
    metadata = {"activeOrganization": {"id": 18}, "activeSeason": {"name": "2026/2027", "id": 3974},
                "rounds": [{"round": week} for week in history]}
    payload = json.dumps({"props": {"pageProps": {"orgData": metadata}}})
    monkeypatch.setattr(bein, "get_html", lambda *a, **kw: f'<script id="__NEXT_DATA__" type="application/json">{payload}</script>')
    requested = []

    def fixture(*args, r, **kwargs):
        requested.append(r)
        rows = copy.deepcopy(ROWS)
        rows[0]["round"] = r
        if r != 13:
            rows[0]["matchDate"] = rows[1]["matchDate"]
        return {"Data": rows + [rows[1]] * 7}

    monkeypatch.setattr(bein, "get_json", fixture)
    matches = bein.fetch_super_lig(object(), DAY, BESIKTAS, published(history.values()), recent=recent)

    assert requested == expected
    assert {match.uid for match in matches} == {match.uid for match in history.values()}
    assert next(match for match in matches if match.round_label == "13. Hafta").start == KICKOFF


# --- Basketbol Süper Ligi ------------------------------------------------------------------------

BASKET_DAY = date(2026, 12, 29)
LEAGUE = "Türkiye Sigorta Basketbol Süper Ligi"


def basket(week, start, home, away, **fields):
    return Match("tbf", str(9000 + week), BASKETBALL, LEAGUE, f"{week}. Hafta", start, home, away, **fields)


# beIN SPORTS yanıtlarından kısaltılmış gerçek örnekler (saatler UTC).
BASKET_WEEKS = {
    13: [
        ("Bursaspor ", "Aliağa Petkim Spor ", "2026-12-28T16:00:00", (84, 81)),
        ("Karşıyaka", "TOFAŞ", "2026-12-27T12:30:00", (65, 77)),
        ("Beşiktaş Fuzul", "Biotekno Körfez Basket", "2026-12-26T15:00:00", (101, 87)),
        ("Galatasaray MCT Technic", "Türk Telekom", "2026-12-26T12:30:00", (87, 75)),
    ],
    14: [
        ("Trabzonspor", "Glint Çayırova Belediyesi", "2027-01-03T15:00:00", None),
        ("Aliağa Petkim Spor ", "Beşiktaş Fuzul", "2027-01-03T10:00:00", None),
        ("Fenerbahçe Tarfin", "Galatasaray MCT Technic", "2027-01-02T12:30:00", None),
    ],
    17: [  # programı açıklanmamış hafta: maçlar iki güne dağılmış ama hepsi aynı yer tutucu saatte
        ("Trabzonspor", "Beşiktaş Fuzul", "2027-01-22T15:00:00", None),
        ("Karşıyaka", "TOFAŞ", "2027-01-22T15:00:00", None),
        *[("Bahçeşehir Koleji", "Türk Telekom", "2027-01-23T15:00:00", None)] * 6,
    ],
}
PUBLISHED = [
    basket(12, datetime(2026, 12, 12, 18, tzinfo=TURKEY_TZ), "Beşiktaş", "Tofaş", result="90-80"),
    basket(13, date(2026, 12, 26), "Beşiktaş", "Biotekno Körfez Basket", venue="Akatlar, İstanbul"),
    basket(14, datetime(2027, 1, 2, 15, tzinfo=TURKEY_TZ), "Aliağa Petkimspor", "Beşiktaş"),
    basket(17, date(2027, 1, 24), "Trabzonspor", "Beşiktaş"),
    basket(30, date(2027, 5, 9), "Beşiktaş", "Türk Telekom"),
]


def basket_rows(week):
    rows = [
        {"homeTeam": {"name": home}, "awayTeam": {"name": away}, "round": week, "matchDate": when, "venue": "",
         "liteMatchStatus": "matchEnded" if score else "preMatch",
         "score": {"homeScore": score[0], "awayScore": score[1]} if score else {}}
        for home, away, when, score in BASKET_WEEKS[week]
    ]
    return rows + [
        {"homeTeam": {"name": "Karşıyaka"}, "awayTeam": {"name": "TOFAŞ"}, "round": week,
         "matchDate": f"2026-12-01T{hour}:45:00", "liteMatchStatus": "preMatch", "score": {}}
        for hour in range(10, 18 - len(rows))
    ]


@pytest.fixture
def basket_source(monkeypatch):
    """beIN SPORTS'un basketbol fikstür sayfası ve hafta sorguları; istenen haftaları döndürür."""
    metadata = {"activeOrganization": {"id": 393}, "activeSeason": {"name": "2026/2027", "id": 3986},
                "rounds": [{"round": week} for week in range(1, 31)]}
    payload = json.dumps({"props": {"pageProps": {"orgData": metadata}}})
    page = f'<script id="__NEXT_DATA__" type="application/json">{payload}</script>'
    requested = []

    def fixture(session, url, **params):
        assert (params["o"], params["s"]) == (393, 3986)
        requested.append(params["r"])
        return {"Data": basket_rows(params["r"])}

    monkeypatch.setattr(bein, "get_html", lambda *a, **kw: page)
    monkeypatch.setattr(bein, "get_json", fixture)
    return requested


def test_basketball_backup_updates_times_and_results_but_keeps_identity_and_venue(basket_source):
    matches = bein.fetch_basketball_league(object(), BASKET_DAY, BESIKTAS, PUBLISHED, recent=True)

    assert basket_source == [13, 14]  # 17. hafta 21 günden uzakta, 12. haftanın sonucu zaten var
    assert [m.uid for m in matches] == [m.uid for m in PUBLISHED]
    played, coming = matches[1], matches[2]
    assert (played.result, played.start) == ("101-87", datetime(2026, 12, 26, 18, tzinfo=TURKEY_TZ))
    assert played.venue == "Akatlar, İstanbul" and played.source == "bein"
    assert coming.start == datetime(2027, 1, 3, 13, tzinfo=TURKEY_TZ) and coming.home == "Aliağa Petkimspor"
    assert matches[0] == PUBLISHED[0] and matches[3:] == PUBLISHED[3:]


def test_basketball_backup_catches_up_on_old_games_without_a_result(basket_source):
    late = date(2027, 1, 12)
    bein.fetch_basketball_league(object(), late, BESIKTAS, PUBLISHED[:2], recent=True)
    assert basket_source == [13]


def test_an_unscheduled_basketball_round_keeps_its_published_day():
    old = PUBLISHED[3]
    assert bein._updated_basketball_match(old, basket_rows(17), 17, BESIKTAS) == old


def test_a_finished_basketball_game_is_not_rewritten():
    old = replace(PUBLISHED[1], result="101-88")
    assert bein._updated_basketball_match(old, basket_rows(13), 13, BESIKTAS) == old


@pytest.mark.parametrize("change", [{"away": "Trabzonspor"}, {"home": "Biotekno Körfez Basket", "away": "Beşiktaş"}])
def test_a_basketball_game_that_does_not_match_stays_as_published(basket_source, capsys, monkeypatch, change):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    before = [replace(PUBLISHED[1], **change), PUBLISHED[2]]
    matches = bein.fetch_basketball_league(object(), BASKET_DAY, BESIKTAS, before, recent=True)
    assert matches[0] == before[0] and matches[1].source == "bein"
    assert "son yayınlanan haliyle kalıyor" in capsys.readouterr().out


def test_basketball_backup_needs_at_least_one_matching_game(basket_source):
    with pytest.raises(SourceError, match="hiçbiri"):
        bein.fetch_basketball_league(object(), BASKET_DAY, BESIKTAS, [replace(PUBLISHED[1], away="Trabzonspor")], recent=True)


@pytest.mark.parametrize("old, new, same", [
    ("Bursaspor Basketbol", "Bursaspor", True), ("Tofaş", "TOFAŞ", True), ("Çayırova Belediyesi", "Glint Çayırova Belediyesi", True),
    ("Yukatel Denizli Basket", "Biotekno Körfez Basket", False), ("Esenler Erokspor", "Trabzonspor", False),
])
def test_opponents_are_compared_without_sponsor_names(old, new, same):
    assert bein._same_opponent(old, new) is same


def test_matches_updated_from_the_backup_still_belong_to_the_basketball_league():
    match = replace(PUBLISHED[0], source="bein")
    assert tbf.is_league(match) and not tbf.is_cup(match)
    assert not tbf.is_league(replace(MATCH, source="bein"))


def test_a_blocked_federation_site_is_replaced_by_the_broadcaster(tmp_path, monkeypatch, capsys, basket_source):
    """TBF okunamayınca maçlar aynı kimlikle güncellenir; kupalar için sayfada "yenilenemiyor" yazar ve tarih korunur."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    football = [replace(MATCH, source_id=str(n), round_label=f"{n}. Hafta", start=date(2027, 2, n)) for n in range(1, 7)]
    now = datetime(2026, 12, 29, 12, tzinfo=TURKEY_TZ)
    build.write_outputs(tmp_path, football + PUBLISHED, now, BESIKTAS, stale=["Basketbol Süper Ligi"])
    assert 'data-stale="Basketbol Süper Ligi" data-since="2026-12-29"' in (tmp_path / "index.html").read_text(encoding="utf-8")

    def providers(club):
        def blocked(*args, **kwargs):
            raise SourceError("403 Client Error")
        own = {p.id: p for p in build_providers(club)}
        return (
            build.Provider("futbol", "futbol", lambda *a: football),
            replace(own["tbf-bsl"], fetch=blocked), replace(own["tbf-kupalar"], fetch=blocked),
        )

    build_providers = build.providers_for
    monkeypatch.setattr(build, "providers_for", providers)
    for day in (30, 31):
        assert build.run(tmp_path, BESIKTAS, session=object(), now=now.replace(day=day), recent=True) == 0
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'data-stale="Basketbol kupaları" data-since="2026-12-30"' in page
    assert 'data-stale="Basketbol Süper Ligi"' not in page
    result = {m.uid: m for m in build.read_published_file(tmp_path / "besiktas-all.ics", BESIKTAS)}
    assert result[PUBLISHED[1].uid].result == "101-87"
    assert "beIN SPORTS · Basketbol Süper Ligi" in capsys.readouterr().out

    # Yedek de okunamazsa maçlar olduğu gibi kalır, sayfaya lig de yazılır.
    def unavailable(*args, **kwargs):
        raise SourceError("beIN SPORTS yanıt vermedi")

    before = (tmp_path / "besiktas-all.ics").read_bytes()
    monkeypatch.setattr(build, "fetch_backup_basketball_league", unavailable)
    assert build.run(tmp_path, BESIKTAS, session=object(), now=now.replace(day=31, hour=18), recent=True) == 0
    assert (tmp_path / "besiktas-all.ics").read_bytes() == before
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'data-stale="Basketbol Süper Ligi" data-since="2026-12-31"' in page


# --- Yeni sezon ------------------------------------------------------------------------------------

@pytest.fixture
def new_season(monkeypatch):
    """TBF'nin hiç okunamadığı bir sezonun beIN SPORTS fikstürü: ilk hafta programlı, kalanı yer tutucu saatte."""
    metadata = {"activeOrganization": {"id": 393}, "activeSeason": {"name": "2027/2028", "id": 4100},
                "rounds": [{"round": week} for week in range(1, 31)]}
    payload = json.dumps({"props": {"pageProps": {"orgData": metadata}}})

    def fixture(session, url, r, **params):
        day = (date(2027, 9, 25) + timedelta(weeks=r - 1)).isoformat()
        others = [("Karşıyaka", "TOFAŞ", f"{day}T{10 + n if r == 1 else 15}:00:00", None) for n in range(7)]
        games = [("Beşiktaş Fuzul", "Bursaspor ", f"{day}T{'17:30' if r == 1 else '15:00'}:00", None), *others]
        return {"Data": [
            {"homeTeam": {"name": home}, "awayTeam": {"name": away}, "round": r, "matchDate": when,
             "venue": "SİNAN ERDEM SPOR SALONU", "liteMatchStatus": "preMatch", "score": {}}
            for home, away, when, _ in games
        ]}

    monkeypatch.setattr(bein, "get_html", lambda *a, **kw: f'<script id="__NEXT_DATA__" type="application/json">{payload}</script>')
    monkeypatch.setattr(bein, "get_json", fixture)


def test_a_new_basketball_season_is_created_from_the_broadcaster(new_season):
    today = date(2027, 9, 1)
    matches = bein.fetch_basketball_league(object(), today, BESIKTAS, PUBLISHED, recent=True)
    assert len({m.uid for m in matches}) == 30 and all(tbf.is_league(m) for m in matches)
    first, second = matches[:2]
    assert (first.home, first.away) == ("Beşiktaş", "Bursaspor")
    assert first.start == datetime(2027, 9, 25, 20, 30, tzinfo=TURKEY_TZ)
    assert second.start == date(2027, 10, 2)  # saati belli olmayan hafta tüm gün görünür

    # Sonraki çalışmada aynı etkinlikler güncellenir.
    again = bein.fetch_basketball_league(object(), today, BESIKTAS, published(matches), recent=False)
    assert [m.uid for m in again] == [m.uid for m in matches]


def test_a_season_started_from_the_backup_keeps_its_events_when_the_federation_returns(new_season):
    today = date(2027, 9, 1)
    before = published(bein.fetch_basketball_league(object(), today, BESIKTAS, [], recent=True))
    fresh = [replace(m, source="tbf", source_id=str(n), calendar_uid="", info_url="") for n, m in enumerate(before)]
    kept = build.keep_league_identities(fresh, before, today)
    assert [m.uid for m in kept] == [m.uid for m in before] and {m.source for m in kept} == {"tbf"}
    assert build.shrink_problem(before, kept, today) is None
    # TBF'den gelmiş maçların kimliğine dokunulmaz.
    assert build.keep_league_identities(PUBLISHED, PUBLISHED, BASKET_DAY) == PUBLISHED


def test_last_seasons_basketball_stays_until_the_new_season_is_published():
    (league,) = [p for p in build.providers_for(BESIKTAS) if p.id == "tbf-bsl"]
    outcome = build.Outcome(league, [], "SourceError: 403")
    build.apply_published([outcome], PUBLISHED, date(2027, 7, 2))
    assert outcome.matches == PUBLISHED
    new = replace(PUBLISHED[0], source_id="n", start=date(2027, 9, 25))
    build.apply_published([outcome], [*PUBLISHED, new], date(2027, 9, 1))
    assert outcome.matches == [new]
    build.apply_published([outcome], PUBLISHED, date(2028, 7, 2))
    assert outcome.matches == []
