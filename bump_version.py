"""Bump the patch (third) number in app/version.py by +1.

Run before every PyInstaller build so the compiled binary always carries
a fresh version.  Idempotent format handling:

    VERSION = "v1.3.1"   →   VERSION = "v1.3.2"
    VERSION = "v2.10.99" →   VERSION = "v2.10.100"

The 'v' prefix is preserved if present; only the LAST dot-separated
segment is incremented.  If the current value doesn't match the
major.minor.patch pattern the script exits non-zero and leaves the file
untouched (safer than guessing).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


_VERSION_PATH = Path(__file__).resolve().parent / "app" / "version.py"
_LINE_RE = re.compile(
    r'^(\s*VERSION\s*=\s*")(v?)(\d+)\.(\d+)\.(\d+)("\s*)$',
    re.MULTILINE,
)


def main() -> int:
    if not _VERSION_PATH.is_file():
        print(f"ERROR: {_VERSION_PATH} not found", file=sys.stderr)
        return 1

    text = _VERSION_PATH.read_text(encoding="utf-8")
    match = _LINE_RE.search(text)
    if match is None:
        print(
            "ERROR: VERSION line in app/version.py does not match the "
            "expected `VERSION = \"[v]MAJOR.MINOR.PATCH\"` pattern — "
            "leaving the file unchanged.",
            file=sys.stderr,
        )
        return 2

    prefix, v_prefix, major, minor, patch, suffix = match.groups()
    new_patch = int(patch) + 1
    new_version = f"{v_prefix}{major}.{minor}.{new_patch}"
    new_line = f'{prefix}{new_version}{suffix}'
    new_text = text[: match.start()] + new_line + text[match.end():]
    _VERSION_PATH.write_text(new_text, encoding="utf-8")
    print(f"Bumped version: {v_prefix}{major}.{minor}.{patch} -> {new_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
