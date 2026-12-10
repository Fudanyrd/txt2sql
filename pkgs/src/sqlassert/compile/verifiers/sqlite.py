from typing import ClassVar

from sqlassert.compile.verifiers.base import Verifier


class SQLiteVerifier(Verifier):
    _INT_TYPES: ClassVar[set[str]] = {
        *Verifier._INT_TYPES,
        "LONG",
    }
