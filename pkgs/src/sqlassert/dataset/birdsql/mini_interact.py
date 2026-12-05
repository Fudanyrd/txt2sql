from io import StringIO
from pathlib import Path

from sqlassert.dataset.base import DatabaseLoader


class MiniInteractLoader(DatabaseLoader):
    """
    Loader for a BirdSQL's [mini-interact](https://huggingface.co/datasets/birdsql/mini-interact) database.
    """

    def __init__(self, *, directory: Path | None = None):
        self.cwd = directory or Path.cwd()

    def _schema_path(self) -> Path:
        basename = self.cwd.name
        return self.cwd / f"{basename}_schema.txt"

    @staticmethod
    def sanitize_schema_input(fobj, dst: StringIO):
        """
        Comment out `First 3 rows` till the line `...`, which
        causes parsing errors.
        """
        for line in fobj:
            if line.startswith("First 3 rows"):
                dst.write("-- " + line)
                for line in fobj:
                    if line.startswith("..."):
                        dst.write("-- " + line)
                        break
                    dst.write("-- " + line)
            else:
                dst.write(line)

    def load_schema(self) -> str:
        schema_path = self._schema_path()
        with open(schema_path, "r") as fobj:
            dst = StringIO()
            self.sanitize_schema_input(fobj, dst)
            return dst.getvalue()
