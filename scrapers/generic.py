import asyncio
import random
from playwright.async_api import Playwright, Page
from playwright_stealth import stealth_async
from scrapers.base import BaseScraper, JobPosting
from core.logger import get_logger
from core import database as db

log = get_logger("scraper.generic")

class GenericScraper(BaseScraper):
    def __init__(self, config: dict):
        super().__init__(config)
        self.browser = None
        self.context = None

    async def setup(self, playwright: Playwright):
        self.browser = await playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context(viewport={"width": 1280, "height": 900})
        log.info("Generic browser context ready")

    async def teardown(self):
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()

    async def scrape(self) -> list[JobPosting]:
        jobs = []
        for site in self.config.get("sites", []):
            try:
                site_jobs = await self._scrape_site(site)
                jobs.extend(site_jobs)
            except Exception as e:
                log.error(f"Failed scraping {site.get('name', 'unknown')}: {e}")
            await asyncio.sleep(random.uniform(3, 8))
        log.info(f"Scraped {len(jobs)} jobs from generic sites")
        return jobs

    async def _scrape_site(self, site: dict) -> list[JobPosting]:
        page = await self.context.new_page()
        await stealth_async(page)
        jobs = []

        try:
            await page.goto(site["url"], wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(random.randint(2000, 4000))

            cards = await page.query_selector_all(site.get("card_selector", ".job-listing"))
            for card in cards[:20]:
                title_el = await card.query_selector(site.get("title_selector", "h3, h2, .title"))
                link_el = await card.query_selector(site.get("link_selector", "a"))
                company = site.get("company_name", "")

                if not title_el:
                    continue

                title = (await title_el.inner_text()).strip()
                link = await link_el.get_attribute("href") if link_el else ""
                if link and not link.startswith("http"):
                    base = site["url"].split("/")[0:3]
                    link = "/".join(base) + link

                if link and not self._already_seen(link):
                    jobs.append(JobPosting(
                        external_id=f"{company}_{title}".replace(" ", "_")[:100],
                        platform="generic",
                        title=title,
                        company=company,
                        url=link
                    ))
                await asyncio.sleep(random.uniform(0.3, 1))
        finally:
            await page.close()

        return jobs

    def _already_seen(self, url: str) -> bool:
        row = db.fetch_one("SELECT id FROM jobs WHERE url = ?", (url,))
        return row is not None
