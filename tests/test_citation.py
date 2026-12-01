"""CITATION.cff stays valid and in step with the package (item 8.2, #83).

A DOI lets a reviewer cite the exact code and data, so the file must parse,
carry what the Citation File Format 1.2.0 requires, and not drift from
pyproject.toml. There is no YAML dependency in this project, so the file is
read with a strict reader that supports exactly the shapes it uses.
"""

from __future__ import annotations

import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "CITATION.cff").read_text(encoding="utf-8")


def read_top_level(text: str) -> dict[str, object]:
    """Top-level keys with scalar, folded (>-) or list values. Nothing else."""
    out: dict[str, object] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.startswith("#"):
            i += 1
            continue
        match = re.match(r"^([A-Za-z][A-Za-z0-9-]*):(?:\s+(.*))?$", line)
        assert match, f"unsupported line: {line!r}"
        key, value = match.group(1), (match.group(2) or "").strip()
        assert key not in out, f"duplicate key {key}"
        i += 1
        if value == ">-":
            block = []
            while i < len(lines) and lines[i].startswith("  "):
                block.append(lines[i].strip())
                i += 1
            out[key] = " ".join(block)
        elif value == "":
            items: list[str] = []
            while i < len(lines) and lines[i].startswith("  "):
                items.append(lines[i].strip())
                i += 1
            out[key] = items
        else:
            out[key] = value.strip("\"'")
    return out


DATA = read_top_level(TEXT)


def test_required_keys_of_cff_1_2_0_are_present() -> None:
    assert DATA["cff-version"] == "1.2.0"
    for key in ("message", "title", "authors"):
        assert DATA.get(key), f"{key} is required"


def test_every_author_has_a_name() -> None:
    authors = DATA["authors"]
    assert isinstance(authors, list)
    assert any("family-names: Aryal" in a for a in authors)
    assert any("given-names: Roshan" in a for a in authors)


def test_type_is_software_or_dataset() -> None:
    assert DATA["type"] in ("software", "dataset")


def _check_release_status(data: dict[str, object], changelog: str) -> None:
    version = str(data["version"])
    headings = re.findall(
        rf"^ {{0,3}}##[ \t]+\[{re.escape(version)}\]([^\r\n]*)",
        changelog,
        flags=re.MULTILINE,
    )
    assert len(headings) == 1, (
        f"CHANGELOG.md needs exactly one heading for version {version}: {headings}"
    )
    status = re.fullmatch(r" - (unreleased|[0-9]{4}-[0-9]{2}-[0-9]{2})[ \t]*", headings[0])
    assert status, (
        f"CHANGELOG.md has an invalid release status for version {version}: {headings[0]!r}"
    )
    heading_date = status.group(1)
    if heading_date == "unreleased":
        assert "date-released" not in data, "an unpublished version cannot claim a release date"
    else:
        assert date.fromisoformat(heading_date).isoformat() == heading_date
        assert data.get("date-released") == heading_date, (
            "the citation release date must match the dated changelog heading"
        )


def test_citation_release_status_matches_changelog() -> None:
    _check_release_status(DATA, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))


def test_released_version_uses_its_actual_release_date() -> None:
    _check_release_status(
        {"version": "1.2.3", "date-released": "2026-10-24"},
        "## [Unreleased]\n\n## [1.2.3] - 2026-10-24 \n## [1.2.30] - unreleased\n",
    )


def test_unreleased_version_cannot_claim_a_release_date() -> None:
    with pytest.raises(AssertionError, match="unpublished"):
        _check_release_status(
            {"version": "0.1.0", "date-released": "2026-09-28"},
            "## [0.1.0] - unreleased\n",
        )


def test_published_date_must_match_changelog() -> None:
    with pytest.raises(AssertionError, match="must match"):
        _check_release_status(
            {"version": "1.2.3", "date-released": "2026-10-23"},
            "## [1.2.3] - 2026-10-24\n",
        )


@pytest.mark.parametrize(
    "duplicate",
    ["## [1.2.3] - 2026-10-24", "## [1.2.3] - 2026-10-24 ", "## [1.2.3]"],
)
def test_duplicate_or_conflicting_release_headings_are_refused(duplicate: str) -> None:
    with pytest.raises(AssertionError, match="exactly one"):
        _check_release_status(
            {"version": "1.2.3"},
            f"## [1.2.3] - unreleased\n{duplicate}\n",
        )


def test_version_heading_needs_a_valid_release_status() -> None:
    with pytest.raises(AssertionError, match="invalid release status"):
        _check_release_status({"version": "1.2.3"}, "## [1.2.3] - forthcoming\n")


def test_version_and_license_match_the_package() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert DATA["version"] == pyproject["version"]
    assert DATA["license"] == "MIT" and "MIT License" in (ROOT / "LICENSE").read_text()


def test_the_repository_url_is_this_repository() -> None:
    assert DATA["repository-code"] == "https://github.com/roshanaryal1/home-lab"


def test_no_credentials_or_personal_data_beyond_the_author_name() -> None:
    lowered = TEXT.lower()
    for forbidden in ("orcid", "email", "@", "token", "secret", "password"):
        assert forbidden not in lowered
