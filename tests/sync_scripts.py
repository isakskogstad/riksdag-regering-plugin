"""Copy the two canonical scripts into every skill that bundles them.

Each skill must be self-contained (chat and Cowork load one skill folder at a time),
so the scripts are duplicated. Edit only skills/riksdagen/scripts/riksdagen.py and
skills/regeringen/scripts/regeringen.py, then run: python3 tests/sync_scripts.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_plugin import COPIES  # noqa: E402


def main() -> int:
    changed = 0
    for source, copies in COPIES.items():
        for copy in copies:
            copy.parent.mkdir(parents=True, exist_ok=True)
            if not copy.is_file() or copy.read_bytes() != source.read_bytes():
                shutil.copyfile(source, copy)
                changed += 1
                print(f"updated {copy.relative_to(source.parents[3])}")
    print(f"{changed} file(s) updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
