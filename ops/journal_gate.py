#!/usr/bin/env python3
"""launchd 틱마다 오늘의 KST 발행 슬롯을 확인한다."""

import fcntl
import json
import os
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


KST = timezone(timedelta(hours=9), "KST")
HERE = Path(__file__).resolve().parent
QUEUE = Path(os.environ.get("IPE_QUEUE_DIR") or "~/.ipe/queue/tentrunk").expanduser()
FIRST_SLOT = "12:00"
LAST_TICK = "18:45"
SLOTS = tuple(f"{hour:02}:{minute:02}" for hour in range(12, 18)
              for minute in range(45 if hour == 17 else 60))


def pick_time(previous=None, rng=random):
    hour = previous[:2] if previous in SLOTS else None
    return rng.choice([slot for slot in SLOTS if slot[:2] != hour])


def read_slot(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_slot(path, slot):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(slot, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def publish(today, hhmm, queue):
    return subprocess.run(
        [sys.executable, str(HERE / "publish_next.py"), "--date", today,
         "--time", hhmm, "--queue", str(queue)],
    ).returncode == 0


def run(now, queue=QUEUE, publisher=publish, rng=random):
    now = now.astimezone(KST)
    hhmm = now.strftime("%H:%M")
    if not FIRST_SLOT <= hhmm <= LAST_TICK:
        return "outside-window"
    today = now.date().isoformat()
    queue.mkdir(parents=True, exist_ok=True)
    with (queue / ".gate.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"

        path = queue / "slot.json"
        slot = read_slot(path)
        if slot.get("date") == today and slot.get("published") is True:
            return "skip"
        if slot.get("date") != today or slot.get("time") not in SLOTS:
            next_time = slot.get("next_time")
            previous = slot.get("time")
            if (slot.get("next_date") != today or next_time not in SLOTS
                    or (previous in SLOTS and next_time[:2] == previous[:2])):
                next_time = pick_time(previous, rng)
            slot = {"date": today, "time": next_time, "published": False}
            save_slot(path, slot)
        if hhmm < slot["time"]:
            return "wait"
        if not publisher(today, slot["time"], queue):
            return "failed"
        slot.update(published=True, next_date=(now.date() + timedelta(days=1)).isoformat(),
                    next_time=pick_time(slot["time"], rng))
        save_slot(path, slot)
        print(f"다음 슬롯: {slot['next_date']} {slot['next_time']} KST")
        return "published"


if __name__ == "__main__":
    result = run(datetime.now(KST))
    print(result)
    sys.exit(result == "failed")
