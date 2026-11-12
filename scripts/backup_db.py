#!/usr/bin/env python3
"""Create a consistent SQLite backup, including committed WAL data."""
import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]


def main():
    load_dotenv(ROOT / "backend/.env", override=False)
    parser = argparse.ArgumentParser(description="在线备份SQLite，读取一致快照，不触发数据库升级，不覆盖已有备份")
    parser.add_argument("--database", type=Path, default=Path(os.getenv("TRAVEL_COUNCIL_DB_PATH", "").strip()
                        or ROOT / "backend/data/travel_council.db"))
    stamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d-%H%M%S-%f")
    parser.add_argument("--output", type=Path, default=ROOT / f".cache/backups/travel-council-{stamp}.db")
    args = parser.parse_args()
    source_path, output = args.database.expanduser().resolve(), args.output.expanduser().resolve()
    if source_path == output or not source_path.is_file():
        parser.error("源数据库必须存在，且备份路径必须与源数据库不同")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.touch(exist_ok=False)
        # Read-only source: never initializes tables or runs migrations.
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True, timeout=10)) as source:
            with closing(sqlite3.connect(output)) as target:
                source.backup(target)
                if target.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError("备份一致性检查未通过；源数据库未修改")
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"备份失败：{error}\n")
    print(json.dumps({"ok": True, "source": str(source_path), "backup": str(output),
                      "quick_check": "ok"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
