"""beIN SPORTS (resmî yayıncı): TFF ya da TBF okunamazsa lig fikstürleri buradan güncellenir."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime

import requests
from bs4 import BeautifulSoup

from ..club import Club
from ..console import log, warn
from ..http import SourceError, get_html, get_json
from ..models import BASKETBALL, TURKEY_TZ, Match
from ..names import display_name, fold
from ..published import in_season, season_start
from . import tbf
from ._common import is_club_side
from ._league_history import by_week, league_history, recent_weeks, same_teams

FIXTURE_URL = "https://www.beinsports.com.tr/lig/super-lig/fikstur"
API_URL = "https://www.beinsports.com.tr/api/fixture"
ORG_ID = 18
BASKETBALL_FIXTURE_URL = "https://www.beinsports.com.tr/lig/basketbol-super-ligi/fikstur"
BASKETBALL_ORG_ID = 393


def _kickoff(row: dict) -> datetime:
    kickoff = datetime.fromisoformat(row["matchDate"])
    if kickoff.tzinfo is None:
        kickoff = kickoff.replace(tzinfo=UTC)  # beIN SPORTS tarihleri saat dilimi yazmadan UTC olarak verir
    return kickoff.astimezone(TURKEY_TZ)


def _result(row: dict, week: int) -> str:
    score = row["score"]
    home_score, away_score = score["homeScore"], score["awayScore"]
    if type(home_score) is not int or type(away_score) is not int or min(home_score, away_score) < 0:
        raise SourceError(f"beIN SPORTS: {week}. haftanın maç sonucu geçersiz")
    return f"{home_score}-{away_score}"


def _club_row(rows: list[dict], week: int, club: Club) -> dict:
    candidates = [
        row for row in rows
        if is_club_side(club, row["homeTeam"]["name"]) or is_club_side(club, row["awayTeam"]["name"])
    ]
    if len(candidates) != 1:
        raise SourceError(f"beIN SPORTS: {week}. haftada kulübün tek maçı bulunamadı")
    return candidates[0]


def _updated_match(old: Match, rows: list[dict], week: int, club: Club) -> Match:
    row = _club_row(rows, week, club)
    home = club.team_name(row["homeTeam"]["name"])
    away = club.team_name(row["awayTeam"]["name"])
    if row["round"] != week or not same_teams(old, home, away):
        raise SourceError(f"beIN SPORTS: {week}. haftanın eşleşmesi önceki takvimden farklı")

    kickoff = _kickoff(row)
    state = row["liteMatchStatus"]
    if state not in {"matchEnded", "preMatch"} or (old.result and state == "preMatch"):
        return old

    # Programı açıklanmamış haftada bütün maçlar aynı yer tutucu saatte görünür.
    scheduled = len({item["matchDate"] for item in rows}) > 1
    start = kickoff if state == "matchEnded" or scheduled else old.start
    if old.result and old.time_confirmed:
        # TFF maçın gerçekten başladığı saati yazar; beIN SPORTS planlanan saati göstermeye devam edebilir.
        start = old.start
    result = _result(row, week) if state == "matchEnded" else old.result
    venue = old.venue
    if start != old.start or result != old.result:
        venue = display_name(row["venue"]) or venue
        return replace(old, source="bein", start=start, result=result, venue=venue, info_url=FIXTURE_URL)
    return old


def _season_rounds(session: requests.Session, url: str, org_id: int, today: date) -> tuple[int, list[int]]:
    """Güncel sezonun beIN SPORTS kimliği ve bütün haftaları."""
    soup = BeautifulSoup(get_html(session, url, encoding="utf-8"), "html.parser")
    script = soup.find("script", id="__NEXT_DATA__", type="application/json")
    if script is None or script.string is None:
        raise SourceError("beIN SPORTS: fikstür bilgisi bulunamadı")
    fixture = json.loads(script.string)["props"]["pageProps"]["orgData"]
    season = fixture["activeSeason"]
    year = season_start(today).year
    if fixture["activeOrganization"]["id"] != org_id or season["name"] != f"{year}/{year + 1}":
        raise SourceError("beIN SPORTS: lig veya sezon doğrulanamadı")
    return season["id"], [item["round"] for item in fixture["rounds"]]


def _week_rows(session: requests.Session, org_id: int, season_id: int, week: int) -> list[dict]:
    rows = get_json(session, API_URL, a="l", o=org_id, s=season_id, r=week, st=0)["Data"]
    if not isinstance(rows, list) or not 8 <= len(rows) <= 12:
        raise SourceError(f"beIN SPORTS: {week}. haftanın fikstürü eksik veya geçersiz")
    return rows


def fetch_super_lig(
    session: requests.Session, today: date, club: Club, published: list[Match], *, recent: bool = False,
) -> list[Match]:
    try:
        history = league_history(published, today)
        season_id, rounds = _season_rounds(session, FIXTURE_URL, ORG_ID, today)
        if not 30 <= len(rounds) <= 50 or sorted(rounds) != list(range(1, len(rounds) + 1)):
            raise SourceError("beIN SPORTS: hafta listesi eksik veya geçersiz")
        if history.keys() != set(rounds):
            raise SourceError("Yedek fikstür için aynı sezonun eksiksiz yayımlanmış Süper Lig takvimi gerekli")
        selected = recent_weeks(history, today) if recent else rounds
        log(f"beIN SPORTS · Süper Lig: {len(selected)}/{len(rounds)} hafta sorgulanıyor.")
        matches = dict(history)
        for week in selected:
            rows = _week_rows(session, ORG_ID, season_id, week)
            matches[week] = _updated_match(history[week], rows, week, club)
        return list(matches.values())
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SourceError(f"beIN SPORTS: fikstür okunamadı: {exc}") from exc


# --- Basketbol Süper Ligi ------------------------------------------------------------------------

# Birçok kulübün adında geçen, rakibi ayırt etmeyen sözcükler.
_COMMON_WORDS = frozenset({"basket", "basketbol", "spor", "sport", "kulubu", "belediye", "belediyesi", "istanbul"})
# Programı açıklanmamış maçlar bir ya da iki güne dağılmış olarak tek bir yer tutucu saatte (18:00) listelenir.
# Programı açıklanmış bir haftada aynı saatte en çok birkaç maç oynanır.
MAX_SHARED_TIMES = 3
BASKETBALL_LEAGUE_NAME = "Türkiye Sigorta Basketbol Süper Ligi"
MIN_NEW_SEASON_GAMES = 20


def _name_words(name: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", fold(name)) if len(word) > 3} - _COMMON_WORDS


def _same_opponent(old: str, new: str) -> bool:
    """Sponsor adları kaynaklar arasında değişir, şehir ya da kulüp adı değişmez."""
    return old == new or bool(_name_words(old) & _name_words(new))


def _basketball_time_and_result(row: dict, rows: list[dict], week: int) -> tuple[datetime | None, str]:
    """Kesinleşmiş başlama saati ve sonuç; maç programlanmamışsa ya da durumu belirsizse saat None olur."""
    kickoff = _kickoff(row)
    if row["liteMatchStatus"] == "matchEnded":
        result = _result(row, week)
        return (None, "") if result == "0-0" else (kickoff, result)  # basketbol maçı 0-0 bitmez
    if row["liteMatchStatus"] == "preMatch" and (
        sum(_kickoff(item).time() == kickoff.time() for item in rows) <= MAX_SHARED_TIMES
    ):
        return kickoff, ""
    return None, ""


def _new_basketball_match(rows: list[dict], week: int, club: Club, year: int) -> Match:
    """TBF'nin hiç okunamadığı bir sezonda, henüz yayınlanmamış haftanın maçı."""
    row = _club_row(rows, week, club)
    if row["round"] != week:
        raise SourceError(f"beIN SPORTS: {week}. haftanın fikstürü geçersiz")
    start, result = _basketball_time_and_result(row, rows, week)
    return Match(
        source="bein",
        source_id=f"bsl-{year}-{week}",
        sport=BASKETBALL,
        competition=BASKETBALL_LEAGUE_NAME,
        round_label=f"{week}. Hafta",
        start=start or _kickoff(row).date(),
        home=club.team_name(row["homeTeam"]["name"]),
        away=club.team_name(row["awayTeam"]["name"]),
        venue=display_name(row.get("venue") or ""),
        result=result,
        info_url=BASKETBALL_FIXTURE_URL,
    )


