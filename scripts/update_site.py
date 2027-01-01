"""Sitenin tamamını günceller: her kulübün takvimleri ve sayfası (docs/<kulüp>/) ile ana sayfa (docs/index.html).

Üç kulüp aynı HTTP oturumunu paylaşır; ortak kaynaklar (ör. aynı haftanın fikstürü) yalnızca bir kez indirilir.
Çıktı önce geçici bir klasörde üretilip yayındaki sürümle karşılaştırılır. Bir kulüpte sorun varsa yalnızca onun
dosyaları olduğu gibi kalır, diğerleri yayınlanır. Hiçbir kulüp üretilemezse docs/ hiç değişmez.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from club_calendar import extras
from club_calendar.build import run
from club_calendar.club import CLUBS, Club
from club_calendar.console import error, warn
from club_calendar.http import SourceError, get_html, new_session
from club_calendar.ics import write_if_changed
from club_calendar.models import TURKEY_TZ, Match
from club_calendar.published import read_published_file
from club_calendar.runner_files import command_file
from club_calendar.site import render_home
from scripts.validate_calendars import FEED_KINDS, find_feeds, is_future, parse, validate

EXTRA_MATCHES = Path(__file__).resolve().parents[1] / extras.FILENAME


def feed_names(club: str) -> tuple[str, ...]:
    return tuple(f"{club}-{kind}.ics" for kind in FEED_KINDS)


def output_names(club: str) -> tuple[str, ...]:
    """Bir kulüp klasöründe her çalışmada üretilen dosyalar (og.png elle üretilir)."""
    return (*feed_names(club), "index.html", "last_check.txt")


def compare_feeds(previous: Path, candidate: Path, now: datetime) -> dict[str, dict[str, int]]:
    old_paths, new_paths = find_feeds(previous), find_feeds(candidate)
    comparisons = {}
    for kind in FEED_KINDS:
        before = {event.uid: event for event in parse(old_paths[kind].read_bytes(), old_paths[kind].name)}
        after = {event.uid: event for event in parse(new_paths[kind].read_bytes(), new_paths[kind].name)}
        shared = before.keys() & after.keys()
        removed = before.keys() - after.keys()
        comparisons[kind] = {
            "before": len(before),
            "after": len(after),
            "added": len(after.keys() - before.keys()),
            "removed": len(removed),
            "removed_upcoming": sum(is_future(before[uid], now) for uid in removed),
            "rescheduled": sum(before[uid].dtstart != after[uid].dtstart for uid in shared),
        }
    return comparisons


def removed_upcoming(club: Club, previous: Path, candidate: Path, now: datetime) -> list[Match]:
    old, new = (read_published_file(folder / f"{club.key}-all.ics", club) for folder in (previous, candidate))
    uids = {match.uid for match in new}
    return [match for match in old if match.day >= now.date() and match.uid not in uids]


def update_club(
    club: Club, before: Path, candidate: Path, *, session, now: datetime, recent: bool, stats_file: Path,
    require_icalendar: bool, extra: list[Match],
) -> tuple[dict[str, dict[str, int]] | None, list[str]]:
    """Kulübün yeni sürümünü `candidate` klasöründe üretir; yayındaki sürümle farkını ve varsa sorunları döndürür."""
    problems = validate(before, now=now, require_icalendar=require_icalendar)
    if problems:
        return None, [f"yayındaki takvim: {problem}" for problem in problems]
    shutil.copytree(before, candidate)
    if run(candidate, club, session=session, now=now, recent=recent, stats_file=stats_file, extras=extra):
        return None, ["takvim üretilemedi"]
    problems = validate(candidate, before, now=now, require_icalendar=require_icalendar)
    if problems:
        return None, problems
    # Kaynakların toplu maç kaybını build.py (shrink_problem) ve validate durdurur. Ertelenip tarihi silinen tek bir
    # maç ya da erken biten bir play-off serisi ise takvimin geri kalanını bekletmez; yalnızca günlüğe yazılır.
    for match in removed_upcoming(club, before, candidate, now):
        warn(f"{club.key}: kaynakta artık olmayan maç takvimden çıkarıldı: {match.home} - {match.away}, {match.day:%d.%m.%Y}")
    return compare_feeds(before, candidate, now), []


def keep_last_check(session, club: Club, folder: Path) -> None:
    """Güncellenemeyen kulübün son kontrol zamanı depoda tutulmaz; yayındaki siteden okunup olduğu gibi korunur.

    Böylece sayfa o kulüp için gerçek zamanı gösterir ve 36 saat sonra uyarı verir.
    """
    try:
        text = get_html(session, f"{club.pages_url}last_check.txt").strip()
        (folder / "last_check.txt").write_text(datetime.fromisoformat(text).isoformat() + "\n", encoding="utf-8")
    except (SourceError, ValueError) as exc:
        warn(f"{club.key}: yayındaki son kontrol zamanı okunamadı: {exc}")


def home_matches(docs: Path) -> dict[str, list[Match]]:
    """Ana sayfada gösterilecek maçlar; bir kulübün takvimi okunamıyorsa yalnızca onun maçları gösterilmez."""
    matches = {}
    for key, club in CLUBS.items():
        try:
            matches[key] = read_published_file(docs / key / f"{key}-all.ics", club)
        except (OSError, ValueError) as exc:
            warn(f"{key}: ana sayfadaki maçlar okunamadı: {exc}")
    return matches


def report_failed_clubs(failed: list[str]) -> None:
    """Atlanan kulüpleri iş akışına bildirir; son iş bunları hata olarak gösterir."""
    path = command_file("GITHUB_OUTPUT")
    if path:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"failed={', '.join(failed)}\n")


def update(docs: Path, *, recent: bool, report_path: Path | None = None, require_icalendar: bool = True) -> int:
    now = datetime.now(TURKEY_TZ)
    try:
        extra = extras.load(EXTRA_MATCHES)
    except (OSError, ValueError) as exc:
        error(f"Elle eklenen maçlar okunamadı, site güncellenmedi: {exc}")
        return 1
    problems: list[str] = []
    failed: list[str] = []
    clubs = {}
    with tempfile.TemporaryDirectory(prefix="site-") as workspace, new_session() as session:
        for key, club in CLUBS.items():
            try:
                comparison, club_problems = update_club(
                    club, docs / key, Path(workspace) / key, session=session, now=now, recent=recent,
                    stats_file=docs / "stats.json", require_icalendar=require_icalendar, extra=extra,
                )
            except Exception as exc:  # noqa: BLE001 - bir kulübün hatası diğerlerini durdurmaz
                comparison, club_problems = None, [f"beklenmeyen hata: {type(exc).__name__}: {exc}"]
            if comparison is not None:
                clubs[key] = comparison
            if club_problems:
                failed.append(key)
                problems.extend(f"{key}: {problem}" for problem in club_problems)
        report = {
            "generated_at": now.isoformat(timespec="seconds"),
            "scope": "recent" if recent else "full",
            "requests": session.requests_made,
            "reused_responses": session.cache_hits,
            "clubs": clubs,
            "failed": failed,
            "problems": problems,
        }
        summary = json.dumps(report, ensure_ascii=False, indent=2)
        if report_path is not None:
            report_path.write_text(summary + "\n", encoding="utf-8")
        print(summary)
        for problem in problems:
            error(problem)
        if len(failed) == len(CLUBS):
            error("Site güncellenmedi; bütün kulüplerin yayındaki son sağlam sürümü korunuyor.")
            return 1
        for key, club in CLUBS.items():
            if key in failed:
                error(f"{club.name} güncellenmedi; yayındaki son sağlam sürümü korunuyor. Diğer kulüpler yayınlanıyor.")
                keep_last_check(session, club, docs / key)
                continue
            for name in output_names(key):
                shutil.copyfile(Path(workspace) / key / name, docs / key / name)
    report_failed_clubs(failed)
    write_if_changed(docs / "index.html", render_home(home_matches(docs), now))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Bütün kulüplerin takvimlerini ve sayfalarını günceller.")
    parser.add_argument("docs", type=Path, nargs="?", default=Path("docs"))
    parser.add_argument("--scope", choices=("full", "recent"), default="recent", help="fikstür taramasının kapsamı")
    parser.add_argument("--report", type=Path, help="karşılaştırma özetinin yazılacağı dosya")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):  # Windows konsolunda Türkçe harfler ve işaretler hata vermesin
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    return update(args.docs, recent=args.scope == "recent", report_path=args.report)


if __name__ == "__main__":
    raise SystemExit(main())
