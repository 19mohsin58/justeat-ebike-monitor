import json
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright


FORM_URL = "https://justeat.it/en/courier/form"
SESSION_PREFIX = "justeat_session_"


def load_config():
    """Load private settings from config.json."""
    try:
        with open("config.json", "r", encoding="utf-8") as file:
            config = json.load(file)

        if not config.get("cities"):
            raise ValueError("config.json must contain a non-empty 'cities' list.")

        return config
    except Exception as exc:
        print(f"Configuration error: {exc}")
        return None


def send_telegram_message(token, chat_id, message):
    if not token or not chat_id:
        print("[Telegram] Missing bot token or chat ID.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {"chat_id": chat_id, "text": message}
    ).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            success = response.status == 200
            print(f"[Telegram] Notification result: HTTP {response.status}")
            return success
    except Exception as exc:
        print(f"[Telegram] Notification failed: {exc}")
        return False


def send_callmebot(phone, apikey, message, make_call=False):
    if not phone or not apikey:
        print("[CallMeBot] Missing phone number or API key.")
        return False

    encoded_message = urllib.parse.quote(message)

    if make_call:
        url = (
            "https://api.callmebot.com/start.php"
            f"?user={urllib.parse.quote(str(phone))}"
            f"&text={encoded_message}&lang=en"
        )
    else:
        url = (
            "https://api.callmebot.com/whatsapp.php"
            f"?phone={urllib.parse.quote(str(phone))}"
            f"&text={encoded_message}"
            f"&apikey={urllib.parse.quote(str(apikey))}"
        )

    try:
        request = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(request, timeout=15) as response:
            success = response.status == 200
            print(f"[CallMeBot] Notification result: HTTP {response.status}")
            return success
    except Exception as exc:
        print(f"[CallMeBot] Notification failed: {exc}")
        return False


def send_notification(message, config):
    """Send through each notification channel enabled in config.json."""
    notifications = config.get("notifications", {})

    telegram = notifications.get("telegram", {})
    if telegram.get("enabled"):
        send_telegram_message(
            telegram.get("bot_token"),
            telegram.get("chat_id"),
            message,
        )

    whatsapp = notifications.get("whatsapp_callmebot", {})
    if whatsapp.get("enabled"):
        send_callmebot(
            whatsapp.get("phone"),
            whatsapp.get("apikey"),
            message,
            make_call=False,
        )

        if whatsapp.get("call_enabled"):
            send_callmebot(
                whatsapp.get("call_phone", whatsapp.get("phone")),
                whatsapp.get("apikey"),
                message[:100],
                make_call=True,
            )


def handle_cookie_banner(page):
    """
    Do not automatically accept or reject website consent choices.
    If a cookie banner blocks the form, the run may need manual review.
    """
    try:
        banner = page.locator("pie-cookie-banner").first
        if banner.count() and banner.is_visible():
            print("[Notice] Cookie banner is visible; no consent choice was made.")
    except Exception:
        pass


def click_button_by_text(page, text):
    selectors = [
        f"button:has-text('{text}')",
        f"[role='button']:has-text('{text}')",
    ]

    for selector in selectors:
        locator = page.locator(selector)
        for index in range(locator.count()):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible() and candidate.is_enabled():
                    label = candidate.inner_text().strip()
                    if len(label) <= 30:
                        candidate.click(timeout=2000)
                        return True
            except Exception:
                continue

    return False


def get_current_step(page):
    checks = [
        (
            "step_1",
            [
                "text=Select the city",
                "text=Select the city in which you want to work",
            ],
        ),
        ("step_2", ["text=Before you become a courier"]),
        ("step_3", ["text=Tell us about yourself"]),
        ("step_3_referral", ["text=Have a referral code"]),
        ("step_4_age", ["text=Are you 18 years old or above"]),
        (
            "step_4_shifts",
            [
                "text=Based on the availability below",
                "text=shifts would you prefer",
            ],
        ),
        (
            "step_4_vehicle_selection",
            ["text=Choose the vehicle you would like to use"],
        ),
    ]

    for step_name, selectors in checks:
        for selector in selectors:
            try:
                if page.locator(selector).first.is_visible():
                    return step_name
            except Exception:
                continue

    try:
        heading = page.locator(
            "h1:has-text('Finish application'), "
            "h2:has-text('Finish application'), "
            "h1:has-text('Finish your application'), "
            "h2:has-text('Finish your application')"
        ).first
        if heading.is_visible():
            return "step_5"
    except Exception:
        pass

    return "unknown"


