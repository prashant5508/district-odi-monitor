import os
import re
import sys
from pathlib import Path
from bs4 import BeautifulSoup
import requests
from curl_cffi import requests as cffi_requests

EVENT_URL = (
    "https://www.district.in/events/"
    "muthoot-fincorp-series-3rd-odi--india-vs-zimbabwe--mumbai-buy-tickets"
)
STATE_FILE = Path("last_state.txt")

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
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


def fetch_page_text() -> str:
    resp = cffi_requests.get(
        EVENT_URL,
        impersonate="chrome",
        headers={"Cache-Control": "no-cache", "Accept-Language": "en-IN,en;q=0.9"},
        timeout=25,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    return soup.get_text(" ", strip=True)


def inspect_status(page_text: str):
    lower = page_text.lower()

    if "wankhede" not in lower and "india vs zimbabwe" not in lower:
        return "INVALID", "Event text missing (possible bot challenge or JS-only page)."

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

    try:
        page_text = fetch_page_text()
        status, details = inspect_status(page_text)
    except Exception as exc:
        status, details = "ERROR", f"Request failed: {exc}"

    print(f"Status: {status} | Details: {details}")

    if status == "CHANGED":
        new_state = f"CHANGED|{details}"
        if new_state != prev_state:
            send_telegram(
                f"🚨 DISTRICT 3RD ODI UPDATED!\n\n{details}\n\n🔗 {EVENT_URL}"
            )
            write_state(new_state)
        elif SEND_TEST_ALERT:
            send_telegram(
                f"✅ Test Alert — Page already updated:\n\n{details}\n\n🔗 {EVENT_URL}"
            )

    elif status == "UNCHANGED":
        if prev_state.startswith("ERROR|"):
            send_telegram("✅ District monitor recovered. Sale is still TBA.")
        write_state("UNCHANGED")
        if SEND_TEST_ALERT:
            send_telegram(
                f"✅ District Monitor Active!\nCurrent status:\n{details}\n\n🔗 {EVENT_URL}"
            )

    else:
        # INVALID or ERROR — alert once so you know if cloud IPs get blocked
        err_state = f"ERROR|{details[:120]}"
        if not prev_state.startswith("ERROR|") or SEND_TEST_ALERT:
            send_telegram(
                f"⚠️ District Monitor Warning ({status}):\n{details}\n\n"
                "If this persists, GitHub's cloud IP may need Playwright headless mode."
            )
        write_state(err_state)


if __name__ == "__main__":
    main()
