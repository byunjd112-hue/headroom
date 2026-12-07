"""간단하고 읽기 쉬운 일정 표현식.

지원 형식:
  every 15m / every 2h / every 1d
  daily 08:30
  weekly mon 09:00   (mon tue wed thu fri sat sun)
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class ScheduleError(ValueError):
    pass


def next_run(schedule: str, after: datetime | None = None) -> datetime:
    now = after or datetime.now()
    s = schedule.strip().lower()

    m = re.fullmatch(r"every\s+(\d+)\s*([mhd])", s)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if n <= 0:
            raise ScheduleError("간격은 1 이상이어야 합니다")
        delta = {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[unit]
        if delta < timedelta(minutes=5):
            raise ScheduleError("최소 간격은 5분입니다")
        return now + delta

    m = re.fullmatch(r"daily\s+(\d{1,2}):(\d{2})", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        _check_time(hh, mm)
        cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return cand if cand > now else cand + timedelta(days=1)

    m = re.fullmatch(r"weekly\s+(mon|tue|wed|thu|fri|sat|sun)\s+(\d{1,2}):(\d{2})", s)
    if m:
        day = DAYS.index(m.group(1))
        hh, mm = int(m.group(2)), int(m.group(3))
        _check_time(hh, mm)
        cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        cand += timedelta(days=(day - now.weekday()) % 7)
        return cand if cand > now else cand + timedelta(days=7)

    raise ScheduleError(
        "지원 형식: 'every 30m', 'every 2h', 'daily 08:30', 'weekly mon 09:00'"
    )


def _check_time(hh: int, mm: int) -> None:
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise ScheduleError("시간 형식이 올바르지 않습니다")
