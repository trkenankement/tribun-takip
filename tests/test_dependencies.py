"""requirements-lock.txt, pyproject.toml'daki aralıklarla uyumlu ve tam (özetli) bir kurulum kümesi olmalı.

İş akışları paketleri `pip install --require-hashes -r requirements-lock.txt` ile kurar; bu dosyada eksik ya da
aralık dışı bir paket kalırsa kurulum CI'da hata verir. Bu testler aynı sorunu daha anlaşılır bir mesajla yakalar.
"""

from __future__ import annotations

import re
import tomllib
from importlib import metadata
from pathlib import Path

import pytest
from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from club_calendar import __version__

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements-lock.txt"
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _lock() -> dict[str, tuple[Version, list[str]]]:
    text = LOCK.read_text(encoding="utf-8").replace("\\\n", " ")
    entries: dict[str, tuple[Version, list[str]]] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        requirement_text, *options = re.split(r"\s+--hash=", line)
        requirement = Requirement(requirement_text)
        pinned = str(requirement.specifier)
        match = re.fullmatch(r"==([^=,\s]+)", pinned)
        assert match, f"tam sürüme sabitlenmemiş satır: {line}"
        name = canonicalize_name(requirement.name)
        assert name not in entries, f"iki kez listelenmiş: {name}"
        hashes = [option.removeprefix("sha256:") for option in options]
        assert all(option.startswith("sha256:") for option in options), line
        assert hashes and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes), f"özetsiz: {name}"
        entries[name] = (Version(match[1]), hashes)
    return entries


def _declared() -> list[Requirement]:
    project = PYPROJECT["project"]
    requirements = list(project["dependencies"])
    for group in project["optional-dependencies"].values():
        requirements += group
    requirements += PYPROJECT["build-system"]["requires"]  # --no-build-isolation: setuptools lock'tan gelir
    return [Requirement(text) for text in requirements]


def test_lock_pins_every_package_to_an_exact_version_with_hashes():
    assert len(_lock()) >= 10


@pytest.mark.parametrize("requirement", _declared(), ids=str)
def test_every_declared_dependency_is_locked_within_its_range(requirement):
    lock = _lock()
    name = canonicalize_name(requirement.name)
    assert name in lock, f"{name} requirements-lock.txt'te yok"
    version, _ = lock[name]
    assert requirement.specifier.contains(version, prereleases=True), f"{name}=={version} aralık dışı: {requirement}"


def test_installed_locked_packages_need_nothing_outside_the_lock():
    """CI'da lock'taki sürümler kuruludur; her birinin bu ortamdaki bağımlılıkları da lock'ta olmalı."""
    lock = _lock()
    environment = default_environment()
    checked = 0
    for name, (version, _) in lock.items():
        try:
            if Version(metadata.version(name)) != version:
                continue  # yerel ortamda farklı bir sürüm kurulu; CI'da bu dal çalışmaz
        except metadata.PackageNotFoundError:
            continue
        checked += 1
        for text in metadata.requires(name) or []:
            requirement = Requirement(text)
            if requirement.marker and not requirement.marker.evaluate({**environment, "extra": ""}):
                continue
            dependency = canonicalize_name(requirement.name)
            assert dependency in lock, f"{name} şuna ihtiyaç duyuyor ama lock'ta yok: {requirement}"
            assert requirement.specifier.contains(lock[dependency][0], prereleases=True), f"{name}: {requirement}"
    if not checked:
        pytest.skip("lock'taki sürümlerden hiçbiri bu ortamda kurulu değil")


def test_calendar_version_uses_year_and_sequence():
    """Paket ve uygulama aynı YIL.SIRA sürümünü kullanır."""
    assert PYPROJECT["project"]["version"] == __version__
    assert re.fullmatch(r"20[0-9]{2}\.(0[1-9]|[1-9][0-9])", __version__)
