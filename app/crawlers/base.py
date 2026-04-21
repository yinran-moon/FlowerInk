from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class CrawlResult:
    items: list["NovelItem"]
    is_demo: bool = False


@dataclass
class NovelItem:
    title: str
    author: str = ""
    category: str = ""
    tags: list[str] = field(default_factory=list)
    description: str = ""
    score: float = 0.0
    word_count: int = 0
    rank_position: int = 0
    url: str = ""


class BaseCrawler(ABC):
    source_name: str = ""

    @abstractmethod
    async def fetch_ranking(self, rank_type: str = "hot") -> CrawlResult:
        ...

    @abstractmethod
    def available_rank_types(self) -> list[dict]:
        ...
