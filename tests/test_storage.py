from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Self

import duckdb
import pytest

from narraitor.storage import (
    IndexBuildStatus,
    IndexConfig,
    ReadOnlyStorage,
    ReadWriteStorage,
    StorageConfig,
    StorageEngine,
    StoredChunk,
)
from narraitor.storage.models import chunk_record_model

EMBEDDING_DIMENSION = 3
TOY_CHUNK_COUNT = 4
TOY_CHUNK_LINK_COUNT = 5
ZERO_DISTANCE_TOLERANCE = 0.000001
EXPECTED_DRAGON_BACKLINK_COUNT = 2


def storage_config(tmp_path: Path) -> StorageConfig:
    return StorageConfig(
        duckdb_path=tmp_path / "narraitor.duckdb",
        lance_dir=tmp_path / "lance",
        embedding_dimension=EMBEDDING_DIMENSION,
    )


def toy_chunks() -> list[StoredChunk]:
    return [
        StoredChunk(
            document_id="creatures/dragon",
            chunk_index=0,
            source="fixture",
            source_uri="fixture://documents/creatures/dragon",
            title="Dragon",
            section_path=["Creatures"],
            text="Dragon fire shout near Whiterun.",
            augmented_text="Dragon fire shout near Whiterun.",
            links=["locations/whiterun"],
            embedding=[1.0, 0.0, 0.0],
        ),
        StoredChunk(
            document_id="creatures/dragon",
            chunk_index=1,
            source="fixture",
            source_uri="fixture://documents/creatures/dragon",
            title="Dragon",
            section_path=["Creatures", "Combat"],
            text="Dragon frost breath and tail swipe tactics.",
            augmented_text="Dragon frost breath and tail swipe tactics.",
            links=["skills/alchemy"],
            embedding=[0.9, 0.1, 0.0],
        ),
        StoredChunk(
            document_id="skills/alchemy",
            chunk_index=0,
            source="fixture",
            source_uri="fixture://documents/skills/alchemy",
            title="Alchemy",
            section_path=["Skills"],
            text="Alchemy potion herb ingredient.",
            augmented_text="Alchemy potion herb ingredient.",
            links=["creatures/dragon"],
            embedding=[0.0, 1.0, 0.0],
        ),
        StoredChunk(
            document_id="lore/dwemer",
            chunk_index=0,
            source="fixture",
            source_uri="fixture://documents/lore/dwemer",
            title="Dwemer",
            section_path=["Lore"],
            text="Dwemer ruin machine tonal architecture.",
            augmented_text="Dwemer ruin machine tonal architecture.",
            links=["creatures/dragon", "skills/alchemy"],
            embedding=[0.0, 0.0, 1.0],
        ),
    ]


def ranked_backlink_chunks() -> list[StoredChunk]:
    def chunk(document_id: str, chunk_index: int, links: list[str]) -> StoredChunk:
        return StoredChunk(
            document_id=document_id,
            chunk_index=chunk_index,
            source="fixture",
            source_uri=f"fixture://documents/{document_id}",
            title=document_id,
            section_path=[],
            text=f"{document_id} chunk {chunk_index}",
            augmented_text=f"{document_id} chunk {chunk_index}",
            links=links,
            embedding=[1.0, 0.0, 0.0],
        )

    return [
        chunk("target", 0, []),
        chunk("source/a", 0, ["target"]),
        chunk("source/a", 1, ["target"]),
        chunk("source/a", 2, ["target"]),
        chunk("source/b", 0, ["target"]),
        chunk("source/b", 1, ["target"]),
        chunk("source/c", 0, ["target"]),
    ]


