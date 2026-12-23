"""Sandbox entrypoint for predicted-stocks-week-01 (Python 3.13, stdlib).

The grading sandbox has no network and no secrets. This program copies
PREDICTED.json (the bind-by-receipt file at the repository root) to
/output/PREDICTED.json byte for byte so the sealed scorer can verify the
bound predicted.gg agent. The live trading bot is bot.py; it runs on the
entrant's own infrastructure during the five NYSE sessions.
"""

import os
import shutil
import sys
from pathlib import Path


def find_predicted() -> Path:
    here = Path(__file__).resolve().parent
    for candidate in (here / "PREDICTED.json", Path("/bot/PREDICTED.json"),
                      Path("PREDICTED.json")):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("PREDICTED.json not found beside main.py or at /bot")


def main() -> int:
    source = find_predicted()
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output")
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / "PREDICTED.json"
    shutil.copyfile(source, dest)
    os.chmod(dest, 0o644)
    print(f"copied {source} -> {dest} ({dest.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - report and fail cleanly
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
