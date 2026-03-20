import asyncio
import random
from pathlib import Path
from playwright.async_api import Playwright, Page
from playwright_stealth import stealth_async
from scrapers.base import BaseScraper, JobPosting
from core.logger import get_logger
from core.config import get_config
from core import database as db

log = get_logger("scraper.linkedin")

class LinkedInScraper(BaseScraper):
    def __init__(self, config: dict):
        super().__init__(config)
        self.browser = None
        self.context = None

    async def setup(self, playwright: Playwright):
        profile = Path(self.config.get("browser_profile", "")).expanduser()
        launch_args = ["--disable-blink-features=AutomationControlled"]

        if profile.exists():
            self.context = await playwright.chromium.launch_persistent_context(
                str(profile),
                headless=True,
                args=launch_args,
                viewport={"width": 1280, "height": 900}
            )
        else:
            self.browser = await playwright.chromium.launch(headless=True, args=launch_args)
            self.context = await self.browser.new_context(
                viewport={"width": 1280, "height": 900}
            )

        page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        await stealth_async(page)
        log.info("LinkedIn browser context ready")

    async def teardown(self):
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()

    async def scrape(self) -> list[JobPosting]:
        jobs = []
        page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        await stealth_async(page)

        for url in self.config.get("search_urls", []):
            try:
                page_jobs = await self._scrape_search_page(page, url)
                jobs.extend(page_jobs)
            except Exception as e:
                log.error(f"Failed scraping {url}: {e}")

            await asyncio.sleep(random.uniform(3, 8))

        log.info(f"Scraped {len(jobs)} jobs from LinkedIn")
        return jobs

    async def _scrape_search_page(self, page: Page, url: str) -> list[JobPosting]:
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(random.randint(2000, 4000))

        cards = await page.query_selector_all(".job-card-container, .jobs-search-results__list-item")
        jobs = []

        for card in cards[:20]:
            try:
                job = await self._parse_card(card, page)
                if job and not self._already_seen(job.url):
                    jobs.append(job)
            except Exception as e:
                log.warning(f"Failed parsing card: {e}")
                continue

            await asyncio.sleep(random.uniform(0.5, 2))

        return jobs

    async def _parse_card(self, card, page: Page) -> JobPosting | None:
        title_el = await card.query_selector(".job-card-list__title, .job-card-container__link")
        company_el = await card.query_selector(".job-card-container__primary-description, .artdeco-entity-lockup__subtitle")
        location_el = await card.query_selector(".job-card-container__metadata-item, .artdeco-entity-lockup__caption")

        if not title_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else ""
        location = (await location_el.inner_text()).strip() if location_el else ""

        link = await title_el.get_attribute("href") or ""
        if not link:
            a_el = await card.query_selector("a")
            if a_el:
                link = await a_el.get_attribute("href") or ""
        if link and not link.startswith("http"):
            link = f"https://www.linkedin.com{link}"

        job_id = link.split("/view/")[-1].split("/")[0].split("?")[0] if "/view/" in link else title

        await card.click()
        await page.wait_for_timeout(random.randint(1500, 3000))

        description = ""
        desc_el = await page.query_selector(".jobs-description__content, .jobs-box__html-content")
        if desc_el:
            description = (await desc_el.inner_text()).strip()

        easy_apply = bool(await page.query_selector(".jobs-apply-button--top-card"))
        company_careers_url = ""
        apply_method = "linkedin_easy_apply" if easy_apply else "linkedin_external"

        if not easy_apply:
            company_careers_url = await self._extract_company_url(page)
            if company_careers_url:
                apply_method = "company_site"
        else:
            prefer_company = get_config()["filters"].get("prefer_company_site", False)
            if prefer_company:
                extracted = await self._extract_company_url(page)
                if extracted:
                    company_careers_url = extracted
                    apply_method = "company_site"

        log.info(f"  [{company}] {title} -> {apply_method}" +
                 (f" ({company_careers_url[:60]})" if company_careers_url else ""))

        return JobPosting(
            external_id=str(job_id),
            platform="linkedin",
            title=title,
            company=company,
            location=location,
            url=link,
            description=description,
            easy_apply=easy_apply,
            company_careers_url=company_careers_url,
            apply_method=apply_method
        )

    async def _extract_company_url(self, page: Page) -> str:
        selectors = [
            'a.jobs-apply-button[href*="http"]',
            '.jobs-apply-button--top-card a[href*="http"]',
            'a[data-control-name="jobdetails_topcard_inapply"][href*="http"]',
        ]
        for sel in selectors:
            el = await page.query_selector(sel)
            if el:
                href = await el.get_attribute("href") or ""
                if href and "linkedin.com" not in href:
                    return href

        apply_btn = await page.query_selector(
            'button.jobs-apply-button, '
            'a.jobs-apply-button'
        )
        if apply_btn:
            tag = await apply_btn.evaluate("e => e.tagName.toLowerCase()")
            if tag == "a":
                href = await apply_btn.get_attribute("href") or ""
                if href and "linkedin.com" not in href:
                    return href

        company_link = await page.query_selector(
            '.jobs-unified-top-card__company-name a, '
            '.job-details-jobs-unified-top-card__company-name a'
        )
        if company_link:
            await company_link.click()
            await page.wait_for_timeout(2000)

            website_el = await page.query_selector(
                '.org-top-card-primary-actions__inner a[href*="http"], '
                'a[data-control-name="top_card_website"]'
            )
            if website_el:
                href = await website_el.get_attribute("href") or ""
                await page.go_back()
                await page.wait_for_timeout(1000)
                if href and "linkedin.com" not in href:
                    return href

            await page.go_back()
            await page.wait_for_timeout(1000)

        return ""

    def _already_seen(self, url: str) -> bool:
        row = db.fetch_one("SELECT id FROM jobs WHERE url = ?", (url,))
        return row is not None
