import os
import re
import sys
from pathlib import Path
import requests
from playwright.sync_api import sync_playwright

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


def fetch_page_text() -> tuple[int | None, str]:
    with sync_playwright() as p:
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ]
        # Use GitHub runner's preinstalled Chrome first; fall back to Playwright Chromium
        try:
            browser = p.chromium.launch(
                channel="chrome",
                headless=True,
                args=launch_args,
            )
        except Exception:
            browser = p.chromium.launch(
                headless=True,
                args=launch_args,
            )

        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 768},
            locale="en-IN",
            timezone_id="Asia/Kolkata",
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )

        page = context.new_page()
        response = page.goto(EVENT_URL, wait_until="domcontentloaded", timeout=45_000)
        status_code = response.status if response else None

        # Wait for React hydration or JS firewall check to settle
        page.wait_for_timeout(5000)
        body_text = page.locator("body").inner_text()
        browser.close()
        return status_code, body_text


def inspect_status(status_code: int | None, page_text: str):
    lower = page_text.lower()

    if "wankhede" not in lower and "india vs zimbabwe" not in lower:
        preview = re.sub(r"\s+", " ", page_text).strip()[:120]
        return (
            "INVALID",
            f"HTTP {status_code} — Event text missing (likely cloud IP block). Preview: {preview}",
        )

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
        status_code, page_text = fetch_page_text()
        status, details = inspect_status(status_code, page_text)
    except Exception as exc:
        status, details = "ERROR", f"Playwright failed: {exc}"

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
            send_telegram(
                f"✅ District monitor recovered (Playwright active)!\nCurrent status:\n{details}\n\n🔗 {EVENT_URL}"
            )
        elif SEND_TEST_ALERT:
            send_telegram(
                f"✅ District Monitor Active!\nCurrent status:\n{details}\n\n🔗 {EVENT_URL}"
            )
        write_state("UNCHANGED")

    else:
        err_state = f"ERROR|{details[:120]}"
        if not prev_state.startswith("ERROR|") or SEND_TEST_ALERT:
            send_telegram(
                f"⚠️ District Monitor Warning ({status}):\n{details}"
            )
        write_state(err_state)


if __name__ == "__main__":
    main()
