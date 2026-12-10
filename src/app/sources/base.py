"""Contract of an application source: its part of a run's result and its summary line."""

from abc import abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass

from scraper import HttpAdapter


@dataclass(frozen=True, slots=True)
class SectionRequest:
    """What a run asks of every source: the term to look up and how many details to read."""

    term: str
    details: int


def as_mapping(value: object) -> Mapping[str, object] | None:
    """Return the value when it is a mapping, else None."""
    return value if isinstance(value, Mapping) else None


def as_list(value: object) -> list[object]:
    """Return the value when it is a list, else an empty list."""
    return value if isinstance(value, list) else []


class SourceAdapter(HttpAdapter):
    """An adapter the application's run can use: it builds its source's section of a result."""

    @abstractmethod
    async def section(self, request: SectionRequest) -> dict[str, object]:
        """Make the run's calls into the source and return its section of the result.

        Integer values count facts and show in the trace; the rest is sample items.
        """

    @staticmethod
    @abstractmethod
    def describe(section: Mapping[str, object]) -> str:
        """Summarize a section this source built on one line."""