def click_proceed_and_wait(page, previous_step):
    proceed = page.locator(
        "button:has-text('Proceed'), "
        "button:has-text('Avanti'), "
        "button:has-text('Next')"
    ).first

    try:
        if not proceed.is_visible() or not proceed.is_enabled():
            print("[Navigation] Proceed button is not available.")
            return False

        proceed.click(timeout=5000)

        deadline = time.time() + 10
        while time.time() < deadline:
            page.wait_for_timeout(500)
            current_step = get_current_step(page)
            if current_step != previous_step and current_step != "unknown":
                print(f"[Navigation] Moved from {previous_step} to {current_step}.")
                return True

        print("[Navigation] No step change detected after clicking Proceed.")
    except Exception as exc:
        print(f"[Navigation] Could not proceed: {exc}")

    return False


def fill_personal_details(page, config):
    """
    Fill only the user's supplied contact fields.
    This function does not tick consent boxes or answer optional consent questions.
    """
    info = config.get("personal_info", {})

    fields = [
        (
            "first name",
            "input[name='firstName'], input[id*='firstName'], "
            "input[placeholder*='First name']",
            "first_name",
        ),
        (
            "last name",
            "input[name='lastName'], input[id*='lastName'], "
            "input[placeholder*='Last name']",
            "last_name",
        ),
        (
            "email",
            "input[type='email'], input[name='email']",
            "email",
        ),
        (
            "phone",
            "input[type='tel'], input[name='phone']",
            "phone_number",
        ),
    ]

    for label, selector, config_key in fields:
        value = info.get(config_key)
        if not value:
            print(f"[Details] Missing '{config_key}' in config.json.")
            continue

        try:
            field = page.locator(selector).first
            if field.is_visible() and not field.input_value():
                field.fill(str(value))
                print(f"[Details] Filled {label} field.")
        except Exception as exc:
            print(f"[Details] Could not fill {label}: {exc}")

    # Select Italy (+39) only if a country-code selector is available.
    try:
        phone_field = page.locator(
            "input[type='tel'], input[name='phone']"
        ).first
        country_select = page.locator(
            "select[name*='countryCode'], "
            "select[class*='country'], "
            "select[id*='country']"
        ).first

        if phone_field.is_visible() and country_select.count():
            if country_select.is_visible():
                try:
                    country_select.select_option(label="Italy")
                    print("[Details] Selected Italy as phone country.")
                except Exception:
                    pass
    except Exception:
        pass


def select_city(page, city):
    select = page.locator("select").first

    try:
        if select.is_visible():
            try:
                select.select_option(label=city)
            except Exception:
                select.select_option(value=city)
            return True
    except Exception:
        pass

    try:
        combobox = page.locator(
            "input[role='combobox'], "
            "[aria-haspopup='listbox'], "
            "div[class*='select']"
        ).first

        if combobox.is_visible():
            combobox.click()
            page.wait_for_timeout(700)

            option = page.get_by_role(
                "option",
                name=re.compile(re.escape(city), re.IGNORECASE),
            ).first

            if option.is_visible():
                option.click()
                return True

            combobox.fill(city)
            page.keyboard.press("Enter")
            return True
    except Exception as exc:
        print(f"[City] Could not select {city}: {exc}")

    return False


def select_full_availability(page):
    """Retains the original preference for Full availability where offered."""
    candidates = [
        "text=Full availability",
        "text=Disponibilità totale",
        "text=Tutti i giorni",
    ]

    for selector in candidates:
        try:
            option = page.locator(selector).first
            if option.is_visible():
                option.click()
                print("[Shifts] Selected Full availability.")
                return True
        except Exception:
            continue

    print(
        "[Shifts] Full availability was not found. "
        "No alternative shift preference was selected."
    )
    return False


def is_exact_own_ebike_label(text):
    """Match the exact Just Eat option shown in the user's screenshot."""
    normalized = " ".join(text.lower().split())
    return normalized in {"own e-bike", "own ebike"}


