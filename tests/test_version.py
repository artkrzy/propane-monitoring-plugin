"""The manifest version is the only version number in the project."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from custom_components.tank_utility.const import VERSION

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "custom_components" / "tank_utility" / "manifest.json"
CHANGELOG = ROOT / "CHANGELOG.md"


def _changelog_notes():
    path = ROOT / "scripts" / "changelog_notes.py"
    spec = importlib.util.spec_from_file_location("changelog_notes", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_version_matches_manifest() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["version"] == "1.0.1"
    assert VERSION == manifest["version"]


def test_changelog_has_the_manifest_version() -> None:
    notes = _changelog_notes()
    changelog = CHANGELOG.read_text(encoding="utf-8")
    section = notes.changelog_section(changelog, VERSION)
    assert section.startswith(f"## [{VERSION}]")
    assert "Tank Utility" in section
    assert notes.manifest_version(MANIFEST) == VERSION
