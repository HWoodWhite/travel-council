"""Project-wide persisted attempt budgets and serialized rate slots.

These are conservative project limits, NOT the provider's account bill.
"""
from datetime import datetime, timedelta
import os
import time
from uuid import uuid4
from zoneinfo import ZoneInfo


class MapUsageLimit(ValueError):
    pass


class MapUsage:
    def __init__(self, repository, *, clock=time.time, interval=None, limits=None):
        self.repository = repository
        self.clock = clock
        self.interval = float(os.getenv("AMAP_REQUEST_INTERVAL", "0.55")) if interval is None else interval
        if self.interval < 0.5:
            raise ValueError("项目全局请求间隔不得低于0.5秒")
        self.limits = limits or {
            "search": (int(os.getenv("AMAP_SEARCH_DAILY_LIMIT", "100")), int(os.getenv("AMAP_SEARCH_MONTHLY_LIMIT", "1000"))),
            "lbs": (int(os.getenv("AMAP_ROUTE_DAILY_LIMIT", "200")), int(os.getenv("AMAP_ROUTE_MONTHLY_LIMIT", "5000"))),
        }
        if any(v <= 0 for pair in self.limits.values() for v in pair):
            raise ValueError("地图预算须为正整数")

    def _next_slot_and_remaining(self, connection, family, now):
        row = connection.execute("SELECT reserved_at FROM map_rate_slot WHERE scope='amap'").fetchone()
        slot = max(now, row[0] + self.interval if row else now)
        local = datetime.fromtimestamp(slot, ZoneInfo("Asia/Shanghai"))
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        month_start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        counts = [connection.execute("SELECT count(*) FROM map_usage WHERE family=? AND reserved_at>=?", (family, start)).fetchone()[0]
                  for start in (day_start, month_start)]
        remaining = min(limit - used for limit, used in zip(self.limits[family], counts))
        return slot, max(0, remaining)

    def remaining(self, family):
        """Snapshot for planning only. Each attempt still has to reserve its slot."""
        with self.repository.lock:
            return self._next_slot_and_remaining(self.repository.connection, family, self.clock())[1]

    def reserve(self, endpoint):
        family = "search" if "place/" in endpoint or "assistant/" in endpoint else "lbs"
        now = self.clock()
        with self.repository.write_transaction() as connection:
            slot, remaining = self._next_slot_and_remaining(connection, family, now)
            if not remaining:
                raise MapUsageLimit("项目地图调用预算已用完，请查看用量或明日再试；没有购买或充值")
            token = str(uuid4())
            connection.execute("INSERT INTO map_usage VALUES (?,?,?,?,?)", (token, family, endpoint, slot, "reserved"))
            connection.execute("INSERT INTO map_rate_slot VALUES ('amap',?) ON CONFLICT(scope) DO UPDATE SET reserved_at=excluded.reserved_at", (slot,))
        return token, max(0, slot - now)

    def finish(self, token, outcome):
        with self.repository.write_transaction() as connection:
            connection.execute("UPDATE map_usage SET outcome=? WHERE id=?", (outcome, token))

    def summary(self):
        local = datetime.fromtimestamp(self.clock(), ZoneInfo("Asia/Shanghai"))
        start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self.repository.lock:
            rows = self.repository.connection.execute("SELECT family,outcome,count(*) FROM map_usage WHERE reserved_at>=? GROUP BY family,outcome", (start,)).fetchall()
        return {"scope": "this_project_database_only", "unit": "attempts_not_provider_bill", "month": local.strftime("%Y-%m"),
                "limits": self.limits, "counts": [{"family": r[0], "outcome": r[1], "attempts": r[2]} for r in rows]}
