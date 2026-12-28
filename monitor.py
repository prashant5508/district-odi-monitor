import os
import re
import sys
from pathlib import Path
from bs4 import BeautifulSoup
import requests

EVENT_URL = (
    "https://www.district.in/events/"
    "muthoot-fincorp-series-3rd-odi--india-vs-zimbabwe--mumbai-buy-tickets"
)
STATE_FILE = Path("last_state.txt")

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SCRAPER_API_KEY = os.environ.get("SCRAPER_API_KEY", "").strip()
SEND_TEST_ALERT = os.environ.get("SEND_TEST_ALERT", "false").lower() == "true"


def send_telegram(message: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID secret.")
        sys.exit(1)

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    resp = requests.post(
        url,
        json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "disable_web_page_preview": False,
        },
        timeout=20,
    )
    resp.raise_for_status()
    print("Telegram message sent.")


def read_prev_state() -> str:
    if STATE_FILE.exists():
        return STATE_FILE.read_text(encoding="utf-8").strip()
    return ""


def write_state(state: str) -> None:
    STATE_FILE.write_text(state, encoding="utf-8")


def fetch_via_scraperapi():
    """
    Tries ScraperAPI Indian proxies from cheapest to strongest mode:
      1. Standard Indian IP (1-10 credits)
      2. Indian residential proxy (10 credits)
      3. Indian residential proxy + JS render (25 credits)
    ScraperAPI does not charge credits for failed requests.
    """
    if not SCRAPER_API_KEY:
        return "ERROR", "SCRAPER_API_KEY secret is missing in GitHub Settings.", "", "0"

    modes = [
        ("India Standard", {"country_code": "in"}),
        ("India Residential", {"country_code": "in", "premium": "true"}),
        (
            "India Residential + JS",
            {"country_code": "in", "premium": "true", "render": "true"},
        ),
    ]

    last_error = "Unknown error"
    for mode_name, extra_params in modes:
        params = {
            "api_key": SCRAPER_API_KEY,
            "url": EVENT_URL,
            **extra_params,
        }
        try:
            resp = requests.get("https://api.scraperapi.com/", params=params, timeout=70)
            credit_cost = resp.headers.get("sa-credit-cost", "?")
            print(f"[{mode_name}] HTTP {resp.status_code} | Credit cost: {credit_cost}")

            if resp.status_code == 403 and "credits" in resp.text.lower():
                return "ERROR", "ScraperAPI credits exhausted.", mode_name, credit_cost

            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                text = soup.get_text(" ", strip=True)
                lower = text.lower()
                if "wankhede" in lower or "india vs zimbabwe" in lower:
                    return "OK", text, mode_name, credit_cost
                last_error = f"{mode_name} returned HTTP 200 but event text was missing."
            else:
                last_error = f"{mode_name} returned HTTP {resp.status_code}."
        except Exception as exc:
            last_error = f"{mode_name} failed: {exc}"

    return "ERROR", last_error, "None", "0"


def inspect_status(page_text: str):
    lower = page_text.lower()
    match = re.search(r"additional sale 2\.0(.{0,160})", page_text, re.IGNORECASE)
    raw_snippet = match.group(0) if match else page_text[:200]
    snippet = re.sub(r"\s+", " ", raw_snippet).strip()

    still_tba = "date and time to be announced" in lower
    book_live = bool(re.search(r"\b(book tickets|buy tickets|book now)\b", lower))

    if book_live or not still_tba:
        return "CHANGED", snippet

    return "UNCHANGED", snippet


def main() -> None:
    prev_state = read_prev_state()
    fetch_status, payload, mode_used, credit_cost = fetch_via_scraperapi()

    if fetch_status != "OK":
        status, details = "ERROR", payload
    else:
        status, details = inspect_status(payload)

    print(f"Status: {status} | Mode: {mode_used} ({credit_cost} credits) | Details: {details}")

    if status == "CHANGED":
        new_state = f"CHANGED|{details}"
        if new_state != prev_state:
            send_telegram(
                f"🚨 DISTRICT 3RD ODI UPDATED!\n\n{details}\n\n🔗 {EVENT_URL}"
            )
            write_state(new_state)
        elif SEND_TEST_ALERT:
            send_telegram(
                f"✅ Test Alert — Page already updated ({mode_used}, {credit_cost} credits):\n\n{details}\n\n🔗 {EVENT_URL}"
            )

    elif status == "UNCHANGED":
        write_state("UNCHANGED")
        if SEND_TEST_ALERT:
            send_telegram(
                f"✅ District Monitor Working 24/7!\n"
                f"Proxy mode: {mode_used} ({credit_cost} credits/check)\n\n"
                f"Current status:\n{details}\n\n🔗 {EVENT_URL}"
            )
        elif prev_state.startswith("ERROR|"):
            send_telegram(
                f"✅ District monitor recovered ({mode_used})!\nCurrent status:\n{details}"
            )

    else:
        err_state = f"ERROR|{details[:120]}"
        if not prev_state.startswith("ERROR|") or SEND_TEST_ALERT:
            send_telegram(f"⚠️ District Monitor Warning:\n{details}")
        write_state(err_state)


if __name__ == "__main__":
    main()
