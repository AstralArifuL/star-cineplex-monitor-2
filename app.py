
import os
import sys
import json
import subprocess
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Star Cineplex Monitor")

TZ = ZoneInfo("Asia/Dhaka")
INTERVAL = int(os.getenv("CHECK_INTERVAL_MINUTES", "30"))

HISTORY_FILE = "monitor_history.json"

latest_output = "Waiting for first check..."
last_check = "Not checked yet"
history = []
check_lock = threading.Lock()


def load_history():
    global history

    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as file:
            history = json.load(file)
    except (OSError, json.JSONDecodeError):
        history = []


def save_history():
    with open(HISTORY_FILE, "w", encoding="utf-8") as file:
        json.dump(history, file, indent=2)


def run_monitor():
    global latest_output, last_check, history

    if not check_lock.acquire(blocking=False):
        return

    try:
        try:
            result = subprocess.run(
                [sys.executable, "monitor_once.py"],
                capture_output=True,
                text=True,
                timeout=120
            )

            output = result.stdout + result.stderr

            if result.returncode != 0:
                output += f"\nMonitor exited with code {result.returncode}"

        except Exception as error:
            output = f"Monitor error: {error}"

        latest_output = output
        last_check = datetime.now(TZ).strftime(
            "%Y-%m-%d %I:%M:%S %p"
        )

        status_line = next(
            (
                line.strip()
                for line in output.splitlines()
                if line.strip().startswith("Status:")
            ),
            "Status: UNKNOWN"
        )

        entry = {
            "time": last_check,
            "status": status_line.replace("Status:", "").strip(),
            "output": output
        }

        history.insert(0, entry)
        history = history[:100]
        save_history()

    finally:
        check_lock.release()


scheduler = BackgroundScheduler(timezone=TZ)


@app.on_event("startup")
def start_scheduler():
    load_history()

    if history:
        latest_output = history[0]["output"]
        last_check = history[0]["time"]

    scheduler.add_job(
        run_monitor,
        "interval",
        minutes=INTERVAL,
        id="movie_monitor",
        max_instances=1,
        replace_existing=True
    )

    scheduler.start()


@app.on_event("shutdown")
def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown()


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Star Cineplex Monitor</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">

        <style>
            body {
                background: #10131c;
                color: white;
                font-family: Arial, sans-serif;
                padding: 25px;
            }

            .card {
                background: #1c2230;
                padding: 22px;
                border-radius: 12px;
                max-width: 750px;
                margin: auto;
            }

            button {
                background: #4778ff;
                color: white;
                border: 0;
                padding: 12px 20px;
                border-radius: 8px;
                cursor: pointer;
                margin: 5px 5px 5px 0;
            }

            .danger {
                background: #bd3545;
            }

            pre {
                background: #0b0e15;
                padding: 15px;
                border-radius: 8px;
                white-space: pre-wrap;
                overflow-wrap: anywhere;
            }

            .history-item {
                background: #0b0e15;
                padding: 14px;
                border-radius: 8px;
                margin-top: 10px;
            }

            .muted {
                color: #aab3c5;
            }
        </style>
    </head>

    <body>
        <div class="card">

            <h1>Star Cineplex Monitor</h1>

            <p><b>Movie:</b> Avengers: Doomsday</p>
            <p><b>Interval:</b> Every 30 minutes</p>
            <p><b>Primary:</b> Bashundhara City</p>
            <p><b>Monitoring:</b> 9 branches</p>

            <p>
                <b>Last check:</b>
                <span id="last">Loading...</span>
            </p>

            <button onclick="checkNow()">Check Now</button>

            <h3>Latest Check</h3>
            <pre id="result">Loading...</pre>

            <h2>Monitoring History</h2>

            <p class="muted">
                Latest 100 monitoring records are saved locally.
            </p>

            <button onclick="loadHistory()">Refresh History</button>
            <button class="danger" onclick="clearHistory()">
                Clear History
            </button>

            <div id="history">Loading history...</div>

        </div>

        <script>

            async function refreshStatus() {
                try {
                    const response = await fetch("/status");
                    const data = await response.json();

                    document.getElementById("last").textContent =
                        data.last_check;

                    document.getElementById("result").textContent =
                        data.output;

                } catch (error) {
                    document.getElementById("result").textContent =
                        "Could not load status: " + error;
                }
            }


            async function checkNow() {
                const result = document.getElementById("result");

                result.textContent = "Checking...";

                try {
                    const response = await fetch("/check", {
                        method: "POST"
                    });

                    const data = await response.json();

                    result.textContent = data.output;

                    await refreshStatus();
                    await loadHistory();

                } catch (error) {
                    result.textContent = "Error: " + error;
                }
            }


            async function loadHistory() {
                const box = document.getElementById("history");

                try {
                    const response = await fetch("/history");
                    const data = await response.json();

                    if (!data.history.length) {
                        box.textContent = "No monitoring history yet.";
                        return;
                    }

                    box.replaceChildren();

                    data.history.forEach(item => {
                        const card = document.createElement("div");
                        card.className = "history-item";

                        const time = document.createElement("p");
                        time.textContent = "Time: " + item.time;

                        const status = document.createElement("p");
                        status.textContent = "Status: " + item.status;

                        const details = document.createElement("pre");
                        details.textContent = item.output;

                        card.append(time, status, details);
                        box.appendChild(card);
                    });

                } catch (error) {
                    box.textContent = "History loading failed: " + error;
                }
            }


            async function clearHistory() {
                if (!confirm("Delete all monitoring history?")) {
                    return;
                }

                try {
                    const response = await fetch("/history", {
                        method: "DELETE"
                    });

                    const data = await response.json();

                    if (data.success) {
                        await loadHistory();
                    }

                } catch (error) {
                    alert("Could not clear history: " + error);
                }
            }


            refreshStatus();
            loadHistory();

            setInterval(refreshStatus, 10000);
            setInterval(loadHistory, 30000);

        </script>

    </body>
    </html>
    """


@app.get("/status")
def status():
    return {
        "output": latest_output,
        "last_check": last_check
    }


@app.get("/history")
def get_history():
    return {"history": history}


@app.delete("/history")
def delete_history():
    global history

    history = []
    save_history()

    return {"success": True}


@app.post("/check")
def check_now():
    run_monitor()

    return {
        "output": latest_output,
        "last_check": last_check
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000
    )
