from abc import ABC, abstractmethod
from pathlib import Path


class DatabaseLoader(ABC):
    def __init__(self, *, directory: Path | None = None):
        pass

    @abstractmethod
    def load_schema(self) -> str:
        """Returns the database schema in the format of SQL statement(s)."""
