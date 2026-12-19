"""Exercise the authenticated reviewer walkthrough on a populated deployment."""
import argparse
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshot", type=Path, help="Save a screenshot of the multi-destination case.")
    args = parser.parse_args()
    origin = os.environ["O2C_PUBLIC_ORIGIN"].rstrip("/")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("O2C_BROWSER_BINARY") or None)
        for user in ("operator", "approver"):
            context = browser.new_context(viewport={"width": 1360, "height": 920})
            page = context.new_page()
            page.goto(origin + "/")
            page.get_by_label("Username").fill(user)
            page.get_by_label("Password").fill(os.environ[f"O2C_{user.upper()}_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_role("heading", name="Order inbox", exact=True)).to_be_visible()
            if user == "operator":
                page.goto(origin + "/emails/E001/")
                expect(page.locator(".proposal")).to_contain_text("$672.00")
                page.goto(origin + "/emails/E005/")
                expect(page.locator(".proposal")).to_have_count(3)
                for location in ("Downtown", "Eastside", "Northgate"):
                    expect(page.get_by_role("heading", name=location, exact=False)).to_be_visible()
                if args.screenshot:
                    args.screenshot.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=args.screenshot)
                page.goto(origin + "/emails/E025/")
                page.get_by_role("link", name="Edit draft").first.click()
                expect(page.get_by_role("heading", name="Edit draft")).to_be_visible()
                page.goto(origin + "/emails/E008/")
                expect(page.locator(".proposal")).to_contain_text("HPS-1405")
                page.goto(origin + "/mailbox/")
                expect(page.locator(".mail-list .delivered_simulated").first).to_be_visible()
                page.goto(origin + "/activity/")
                expect(page.locator(".timeline li").first).to_be_visible()
            else:
                expect(page.locator(".identity")).to_contain_text("Price approver")
                page.get_by_role("link", name="Price review", exact=True).click()
                expect(page.get_by_role("heading", name="Price review", exact=True)).to_be_visible()
            context.close()
        browser.close()
    print("Hosted console passed for both roles, order detail, three ship-tos, draft, audit and mailbox.")


if __name__ == "__main__":
    main()
