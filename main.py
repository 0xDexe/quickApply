import sys
import signal
import asyncio
import argparse
import random
from datetime import datetime
from playwright.async_api import async_playwright

from core.config import load_config, get_config
from core.logger import setup_logger, dump_logs, get_logger
from core import database as db
from core.scheduler import create_scheduler
from scrapers.linkedin import LinkedInScraper
from scrapers.handshake import HandshakeScraper
from scrapers.generic import GenericScraper
from matcher.keyword_matcher import KeywordMatcher
from applicant.form_filler import FormFiller
from applicant.field_cache import stats as cache_stats
from applicant.resume_parser import run as parse_resume

config = load_config()
logger = setup_logger(
    log_dir=config["logging"]["log_dir"],
    level=config["logging"]["level"]
)
log = get_logger("main")

scrapers = []
matcher = KeywordMatcher()
filler = FormFiller()
playwright_instance = None
linkedin_apps_today = 0
company_apps_today = 0
session_start = datetime.now()


async def init_scrapers():
    global playwright_instance
    playwright_instance = await async_playwright().start()
    platforms = config["platforms"]

    if platforms["linkedin"]["enabled"]:
        s = LinkedInScraper(platforms["linkedin"])
        await s.setup(playwright_instance)
        scrapers.append(s)

    if platforms["handshake"]["enabled"]:
        s = HandshakeScraper(platforms["handshake"])
        await s.setup(playwright_instance)
        scrapers.append(s)

    if platforms["generic"]["enabled"]:
        s = GenericScraper(platforms["generic"])
        await s.setup(playwright_instance)
        scrapers.append(s)

    log.info(f"Initialized {len(scrapers)} scraper(s)")


async def teardown_scrapers():
    for s in scrapers:
        try:
            await s.teardown()
        except Exception as e:
            log.warning(f"Teardown error: {e}")
    if playwright_instance:
        await playwright_instance.stop()


