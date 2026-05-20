"""Typed boundary for the untyped LanceDB package."""
# pyright: reportMissingTypeStubs=false

from pathlib import Path
from typing import Protocol, cast

import lancedb
from lancedb.pydantic import LanceModel


class LanceTable(Protocol):
    """LanceDB table operations used by the storage engine."""

    def add(self, data: list[dict[str, object]]) -> object: ...

    def create_index(self, **kwargs: object) -> object: ...

    def create_fts_index(self, field_names: str, **kwargs: object) -> object: ...

    def create_scalar_index(self, column: str, **kwargs: object) -> object: ...


class LanceConnection(Protocol):
    """LanceDB connection operations used by the storage engine."""

    def create_table(self, name: str, *, schema: type[LanceModel], mode: str) -> LanceTable: ...

    def open_table(self, name: str) -> LanceTable: ...


def connect_lancedb(uri: Path) -> LanceConnection:
    """Connect to LanceDB through the small typed surface used by this package."""
    return cast(LanceConnection, lancedb.connect(uri))
