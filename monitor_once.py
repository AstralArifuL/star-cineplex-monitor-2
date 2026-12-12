
import os
import re
import json
import hashlib
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from email.message import EmailMessage
import smtplib

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

load_dotenv()

TZ = ZoneInfo("Asia/Dhaka")
MOVIE_NAME = os.getenv("MOVIE_NAME", "Avengers: Doomsday")
MOVIE_URL = "https://starcineplex.com/movies/avengers-doomsday"
STATE_FILE = "monitor_state.json"

SENDER = os.getenv("SENDER_EMAIL", "")
PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
RECEIVERS = [
    x.strip()
    for x in os.getenv("RECEIVER_EMAILS", "").split(",")
    if x.strip()
]

BRANCHES = [
    "Bashundhara City",
    "Bangladesh Military Museum",
    "Centrepoint",
    "Finlay Square",
    "Shimanto Shambhar",
    "Shimanto Tower",
    "SKS Tower",
    "Sony Square",
    "Bali Arcade",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("ticket-monitor")


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def send_email(subject, body):
    if not SENDER or not PASSWORD or not RECEIVERS:
        log.error("Email configuration is incomplete.")
        return False

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = SENDER
    message["To"] = ", ".join(RECEIVERS)
    message.set_content(body)

    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, timeout=30
        ) as smtp:
            smtp.login(SENDER, PASSWORD)
            smtp.send_message(message)

        log.info("Notification email sent.")
        return True

    except Exception:
        log.exception("Email sending failed.")
        return False


def blocked_result():
    return {
        "status": "BLOCKED",
        "locations": [],
        "message": (
            "Website security challenge detected. "
            "Availability could not be checked."
        )
    }


def inspect_movie_page():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        try:
            page = browser.new_page()
            page.goto(
                MOVIE_URL,
                wait_until="domcontentloaded",
                timeout=60000
            )
            page.wait_for_timeout(5000)

            title = page.title()
            final_url = page.url

            try:
                text = page.locator("body").inner_text(timeout=10000)
            except Exception:
                text = ""

            lower = text.casefold()
            lower_title = title.casefold()
            lower_url = final_url.casefold()

            blocked_phrases = [
                "verify you are human",
                "access denied",
                "captcha",
                "too many requests",
                "checking your browser",
                "enable javascript and cookies",
                "attention required",
                "cloudflare",
            ]

            if (
                "just a moment" in lower_title
                or "attention required" in lower_title
                or "/cdn-cgi/" in lower_url
                or any(x in lower for x in blocked_phrases)
            ):
                return blocked_result()

            if "avengers" not in lower_title:
                raise RuntimeError(
                    f"Unexpected page title: {title}"
                )

            if "avengers-doomsday" not in lower_url:
                raise RuntimeError(
                    f"Unexpected page URL: {final_url}"
                )

            closed_phrases = [
                "bookings open closer to release",
                "notify me when tickets open",
            ]

            if any(x in lower for x in closed_phrases):
                return {
                    "status": "BOOKING_CLOSED",
                    "locations": [],
                    "message": "Movie page indicates booking is not open."
                }

            booking_phrases = [
                "book now",
                "book tickets",
                "select seats",
                "choose seats",
                "buy tickets",
            ]

            booking_visible = any(
                phrase in lower for phrase in booking_phrases
            )

            if not booking_visible:
                return {
                    "status": "NO_CONFIRMED_BOOKING",
                    "locations": [],
                    "message": "No booking action was confirmed."
                }

            lines = [
                line.strip()
                for line in text.splitlines()
                if line.strip()
            ]

            time_pattern = re.compile(
                r"\b(?:1[0-2]|0?[1-9]):[0-5]\d\s?(?:AM|PM)\b",
                re.IGNORECASE
            )

            locations = []

            for branch in BRANCHES:
                for index, line in enumerate(lines):
                    if branch.casefold() not in line.casefold():
                        continue

                    section = "\n".join(lines[index:index + 15])
                    times = sorted(set(time_pattern.findall(section)))

                    if times:
                        locations.append({
                            "branch": branch,
                            "times": times,
                            "priority": (
                                "PRIMARY"
                                if branch == "Bashundhara City"
                                else "SECONDARY"
                            )
                        })
                        break

            if not locations:
                return {
                    "status": "NO_CONFIRMED_SHOWTIMES",
                    "locations": [],
                    "message": (
                        "Booking text found, but branch showtimes "
                        "were not confirmed."
                    )
                }

            return {
                "status": "BOOKING_OPEN",
                "locations": locations,
                "message": (
                    "Booking action and branch showtimes detected."
                )
            }

        finally:
            browser.close()


def main():
    log.info("Checking %s", MOVIE_NAME)

    try:
        result = inspect_movie_page()
    except Exception as error:
        log.exception("Movie page check failed.")
        print("Status: ERROR")
        print(error)
        return

    print("Status:", result["status"])
    print("Message:", result["message"])
    print(json.dumps(result["locations"], indent=2))

    if result["status"] != "BOOKING_OPEN":
        return

    signature = hashlib.sha256(
        json.dumps(
            result["locations"],
            sort_keys=True
        ).encode("utf-8")
    ).hexdigest()

    state = load_state()

    if state.get("last_alert_signature") == signature:
        log.info("Duplicate notification skipped.")
        return

    body = [
        f"{MOVIE_NAME} - possible booking availability detected.",
        "",
        "Please verify the official booking page:",
        MOVIE_URL,
        "",
    ]

    for location in result["locations"]:
        body.append(
            f'{location["priority"]}: {location["branch"]}'
        )
        body.append(
            "Showtimes: " + ", ".join(location["times"])
        )
        body.append("")

    body.append(
        "Note: Automated detection requires manual confirmation."
    )

    sent = send_email(
        f"{MOVIE_NAME} - Star Cineplex booking detected",
        "\n".join(body)
    )

    if sent:
        state["last_alert_signature"] = signature
        state["last_alert_time"] = datetime.now(TZ).isoformat()
        save_state(state)


if __name__ == "__main__":
    main()
