import asyncio
import random
from playwright.async_api import Playwright, Page
from playwright_stealth import stealth_async
from scrapers.base import BaseScraper, JobPosting
from core.logger import get_logger
from core import database as db

log = get_logger("scraper.handshake")

class HandshakeScraper(BaseScraper):
    def __init__(self, config: dict):
        super().__init__(config)
        self.browser = None
        self.context = None

    async def setup(self, playwright: Playwright):
        self.browser = await playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context(viewport={"width": 1280, "height": 900})
        page = await self.context.new_page()
        await stealth_async(page)
        log.info("Handshake browser context ready")

    async def teardown(self):
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()

    async def scrape(self) -> list[JobPosting]:
        jobs = []
        page = self.context.pages[0] if self.context.pages else await self.context.new_page()

        for url in self.config.get("search_urls", []):
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(random.randint(2000, 4000))

                cards = await page.query_selector_all("[data-hook='jobs-card'], .style__card___")
                for card in cards[:20]:
                    job = await self._parse_card(card, page)
                    if job and not self._already_seen(job.url):
                        jobs.append(job)
                    await asyncio.sleep(random.uniform(0.5, 2))
            except Exception as e:
                log.error(f"Failed scraping handshake {url}: {e}")

            await asyncio.sleep(random.uniform(3, 8))

        log.info(f"Scraped {len(jobs)} jobs from Handshake")
        return jobs

    async def _parse_card(self, card, page: Page) -> JobPosting | None:
        title_el = await card.query_selector("a[data-hook='jobs-card-title'], .style__title___")
        company_el = await card.query_selector("[data-hook='employer-name'], .style__employer___")

        if not title_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else ""
        link = await title_el.get_attribute("href") or ""
        if link and not link.startswith("http"):
            link = f"https://app.joinhandshake.com{link}"

        job_id = link.split("/")[-1].split("?")[0] if link else title

        return JobPosting(
            external_id=str(job_id),
            platform="handshake",
            title=title,
            company=company,
            url=link
        )

    def _already_seen(self, url: str) -> bool:
        row = db.fetch_one("SELECT id FROM jobs WHERE url = ?", (url,))
        return row is not None