def detect_own_ebike(page, city, config):
    """
    Detect the exact 'Own E-Bike' option.
    Notification only: do not click the option or submit the application.
    """
    selectors = (
        "label, button, [role='button'], [role='radio'], "
        "[role='option'], li, "
        "div[class*='option'], div[class*='card'], "
        "div[class*='vehicle']"
    )

    candidates = page.locator(selectors)
    seen_texts = set()

    for index in range(candidates.count()):
        candidate = candidates.nth(index)

        try:
            if not candidate.is_visible():
                continue

            text = " ".join(candidate.inner_text().split())
            if not text or text in seen_texts:
                continue

            seen_texts.add(text)

            if is_exact_own_ebike_label(text):
                message = (
                    "🚨 JUST EAT E-BIKE OPENING!\n\n"
                    f"City: {city}\n"
                    "Vehicle: Own E-Bike\n\n"
                    "The exact 'Own E-Bike' option is visible. "
                    "Open the Just Eat courier form on your laptop "
                    "and complete the application manually."
                )

                print(f"[MATCH] Exact 'Own E-Bike' option detected in {city}.")
                send_notification(message, config)
                return True

        except Exception:
            continue

    print(f"[No match] Exact 'Own E-Bike' option not found in {city}.")
    return False


def process_flow_for_city(page, city, config):
    print(f"\n[City] Checking {city}...")

    for _ in range(25):
        handle_cookie_banner(page)
        step = get_current_step(page)
        print(f"[Flow] Current step: {step}")

        if step == "step_1":
            if not select_city(page, city):
                print(f"[City] Could not select {city}.")
                return False

            page.wait_for_timeout(1000)
            click_proceed_and_wait(page, step)

        elif step == "step_2":
            # Do not toggle requirement cards automatically.
            # Continue only if the site allows it without changing choices.
            if not click_proceed_and_wait(page, step):
                print(
                    "[Flow] Step 2 needs a user choice or manual review. "
                    "Stopping this city check."
                )
                return False

        elif step == "step_3":
            fill_personal_details(page, config)

            print(
                "[Consent] Consent checkboxes and optional consent "
                "questions have not been changed."
            )

            if not click_proceed_and_wait(page, step):
                print(
                    "[Flow] Personal-details step did not advance. "
                    "A required field or consent choice may need review."
                )
                return False

        elif step == "step_3_referral":
            # Do not answer the referral question automatically.
            print(
                "[Flow] Referral question requires review; "
                "no answer was selected."
            )
            return False

        elif step == "step_4_age":
            # Age confirmation is a personal declaration.
            print(
                "[Flow] Age confirmation requires the applicant's "
                "own action; no answer was selected."
            )
            return False

        elif step == "step_4_shifts":
            if not select_full_availability(page):
                return False

            page.wait_for_timeout(500)
            if not click_proceed_and_wait(page, step):
                return False

        elif step == "step_4_vehicle_selection":
            page.wait_for_timeout(1500)
            return detect_own_ebike(page, city, config)

        elif step == "step_5":
            print(
                "[Flow] The form is on the finish-application step. "
                "This monitor will not submit or modify the application."
            )
            return False

        else:
            page.wait_for_timeout(1000)

    print(f"[Flow] Maximum navigation steps reached for {city}.")
    return False


def run_monitor():
    config = load_config()
    if not config:
        raise SystemExit(1)

    cities = config["cities"]

    print("=" * 58)
    print("       JUST EAT OWN E-BIKE AVAILABILITY MONITOR")
    print("=" * 58)
    print(f"Cities to check: {', '.join(cities)}")
    print("Mode: one pass; notification only; no application submission")
    print("=" * 58)

    # Remove temporary browser profiles left by an interrupted local run.
    for path in Path(".").glob(f"{SESSION_PREFIX}*"):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)

    found_any = False

    with sync_playwright() as playwright:
        for city in cities:
            session_dir = (
                f"{SESSION_PREFIX}"
                f"{re.sub(r'[^a-zA-Z0-9_-]', '_', city)}"
                f"_{int(time.time())}"
            )
            context = None

            try:
                print(f"\n[Browser] Opening a browser for {city}...")

                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=session_dir,
                    headless=True,
                    viewport={"width": 1280, "height": 800},
                    args=[
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                    ],
                )

                page = (
                    context.pages[0]
                    if context.pages
                    else context.new_page()
                )

                page.goto(
                    FORM_URL,
                    wait_until="domcontentloaded",
                    timeout=60000,
                )
                page.wait_for_timeout(3000)

                detected = process_flow_for_city(page, city, config)
                if detected:
                    found_any = True

            except Exception as exc:
                print(f"[Error] Check failed for {city}: {exc}")

            finally:
                if context:
                    context.close()

                shutil.rmtree(session_dir, ignore_errors=True)

    if found_any:
        print("\n[Result] Own E-Bike option detected in at least one city.")
    else:
        print("\n[Result] No exact Own E-Bike option detected in this pass.")

    print("[Done] This monitoring run has finished.")


if __name__ == "__main__":
    run_monitor()