def test_chunk_record_model_uses_fixed_size_embedding_schema(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    record_model = chunk_record_model(config.embedding_dimension)

    assert record_model.to_arrow_schema().field("embedding").type.list_size == EMBEDDING_DIMENSION
    assert record_model.to_arrow_schema().field("links").name == "links"
    assert len([chunk.to_record(config) for chunk in toy_chunks()]) == TOY_CHUNK_COUNT


def test_chunk_record_rejects_wrong_embedding_dimension(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    bad_chunk = StoredChunk(
        document_id="doc",
        source="test",
        text="Bad vector.",
        augmented_text="Bad vector.",
        embedding=[1.0, 2.0],
    )

    with pytest.raises(ValueError, match="embedding dimension"):
        bad_chunk.to_record(config)


def test_initialize_and_add_chunks_are_readable_from_duckdb(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        with duckdb.connect(":memory:") as connection:
            connection.execute("LOAD lance")
            chunk_count = connection.execute(
                f"SELECT count(*) FROM '{engine.lance_dataset_path.as_posix()}'"
            ).fetchone()
            link_count = connection.execute(
                f"SELECT count(*) FROM '{engine.link_dataset_path.as_posix()}'"
            ).fetchone()
            whiterun_referrers = connection.execute(
                f"""
                SELECT source_document_id, source_chunk_index
                FROM '{engine.link_dataset_path.as_posix()}'
                WHERE target_document_id = 'locations/whiterun'
                """
            ).fetchall()

    assert chunk_count == (TOY_CHUNK_COUNT,)
    assert link_count == (TOY_CHUNK_LINK_COUNT,)
    assert whiterun_referrers == [("creatures/dragon", 0)]


def test_vector_bm25_and_hybrid_search(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())
        engine.build_indexes(IndexConfig(build_vector=False))

        vector_hits = engine.search_vector([1.0, 0.0, 0.0], limit=2)
        bm25_hits = engine.search_bm25("potion", limit=2)
        hybrid_hits = engine.search_hybrid("dragon", [1.0, 0.0, 0.0], limit=2)

    assert vector_hits[0].document_id == "creatures/dragon"
    assert vector_hits[0].chunk_index == 0
    assert vector_hits[0].distance is not None
    assert abs(vector_hits[0].distance) < ZERO_DISTANCE_TOLERANCE
    assert bm25_hits[0].document_id == "skills/alchemy"
    assert bm25_hits[0].chunk_index == 0
    assert bm25_hits[0].augmented_text == "Alchemy potion herb ingredient."
    assert bm25_hits[0].score is not None
    assert hybrid_hits[0].document_id == "creatures/dragon"
    assert hybrid_hits[0].chunk_index == 0
    assert hybrid_hits[0].hybrid_score is not None


def test_get_document_returns_chunks_in_document_order(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        document = engine.get_document("creatures/dragon")
        missing_document = engine.get_document("missing")

    assert document is not None
    assert missing_document is None
    assert document.document_id == "creatures/dragon"
    assert document.source == "fixture"
    assert "augmented_text" not in document.model_dump()
    assert all("augmented_text" not in chunk.model_dump() for chunk in document.chunks)
    assert document.links == ["locations/whiterun", "skills/alchemy"]
    assert [(chunk.document_id, chunk.chunk_index) for chunk in document.backlinks] == [
        ("lore/dwemer", 0),
        ("skills/alchemy", 0),
    ]
    assert set(document.model_dump()["backlinks"][0]) == {
        "document_id",
        "chunk_index",
        "section_path",
    }
    assert [chunk.chunk_index for chunk in document.chunks] == [0, 1]
    assert document.text == (
        "Dragon fire shout near Whiterun.\n\nDragon frost breath and tail swipe tactics."
    )


def test_get_chunk_reads_by_primary_key(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        chunk = engine.get_chunk("creatures/dragon", 1)
        missing_chunk = engine.get_chunk("creatures/dragon", 99)
        missing_document = engine.get_chunk("missing", 0)

    assert chunk is not None
    assert missing_chunk is None
    assert missing_document is None
    assert chunk.document_id == "creatures/dragon"
    assert chunk.chunk_index == 1
    assert "augmented_text" not in chunk.model_dump()
    assert chunk.links == ["skills/alchemy"]
    assert chunk.text == "Dragon frost breath and tail swipe tactics."


def test_get_document_backlinks_limit_controls_reverse_links(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        one_backlink = engine.get_document("creatures/dragon", backlinks_limit=1)
        no_backlinks = engine.get_document("creatures/dragon", backlinks_limit=0)

    assert one_backlink is not None
    assert no_backlinks is not None
    assert [(chunk.document_id, chunk.chunk_index) for chunk in one_backlink.backlinks] == [
        ("lore/dwemer", 0)
    ]
    assert no_backlinks.backlinks == []


def test_get_document_backlinks_are_deduped_and_ranked_by_source_count(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(ranked_backlink_chunks())

        document = engine.get_document("target", backlinks_limit=2)

    assert document is not None
    assert [(chunk.document_id, chunk.chunk_index) for chunk in document.backlinks] == [
        ("source/a", 0),
        ("source/b", 0),
    ]


def test_get_document_records_backlink_stats(tmp_path: Path) -> None:
    telemetry = FakeStorageTelemetry()
    config = storage_config(tmp_path)
    with StorageEngine(config, telemetry=telemetry) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        document = engine.get_document("creatures/dragon", backlinks_limit=10)
        no_backlinks = engine.get_document("creatures/dragon", backlinks_limit=0)

    assert document is not None
    assert no_backlinks is not None
    assert len(document.backlinks) == EXPECTED_DRAGON_BACKLINK_COUNT
    assert no_backlinks.backlinks == []
    assert len(telemetry.observations) == 1
    assert telemetry.observations[0].context == BacklinksContext(
        document_id_length=len("creatures/dragon"),
        backlinks_limit=10,
    )
    assert telemetry.observations[0].entered
    assert telemetry.observations[0].exited
    assert telemetry.observations[0].found_count == EXPECTED_DRAGON_BACKLINK_COUNT
    assert telemetry.returned == [
        (EXPECTED_DRAGON_BACKLINK_COUNT, telemetry.observations[0].context)
    ]


def test_bm25_search_uses_augmented_text_without_changing_point_get_text(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    chunk = StoredChunk(
        document_id="doc",
        source="fixture",
        title="Doc",
        text="Original visible text.",
        augmented_text=(
            "Title: Hidden Search Context\n\nOriginal visible text with cliff racer keyword."
        ),
        embedding=[1.0, 0.0, 0.0],
    )
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks([chunk])
        engine.build_indexes(IndexConfig(build_vector=False))

        hits = engine.search_bm25("cliff racer", limit=1)
        stored = engine.get_chunk("doc", 0)

    assert hits[0].document_id == "doc"
    assert hits[0].augmented_text == chunk.augmented_text
    assert stored is not None
    assert stored.text == "Original visible text."
    assert "augmented_text" not in stored.model_dump()


def test_build_indexes_builds_bm25_and_skips_vector_on_tiny_fixture(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        result = engine.build_indexes()

    assert result.fts.status is IndexBuildStatus.BUILT
    assert result.vector.status is IndexBuildStatus.SKIPPED
    assert result.backlinks.status is IndexBuildStatus.BUILT


def test_vector_index_path_is_exercised_and_reported_on_tiny_fixture(tmp_path: Path) -> None:
    config = storage_config(tmp_path)
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(toy_chunks())

        result = engine.build_indexes(IndexConfig(build_fts=False))

    assert result.fts.status is IndexBuildStatus.SKIPPED
    assert result.vector.status is IndexBuildStatus.SKIPPED
    assert result.backlinks.status is IndexBuildStatus.BUILT
    assert result.vector.message is not None
    assert "Not enough rows" in result.vector.message


def test_storage_engine_satisfies_public_protocols(tmp_path: Path) -> None:
    with StorageEngine(storage_config(tmp_path)) as engine:
        read_only: ReadOnlyStorage = engine
        read_write: ReadWriteStorage = engine

    assert read_only is engine
    assert read_write is engine


@dataclass(frozen=True, slots=True)
class BacklinksContext:
    document_id_length: int
    backlinks_limit: int


class FakeBacklinksObservation:
    def __init__(self, context: BacklinksContext, telemetry: FakeStorageTelemetry) -> None:
        self.context = context
        self._telemetry = telemetry
        self.found_count: int | None = None
        self.entered = False
        self.exited = False

    def __enter__(self) -> Self:
        self.entered = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        del exc_type, exc, traceback
        self.exited = True
        return None

    def backlinks_found(self, count: int) -> None:
        self.found_count = count
        self._telemetry.returned.append((count, self.context))


class FakeStorageTelemetry:
    def __init__(self) -> None:
        self.observations: list[FakeBacklinksObservation] = []
        self.returned: list[tuple[int, BacklinksContext]] = []

    def document_backlinks(
        self,
        *,
        document_id_length: int,
        backlinks_limit: int,
    ) -> FakeBacklinksObservation:
        observation = FakeBacklinksObservation(
            BacklinksContext(
                document_id_length=document_id_length,
                backlinks_limit=backlinks_limit,
            ),
            self,
        )
        self.observations.append(observation)
        return observation