async def run_scrape():
    global matcher
    matcher = KeywordMatcher()
    log.info("--- Scrape cycle started ---")
    total_new = 0

    for scraper in scrapers:
        try:
            jobs = await scraper.scrape()
            for job in jobs:
                job = matcher.evaluate(job)
                try:
                    db.execute(
                        """INSERT OR IGNORE INTO jobs
                           (external_id, platform, title, company, location, url,
                            description, score, matched, apply_method, company_careers_url)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (job.external_id, job.platform, job.title, job.company,
                         job.location, job.url, job.description, job.score,
                         int(job.matched), job.apply_method, job.company_careers_url)
                    )
                    total_new += 1
                except Exception:
                    pass
        except Exception as e:
            log.error(f"Scraper {scraper.__class__.__name__} failed: {e}")

    total_jobs = db.fetch_one("SELECT COUNT(*) as c FROM jobs")["c"]
    matched_jobs = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE matched = 1")["c"]
    company_site = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE matched = 1 AND apply_method = 'company_site'")["c"]
    easy_apply = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE matched = 1 AND apply_method = 'linkedin_easy_apply'")["c"]
    log.info(f"Scrape done: {total_new} new | {total_jobs} total | {matched_jobs} matched "
             f"(company_site={company_site}, easy_apply={easy_apply})")


async def run_retrigger():
    blocked = db.fetch_all(
        """SELECT id, url, title, company, platform, apply_method, company_careers_url
           FROM jobs WHERE applied = -2 ORDER BY score DESC"""
    )
    if not blocked:
        log.info("No captcha-blocked jobs to retrigger")
        return

    log.info(f"Retriggering {len(blocked)} captcha-blocked jobs")
    for job in blocked:
        db.execute("UPDATE jobs SET applied = 0 WHERE id = ?", (job["id"],))
        log.info(f"  Reset: [{job['company']}] {job['title']} ({job['apply_method']})")

    log.info("All blocked jobs reset to pending, they will be picked up in the next apply cycle")


async def run_apply():
    global linkedin_apps_today, company_apps_today
    cfg = get_config()
    linkedin_max = cfg["filters"]["linkedin_max_daily"]
    company_max = cfg["filters"]["company_site_max_daily"]

    company_pending = []
    linkedin_pending = []

    if company_apps_today < company_max:
        company_pending = db.fetch_all(
            """SELECT id, url, title, company, platform, apply_method, company_careers_url
               FROM jobs WHERE matched = 1 AND applied IN (0, -2) AND apply_method = 'company_site'
               ORDER BY applied ASC, score DESC LIMIT ?""",
            (company_max - company_apps_today,)
        )

    if linkedin_apps_today < linkedin_max:
        linkedin_pending = db.fetch_all(
            """SELECT id, url, title, company, platform, apply_method, company_careers_url
               FROM jobs WHERE matched = 1 AND applied IN (0, -2) AND apply_method = 'linkedin_easy_apply'
               ORDER BY applied ASC, score DESC LIMIT ?""",
            (linkedin_max - linkedin_apps_today,)
        )

    all_pending = list(company_pending) + list(linkedin_pending)
    if not all_pending:
        log.info(f"No pending jobs (linkedin={linkedin_apps_today}/{linkedin_max}, "
                 f"company={company_apps_today}/{company_max})")
        return

    log.info(f"--- Apply cycle: {len(company_pending)} company site + {len(linkedin_pending)} linkedin ---")

    for job in company_pending:
        if company_apps_today >= company_max:
            break
        await _apply_to_job(job, "company_site")

    for job in linkedin_pending:
        if linkedin_apps_today >= linkedin_max:
            break
        await _apply_to_job(job, "linkedin_easy_apply")


async def _apply_to_job(job, method: str):
    global linkedin_apps_today, company_apps_today

    company = job["company"] or ""
    title = job["title"] or ""
    log.info(f"Applying [{method}]: [{company}] {title}")

    scraper = None
    for s in scrapers:
        if hasattr(s, "context") and s.context:
            scraper = s
            break

    if not scraper:
        log.warning("No active browser context")
        return

    try:
        if method == "company_site" and job["company_careers_url"]:
            result = await filler.apply_company_site(
                scraper.context, job["id"], job["company_careers_url"],
                company=company, title=title
            )
        else:
            page = scraper.context.pages[0] if scraper.context.pages else await scraper.context.new_page()
            await page.goto(job["url"], wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)
            result = await filler.apply_linkedin_easy(
                page, job["id"], company=company, title=title
            )

        if result["status"] == "filled":
            db.execute("UPDATE jobs SET applied = 1 WHERE id = ?", (job["id"],))
            if method == "company_site":
                company_apps_today += 1
            else:
                linkedin_apps_today += 1
            log.info(
                f"Applied: [{company}] {title} via {method} "
                f"(fields={result['fields_filled']}, resume={result['resume_uploaded']}) "
                f"[linkedin={linkedin_apps_today}, company={company_apps_today}]"
            )
        elif result["status"] == "captcha_blocked":
            db.execute("UPDATE jobs SET applied = -2 WHERE id = ?", (job["id"],))
            log.warning(f"CAPTCHA blocked: [{company}] {title} -- retrigger with: python main.py --retrigger")
        else:
            db.execute("UPDATE jobs SET applied = -1 WHERE id = ?", (job["id"],))
            log.warning(f"Apply failed: {result.get('error', 'unknown')}")

    except Exception as e:
        log.error(f"Apply error for job {job['id']}: {e}")
        db.execute("UPDATE jobs SET applied = -1 WHERE id = ?", (job["id"],))

    await asyncio.sleep(random.uniform(3, 8))


def scrape_sync():
    asyncio.get_event_loop().run_until_complete(run_scrape())

def apply_sync():
    asyncio.get_event_loop().run_until_complete(run_apply())


def print_summary():
    elapsed = datetime.now() - session_start
    total = db.fetch_one("SELECT COUNT(*) as c FROM jobs")["c"]
    matched = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE matched = 1")["c"]
    applied = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE applied = 1")["c"]
    failed = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE applied = -1")["c"]
    captcha_blocked = db.fetch_one("SELECT COUNT(*) as c FROM jobs WHERE applied = -2")["c"]
    li_applied = db.fetch_one("SELECT COUNT(*) as c FROM applications WHERE apply_method = 'linkedin_easy_apply'")["c"]
    co_applied = db.fetch_one("SELECT COUNT(*) as c FROM applications WHERE apply_method = 'company_site'")["c"]
    cs = cache_stats()

    log.info("=" * 60)
    log.info("SESSION SUMMARY")
    log.info(f"  Duration:            {str(elapsed).split('.')[0]}")
    log.info(f"  Jobs scraped:        {total}")
    log.info(f"  Jobs matched:        {matched}")
    log.info(f"  Applied (total):     {applied}")
    log.info(f"    LinkedIn Easy:     {li_applied}")
    log.info(f"    Company site:      {co_applied}")
    log.info(f"  Failed:              {failed}")
    log.info(f"  CAPTCHA blocked:     {captcha_blocked}")
    log.info(f"  Today: linkedin={linkedin_apps_today}, company={company_apps_today}")
    log.info(f"  Field cache:         {cs['total_entries']} entries, {cs['total_hits']} hits")
    log.info("=" * 60)


def shutdown(signum=None, frame=None):
    log.info("Shutting down...")
    print_summary()
    asyncio.get_event_loop().run_until_complete(teardown_scrapers())
    db.close()
    dump_logs()
    sys.exit(0)


def main():
    parser = argparse.ArgumentParser(description="QuickApply - automated job application engine")
    parser.add_argument("--parse-resume", action="store_true",
                        help="Parse resume PDF and populate config.yaml")
    parser.add_argument("--parse-resume-overwrite", action="store_true",
                        help="Parse resume and overwrite existing config values")
    parser.add_argument("--scrape-only", action="store_true",
                        help="Run one scrape cycle and exit")
    parser.add_argument("--no-apply", action="store_true",
                        help="Scrape on schedule but never auto-apply")
    parser.add_argument("--retrigger", action="store_true",
                        help="Reset all captcha-blocked jobs back to pending")
    parser.add_argument("--resume", type=str, default=None,
                        help="Path to resume PDF (overrides config)")
    args = parser.parse_args()

    log.info("QuickApply starting")

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    if args.retrigger:
        loop.run_until_complete(run_retrigger())
        db.close()
        dump_logs()
        return

    if args.parse_resume or args.parse_resume_overwrite:
        resume_path = args.resume or config["user"].get("resume_path")
        log.info(f"Parsing resume: {resume_path}")
        result = parse_resume(resume_path, overwrite=args.parse_resume_overwrite)
        if result:
            log.info("Resume parsed and config.yaml updated")
        else:
            log.error("Resume parsing failed")
        if not args.scrape_only and not args.no_apply:
            dump_logs()
            return

    user = config["user"]
    placeholders = {"Your Name", "you@example.com", "+1-555-000-0000"}
    if user.get("name") in placeholders or user.get("email") in placeholders:
        resume_path = args.resume or user.get("resume_path", "")
        from pathlib import Path
        if Path(resume_path).exists():
            log.info("Placeholder user info detected, auto-parsing resume...")
            parse_resume(resume_path, overwrite=False)

    cfg = get_config()
    log.info(f"Config loaded: {len(cfg['keywords']['required'])} required, "
             f"{len(cfg['keywords']['negative'])} negative keywords")
    log.info(f"Limits: linkedin={cfg['filters']['linkedin_max_daily']}/day, "
             f"company_site={cfg['filters']['company_site_max_daily']}/day")

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        loop.run_until_complete(init_scrapers())
    except Exception as e:
        log.error(f"Failed to initialize scrapers: {e}")
        sys.exit(1)

    log.info("Running initial scrape...")
    loop.run_until_complete(run_scrape())

    if args.scrape_only:
        log.info("Scrape-only mode, exiting")
        print_summary()
        loop.run_until_complete(teardown_scrapers())
        db.close()
        dump_logs()
        return

    if not args.no_apply:
        log.info("Running initial apply cycle...")
        loop.run_until_complete(run_apply())

    log.info("Starting scheduler loop (Ctrl+C to stop)")
    if args.no_apply:
        scheduler = create_scheduler(scrape_sync, lambda: None)
    else:
        scheduler = create_scheduler(scrape_sync, apply_sync)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        shutdown()


if __name__ == "__main__":
    main()
