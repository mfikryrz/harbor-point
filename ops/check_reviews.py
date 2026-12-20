"""Read-only browser regression for a populated reviewer deployment. Only sign-in and sign-out use POST."""

import asyncio
import os
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

WIDTHS = (1280, 768, 390, 360, 320)


async def inspect(context, origin, role):
    disallowed = []
    errors = []
    links = set()

    async def gate(route):
        request = route.request
        url = urlsplit(request.url)
        if url.netloc != urlsplit(origin).netloc or (
            request.method not in ("GET", "HEAD") and url.path not in ("/login/", "/logout/")
        ):
            disallowed.append((request.method, url.path))
            await route.abort()
        else:
            await route.continue_()

    await context.route("**/*", gate)
    page = await context.new_page()
    await page.goto(origin + "/login/")
    await page.get_by_label("Username").fill(role)
    await page.get_by_label("Password").fill(os.environ[f"O2C_{role.upper()}_PASSWORD"])
    await page.get_by_role("button", name="Sign in").click()
    await expect(page.locator("h1")).to_have_text("Email simulator" if role == "tester" else "Order inbox")
    semaphore = asyncio.Semaphore(3)

    async def visit(path):
        async with semaphore:
            tab = await context.new_page()
            tab.on("pageerror", lambda e: errors.append((path, str(e))))
            try:
                response = await tab.goto(origin + path, wait_until="domcontentloaded")
                assert response.ok and urlsplit(tab.url).path != "/login/", (path, response.status)
                await expect(tab.locator("h1")).to_be_visible()
                if path.startswith("/tester/"):
                    await expect(tab.locator(".primary a")).to_have_count(3)
                    await expect(tab.locator(".primary a:not([href^='/tester/'])")).to_have_count(0)
                    if path == "/tester/new/?copy=E036":
                        await expect(tab.locator("#id_sender")).to_have_value("maria@bluefinbistro.example")
                        await expect(tab.locator("#id_subject")).to_have_value("The usual please")
                    if path == "/tester/emails/?state=pack":
                        await expect(tab.locator("h2 .count")).to_have_text("40")
                if path == "/mailbox/":
                    await expect(tab.locator("textarea")).to_have_count(0)
                if path == "/controls/":
                    await expect(tab.get_by_text("Pause flow", exact=True)).to_have_count(
                        4 if role == "approver" else 0
                    )
                if path.startswith("/emails/"):
                    await expect(tab.locator("#source-" + path.split("/")[2])).to_have_count(1)
                    links.update(
                        await tab.locator("a[href^='/orders/'],a[href*='/edit/']").evaluate_all(
                            "els=>els.map(a=>a.pathname+a.search)"
                        )
                    )
                    if path == "/emails/E036/":
                        await expect(tab.locator(".comparison .varies")).to_contain_text("4 CS")
                        if await tab.locator(".compose").count():
                            await tab.locator(".compose summary").click()
                            content = await tab.get_by_label("Question for the buyer").input_value()
                            assert all(
                                term in content for term in ("Maria", "SO-24053", "SO-24054", "Friday")
                            )
                    if path == "/emails/E026/":
                        await expect(tab.locator(".proposal")).to_contain_text("5 boxes")
                    if path == "/emails/E024/":
                        await expect(tab.locator(".proposal")).to_contain_text("$70.00")
                    if path == "/emails/E010/":
                        await expect(tab.locator(".proposal")).to_contain_text("SO-24040")
                if path.endswith("from_order=SO-24054"):
                    await expect(tab.locator("[data-grand-total]")).to_have_text("$1,418.00")
                for width in WIDTHS:
                    await tab.set_viewport_size({"width": width, "height": 850})
                    assert await tab.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), (
                        path,
                        width,
                    )
            finally:
                await tab.close()

    menus = ["/", "/controls/", "/pricing/", "/mailbox/", "/activity/", "/?state=answered", "/?state=waiting"]
    emails = range(1, 41) if role == "operator" else (24, 25, 36)
    paths = menus + [f"/emails/E{i:03d}/" for i in emails]
    if role == "tester":
        paths = [
            "/tester/", "/tester/?state=waiting", "/tester/?state=answered",
            "/tester/emails/?state=pack", "/tester/emails/?state=tests", "/tester/new/",
            "/tester/emails/?q=E036", "/tester/new/?copy=E036",
        ]
    try:
        for batch in (paths, links):
            results = await asyncio.gather(*(visit(path) for path in sorted(batch)), return_exceptions=True)
            failures = [result for result in results if isinstance(result, BaseException)]
            if failures:
                raise failures[0]
            print(role, len(batch), "paths passed at", WIDTHS, flush=True)
        assert not errors and not disallowed, (errors, disallowed)
    finally:
        await page.get_by_role("button", name="Sign out").click()
        await expect(page.get_by_label("Username")).to_be_visible()


async def main():
    origin = os.environ["O2C_PUBLIC_ORIGIN"].rstrip("/")
    expect.set_options(timeout=15000)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="chromium", executable_path=os.getenv("O2C_BROWSER_BINARY")
        )
        roles = ["operator", "approver"]
        if os.getenv("O2C_TESTER_PASSWORD"):
            roles.append("tester")
        for role in roles:
            context = await browser.new_context()
            await inspect(context, origin, role)
            await context.close()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
