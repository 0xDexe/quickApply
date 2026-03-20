from dataclasses import dataclass, field
from abc import ABC, abstractmethod
from typing import Optional
from datetime import datetime

@dataclass
class JobPosting:
    external_id: str
    platform: str
    title: str
    company: str
    url: str
    location: str = ""
    description: str = ""
    score: float = 0.0
    matched: bool = False
    easy_apply: bool = False
    company_careers_url: str = ""
    apply_method: str = ""
    scraped_at: datetime = field(default_factory=datetime.now)

class BaseScraper(ABC):
    def __init__(self, config: dict):
        self.config = config

    @abstractmethod
    async def scrape(self) -> list[JobPosting]:
        pass

    @abstractmethod
    async def setup(self, playwright):
        pass

    @abstractmethod
    async def teardown(self):
        pass
