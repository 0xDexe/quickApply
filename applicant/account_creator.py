import asyncio
import random
import json
from playwright.async_api import Page
from core.config import get_config
from core.logger import get_logger
from core import database as db

log = get_logger("account_creator")

ACCOUNT_SCHEMA = """
CREATE TABLE IF NOT EXISTS site_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT UNIQUE NOT NULL,
    email TEXT NOT NULL,
    password TEXT NOT NULL,
    created INTEGER DEFAULT 0,
    login_url TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

def init_table():
    db.get_connection().executescript(ACCOUNT_SCHEMA)

SIGNUP_SELECTORS = [
    'a[href*="signup"]', 'a[href*="sign-up"]', 'a[href*="register"]',
    'a[href*="create-account"]', 'a[href*="createaccount"]',
    'a:has-text("Create account")', 'a:has-text("Sign up")',
    'a:has-text("Register")', 'button:has-text("Create account")',
    'button:has-text("Sign up")', 'a:has-text("Create an account")',
]

LOGIN_SELECTORS = [
    'a[href*="login"]', 'a[href*="signin"]', 'a[href*="sign-in"]',
    'a:has-text("Sign in")', 'a:has-text("Log in")',
    'button:has-text("Sign in")', 'button:has-text("Log in")',
]

class AccountCreator:
    def __init__(self):
        self.config = get_config()
        self.user = self.config["user"]
        init_table()

    def _domain(self, url: str) -> str:
        from urllib.parse import urlparse
        return urlparse(url).netloc.lower().replace("www.", "")

    def get_account(self, url: str) -> dict | None:
        domain = self._domain(url)
        row = db.fetch_one(
            "SELECT email, password, login_url FROM site_accounts WHERE domain = ? AND created = 1",
            (domain,)
        )
        if row:
            return {"email": row["email"], "password": row["password"], "login_url": row["login_url"]}
        return None

    async def ensure_account(self, page: Page, url: str) -> dict | None:
        domain = self._domain(url)
        existing = self.get_account(url)
        if existing:
            log.info(f"Account exists for {domain}")
            return existing

        if not self.config.get("account_creation", {}).get("enabled", False):
            log.info(f"Account creation disabled, skipping {domain}")
            return None

        log.info(f"Attempting account creation on {domain}")
        return await self._create_account(page, url, domain)

    async def _create_account(self, page: Page, url: str, domain: str) -> dict | None:
        from applicant import captcha
        email = self.user["email"]
        password = self.user.get("password_template", "QuickApply2026!")
        name = self.user["name"]

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            check = await captcha.check_page(page)
            if check["blocked"]:
                captcha.notify(
                    "QuickApply: Account creation blocked",
                    f"{domain} - {check['reason']}"
                )
                return None

            needs_login = await self._detect_login_wall(page)
            if not needs_login:
                db.execute(
                    "INSERT OR REPLACE INTO site_accounts (domain, email, password, created, login_url) VALUES (?, ?, ?, 1, ?)",
                    (domain, email, password, url)
                )
                return {"email": email, "password": password, "login_url": url}

            signup_link = None
            for sel in SIGNUP_SELECTORS:
                signup_link = await page.query_selector(sel)
                if signup_link:
                    break

            if not signup_link:
                log.warning(f"No signup link found on {domain}")
                return await self._try_login(page, domain, email, password)

            await signup_link.click()
            await page.wait_for_timeout(3000)

            filled = await self._fill_signup_form(page, name, email, password)
            if not filled:
                log.warning(f"Could not fill signup form on {domain}")
                return None

            submitted = await self._submit_form(page)
            if not submitted:
                log.warning(f"Could not submit signup form on {domain}")
                return None

            await page.wait_for_timeout(3000)

            check = await captcha.check_page(page)
            if check["blocked"]:
                captcha.notify(
                    "QuickApply: Signup verification",
                    f"{domain} needs {check['reason']}"
                )
                if check["reason"] == "verification":
                    await captcha.try_submit_contact(page, email, email)
                return None

            error_indicators = await page.query_selector(
                '.error, .alert-danger, [class*="error"], [role="alert"]'
            )
            if error_indicators:
                error_text = await error_indicators.inner_text()
                if "already" in error_text.lower() or "exists" in error_text.lower():
                    log.info(f"Account already exists on {domain}, trying login")
                    return await self._try_login(page, domain, email, password)
                log.warning(f"Signup error on {domain}: {error_text[:100]}")
                return None

            login_url = page.url
            db.execute(
                "INSERT OR REPLACE INTO site_accounts (domain, email, password, created, login_url) VALUES (?, ?, ?, 1, ?)",
                (domain, email, password, login_url)
            )
            log.info(f"Account created on {domain}")
            return {"email": email, "password": password, "login_url": login_url}

        except Exception as e:
            log.error(f"Account creation failed on {domain}: {e}")
            return None

    async def _detect_login_wall(self, page: Page) -> bool:
        for sel in LOGIN_SELECTORS + SIGNUP_SELECTORS:
            el = await page.query_selector(sel)
            if el:
                return True
        login_form = await page.query_selector('form[action*="login"], form[action*="signin"], input[type="password"]')
        return login_form is not None

    async def _fill_signup_form(self, page: Page, name: str, email: str, password: str) -> bool:
        fields_filled = 0

        field_map = [
            {
                "selectors": ['input[name*="first"], input[id*="first"], input[placeholder*="First"]'],
                "value": name.split()[0] if name else ""
            },
            {
                "selectors": ['input[name*="last"], input[id*="last"], input[placeholder*="Last"]'],
                "value": name.split()[-1] if name and len(name.split()) > 1 else ""
            },
            {
                "selectors": [
                    'input[name*="name"]:not([name*="first"]):not([name*="last"]):not([name*="user"])',
                    'input[id*="name"]:not([id*="first"]):not([id*="last"]):not([id*="user"])',
                    'input[placeholder*="Full name"], input[placeholder*="Your name"]'
                ],
                "value": name
            },
            {
                "selectors": [
                    'input[type="email"]',
                    'input[name*="email"]',
                    'input[id*="email"]',
                    'input[placeholder*="email" i]'
                ],
                "value": email
            },
            {
                "selectors": [
                    'input[type="password"]',
                    'input[name*="password"]',
                    'input[id*="password"]'
                ],
                "value": password,
                "fill_all": True
            },
        ]

        for mapping in field_map:
            for sel in mapping["selectors"]:
                elements = await page.query_selector_all(sel) if mapping.get("fill_all") else []
                single = await page.query_selector(sel) if not mapping.get("fill_all") else None

                targets = elements if mapping.get("fill_all") else ([single] if single else [])
                for el in targets:
                    if el and mapping["value"]:
                        try:
                            await el.click()
                            await el.fill("")
                            await el.type(mapping["value"], delay=random.randint(30, 70))
                            fields_filled += 1
                            break
                        except Exception:
                            continue
                if fields_filled > 0 and not mapping.get("fill_all"):
                    break

        checkboxes = await page.query_selector_all(
            'input[type="checkbox"][name*="terms"], '
            'input[type="checkbox"][name*="agree"], '
            'input[type="checkbox"][name*="consent"], '
            'input[type="checkbox"][name*="tos"], '
            'input[type="checkbox"][name*="privacy"]'
        )
        for cb in checkboxes:
            try:
                if not await cb.is_checked():
                    await cb.check()
            except Exception:
                pass

        log.info(f"Filled {fields_filled} signup fields")
        return fields_filled >= 2

    async def _submit_form(self, page: Page) -> bool:
        submit_selectors = [
            'button[type="submit"]',
            'input[type="submit"]',
            'button:has-text("Create")',
            'button:has-text("Sign up")',
            'button:has-text("Register")',
            'button:has-text("Submit")',
            'button:has-text("Continue")',
        ]
        for sel in submit_selectors:
            btn = await page.query_selector(sel)
            if btn:
                try:
                    await btn.click()
                    return True
                except Exception:
                    continue
        return False

    async def _try_login(self, page: Page, domain: str, email: str, password: str) -> dict | None:
        login_link = None
        for sel in LOGIN_SELECTORS:
            login_link = await page.query_selector(sel)
            if login_link:
                break

        if login_link:
            await login_link.click()
            await page.wait_for_timeout(2000)

        email_field = await page.query_selector(
            'input[type="email"], input[name*="email"], input[id*="email"]'
        )
        pass_field = await page.query_selector('input[type="password"]')

        if not email_field or not pass_field:
            log.warning(f"Login form not found on {domain}")
            return None

        try:
            await email_field.click()
            await email_field.fill("")
            await email_field.type(email, delay=random.randint(30, 70))
            await pass_field.click()
            await pass_field.fill("")
            await pass_field.type(password, delay=random.randint(30, 70))

            submitted = await self._submit_form(page)
            if not submitted:
                return None

            await page.wait_for_timeout(3000)
            login_url = page.url

            db.execute(
                "INSERT OR REPLACE INTO site_accounts (domain, email, password, created, login_url) VALUES (?, ?, ?, 1, ?)",
                (domain, email, password, login_url)
            )
            log.info(f"Logged into {domain}")
            return {"email": email, "password": password, "login_url": login_url}

        except Exception as e:
            log.error(f"Login failed on {domain}: {e}")
            return None
