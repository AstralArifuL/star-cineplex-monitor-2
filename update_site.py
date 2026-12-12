"""Run one check, save it to monitor_history.json, and push it to GitHub
so the GitHub Pages dashboard updates. Run this from the project folder."""
import json
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Dhaka")
HISTORY_FILE = "monitor_history.json"


def main():
    try:
        result = subprocess.run(
            [sys.executable, "monitor_once.py"],
            capture_output=True, text=True, timeout=120,
        )
        output = result.stdout + result.stderr
    except Exception as error:
        output = f"Monitor error: {error}"

    status = next(
        (l.replace("Status:", "").strip()
         for l in output.splitlines() if l.strip().startswith("Status:")),
        "UNKNOWN",
    )

    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            history = json.load(f)
    except (OSError, json.JSONDecodeError):
        history = []

    history.insert(0, {
        "time": datetime.now(TZ).strftime("%Y-%m-%d %I:%M:%S %p"),
        "status": status,
        "output": output,
    })
    history = history[:100]

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)

    subprocess.run(["git", "add", HISTORY_FILE])
    subprocess.run(["git", "commit", "-m", "Update monitor history"])
    subprocess.run(["git", "push"])
    print("Done. Status:", status)


if __name__ == "__main__":
    main()
