"""Check the built snapshot and poll the dated closing feed before rebuilding."""
import json
import subprocess
import sys
import time
from datetime import timedelta

from sources import fetch_daily
from util import DATA_DIR, now_taipei


def expected_day(day):
    # Exchange holidays can cause extra polls, bounded like publication delays.
    return day - timedelta(days=max(0, day.weekday() - 4))


def current(expected):
    as_of = json.loads((DATA_DIR / "meta.json").read_text())["asOf"]
    print(f"資料日期 {as_of}，預期交易日 {expected}", flush=True)
    return bool(as_of and as_of >= expected.isoformat())


def main():
    now = now_taipei()
    expected = expected_day(now.date())
    if current(expected) or now.hour < 19 or expected != now.date():
        return

    cutoff = now.replace(hour=23, minute=30, second=0, microsecond=0)
    interval = timedelta(minutes=25)
    for _ in range(3):
        if now_taipei() + interval > cutoff:
            break
        print("收盤資料尚未更新，25 分鐘後重試", flush=True)
        time.sleep(interval.total_seconds())
        if now_taipei() > cutoff:
            break
        # Keep the initial build intact while the exchange has no new rows.
        if fetch_daily("listed", expected):
            subprocess.run([sys.executable, "build_snapshot.py"], check=True)
            if current(expected):
                return
    print("::warning::尚未取得最新收盤資料，繼續後續更新")


if __name__ == "__main__":
    main()
