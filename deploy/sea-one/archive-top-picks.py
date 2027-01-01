"""Keep the latest published result for each Top Picks signal date."""

import json
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile


def archive(snapshot_path: Path, state_dir: Path) -> None:
    snapshot = json.loads(snapshot_path.read_bytes())
    groups = defaultdict(list)
    for row in snapshot["rows"]:
        groups[date.fromisoformat(row["day"]).isoformat()].append(row)
    archive_dir = state_dir / "top-picks-journal"
    archive_dir.mkdir(exist_ok=True)
    for day, rows in groups.items():
        with NamedTemporaryFile(dir=archive_dir, delete=False) as file:
            temp = Path(file.name)
        try:
            temp.write_text(
                json.dumps(
                    {"market_sessions": snapshot["market_sessions"], "rows": rows}, allow_nan=False
                ),
                encoding="utf-8",
            )
            os.replace(temp, archive_dir / f"{day}.json")
        finally:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    archive(Path(sys.argv[1]), Path(sys.argv[2]))