def _updated_basketball_match(old: Match, rows: list[dict], week: int, club: Club) -> Match:
    row = _club_row(rows, week, club)
    home = club.team_name(row["homeTeam"]["name"])
    away = club.team_name(row["awayTeam"]["name"])
    club_is_home = home == club.name
    if row["round"] != week or (old.home == club.name) != club_is_home or not _same_opponent(
        old.away if club_is_home else old.home, away if club_is_home else home
    ):
        raise SourceError(f"beIN SPORTS: {week}. haftanın eşleşmesi önceki takvimden farklı")
    if old.result:
        return old  # yayınlanmış sonuç değiştirilmez

    start, result = _basketball_time_and_result(row, rows, week)
    if start is None:
        return old
    if start == old.start and result == old.result:
        return old
    return replace(old, source="bein", start=start, result=result, info_url=BASKETBALL_FIXTURE_URL, calendar_uid=old.uid)


def _new_basketball_season(
    session: requests.Session, season_id: int, rounds: list[int], club: Club, year: int,
) -> list[Match]:
    if len(rounds) > 60 or len(set(rounds)) != len(rounds):
        raise SourceError("beIN SPORTS: hafta listesi geçersiz")
    log(f"beIN SPORTS · Basketbol Süper Ligi: yeni sezonun {len(rounds)} haftası ilk kez okunuyor.")
    matches = [
        _new_basketball_match(_week_rows(session, BASKETBALL_ORG_ID, season_id, week), week, club, year)
        for week in sorted(rounds)
    ]
    if len(matches) < MIN_NEW_SEASON_GAMES:
        raise SourceError(f"beIN SPORTS: yeni sezonda yalnızca {len(matches)} maç var")
    return matches


