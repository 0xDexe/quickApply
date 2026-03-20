from scrapers.base import JobPosting
from core.config import get_config
from core.logger import get_logger

log = get_logger("matcher")

class KeywordMatcher:
    def __init__(self):
        cfg = get_config()["keywords"]
        self.required = [k.lower() for k in cfg.get("required", [])]
        self.preferred = [k.lower() for k in cfg.get("preferred", [])]
        self.negative = [k.lower() for k in cfg.get("negative", [])]
        self.min_score = get_config()["filters"]["min_score"]
        self.locations = [loc.lower() for loc in get_config()["filters"].get("locations", [])]

    def score(self, job: JobPosting) -> float:
        text = f"{job.title} {job.description} {job.location}".lower()

        for neg in self.negative:
            if neg in text:
                log.info(f"REJECT [{job.company}] {job.title} -- matched negative '{neg}'")
                return -1.0

        if self.locations:
            loc_match = any(loc in text for loc in self.locations)
            if not loc_match:
                log.info(f"REJECT [{job.company}] {job.title} -- location mismatch")
                return -1.0

        required_hits = sum(1 for kw in self.required if kw in text)
        preferred_hits = sum(1 for kw in self.preferred if kw in text)

        if not self.required:
            required_score = 1.0
        else:
            required_score = required_hits / len(self.required)

        if not self.preferred:
            preferred_score = 0.0
        else:
            preferred_score = preferred_hits / len(self.preferred)

        total = (required_score * 0.7) + (preferred_score * 0.3)
        return round(total, 3)

    def evaluate(self, job: JobPosting) -> JobPosting:
        job.score = self.score(job)
        job.matched = job.score >= self.min_score
        status = "MATCH" if job.matched else "SKIP"
        log.info(f"{status} [{job.company}] {job.title} (score={job.score:.2f})")
        return job
