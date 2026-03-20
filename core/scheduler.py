from apscheduler.schedulers.blocking import BlockingScheduler
from core.logger import get_logger
from core.config import get_config

log = get_logger("scheduler")

def create_scheduler(scrape_fn, apply_fn):
    cfg = get_config()["scheduler"]
    scheduler = BlockingScheduler()

    scheduler.add_job(
        scrape_fn,
        "interval",
        minutes=cfg["scrape_interval_minutes"],
        id="scrape_job",
        next_run_time=None
    )
    scheduler.add_job(
        apply_fn,
        "interval",
        minutes=cfg["apply_interval_minutes"],
        id="apply_job",
        next_run_time=None
    )

    log.info(
        f"Scheduler ready: scrape every {cfg['scrape_interval_minutes']}m, "
        f"apply every {cfg['apply_interval_minutes']}m"
    )
    return scheduler