def fetch_basketball_league(
    session: requests.Session, today: date, club: Club, published: list[Match], *, recent: bool = False,
) -> list[Match]:
    """Yayındaki Basketbol Süper Ligi maçları, beIN SPORTS'taki güncel saat ve sonuçlarla.

    Etkinliklerin kimliği ve salonu korunur; eşleşmeyen maç son yayınlanan haliyle kalır. Sezondan henüz hiçbir maç
    yayınlanmamışsa fikstürün tamamı beIN SPORTS'tan oluşturulur.
    """
    known = [match for match in published if tbf.is_league(match) and in_season(match, today)]
    history = by_week(known)
    try:
        season_id, rounds = _season_rounds(session, BASKETBALL_FIXTURE_URL, BASKETBALL_ORG_ID, today)
        if not history:
            return _new_basketball_season(session, season_id, rounds, club, season_start(today).year)
        weeks = sorted(history.keys() & set(rounds))
        if recent:
            nearby = recent_weeks(history, today)
            weeks = [w for w in weeks if w in nearby or (history[w].day < today and not history[w].result)]
        log(f"beIN SPORTS · Basketbol Süper Ligi: {len(weeks)}/{len(history)} hafta sorgulanıyor.")
        updated: dict[str, Match] = {}
        for week in weeks:
            rows = _week_rows(session, BASKETBALL_ORG_ID, season_id, week)
            try:
                updated[history[week].uid] = _updated_basketball_match(history[week], rows, week, club)
            except SourceError as exc:
                warn(f"{exc}; maç son yayınlanan haliyle kalıyor.")
        if weeks and not updated:
            raise SourceError("beIN SPORTS: Basketbol Süper Ligi maçlarının hiçbiri önceki takvimle eşleşmedi")
        return [updated.get(match.uid, match) for match in known]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SourceError(f"beIN SPORTS: basketbol fikstürü okunamadı: {exc}") from exc
