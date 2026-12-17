"""構造化ログ(1行1件の JSON)。本文と音声は渡さないこと(話した人のプライバシー配慮)。"""

import json
from datetime import UTC, datetime


def log_event(event: str, **fields: str | float | None) -> None:
    record = {"time": datetime.now(UTC).isoformat(timespec="milliseconds"), "event": event, **fields}
    print(json.dumps(record, ensure_ascii=False), flush=True)
