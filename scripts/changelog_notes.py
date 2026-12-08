"""Print the Keep a Changelog section for the manifest version.

The release workflow uses this so GitHub release notes match CHANGELOG.md.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "custom_components" / "tank_utility" / "manifest.json"
CHANGELOG = ROOT / "CHANGELOG.md"


def changelog_section(changelog: str, version: str) -> str:
    """Return the changelog section that starts at ``## [version]``."""

    marker = f"## [{version}]"
    start = changelog.find(marker)
    if start < 0:
        raise ValueError(f"CHANGELOG.md has no section for {version}")
    rest = changelog[start + len(marker) :]
    next_heading = rest.find("\n## ")
    body = rest if next_heading < 0 else rest[:next_heading]
    return (marker + body).strip() + "\n"


def manifest_version(manifest_path: Path = MANIFEST) -> str:
    """Return the version string from manifest.json."""

    version = json.loads(manifest_path.read_text(encoding="utf-8"))["version"]
    if not isinstance(version, str) or not version:
        raise ValueError("manifest.json version must be a non-empty string")
    return version


def main() -> None:
    """Write the current version's changelog section to stdout."""

    version = manifest_version()
    notes = changelog_section(CHANGELOG.read_text(encoding="utf-8"), version)
    sys.stdout.write(notes)


if __name__ == "__main__":
    main()
