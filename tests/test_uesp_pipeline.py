import bz2
from collections.abc import Sequence
from pathlib import Path

import duckdb
import pytest
from click.testing import CliRunner

import narraitor.uesp.ingest as uesp_ingest
from narraitor.retrieval import (
    QWEN_EMBEDDING_DIMENSION,
    RerankCandidate,
    RerankResult,
    RetrievalConfig,
    RetrievalPipeline,
)
from narraitor.storage import FetchMode, IndexConfig, StorageConfig, StorageEngine, StoredChunk
from narraitor.uesp.__main__ import main as uesp_main
from narraitor.uesp.chunk import chunk_page
from narraitor.uesp.dump import (
    content_namespaces,
    count_content_pages,
    iter_pages,
    read_namespaces,
)
from narraitor.uesp.models import ChunkingConfig, UespParsedPage, UespSection
from narraitor.uesp.parse import parse_page

SKYRIM_NAMESPACE_ID = 134
USER_TALK_NAMESPACE_ID = 3
EXPECTED_CONTENT_PAGE_COUNT = 2
EXPECTED_SKIPPED_EXISTING_PAGES = 2
EXPECTED_STRIPPED_SMALL_PAGE_COUNT = 2
EXPECTED_DEFAULT_BACKLINK_LIMIT = 10


def test_uesp_parse_streams_namespaces_pages_and_redirects(tmp_path: Path) -> None:
    dump_path = write_tiny_dump(tmp_path)
    namespaces = read_namespaces(dump_path)
    allowed_namespaces = content_namespaces(namespaces)
    allowed_without_skyrim = content_namespaces(namespaces, excluded_namespaces=("skyrim",))
    raw_pages = list(iter_pages(dump_path))
    parsed_page = parse_page(raw_pages[0], namespaces[SKYRIM_NAMESPACE_ID])

    assert SKYRIM_NAMESPACE_ID in allowed_namespaces
    assert SKYRIM_NAMESPACE_ID not in allowed_without_skyrim
    assert SKYRIM_NAMESPACE_ID not in content_namespaces(
        namespaces,
        excluded_namespaces=(str(SKYRIM_NAMESPACE_ID),),
    )
    with pytest.raises(ValueError, match="Unknown namespace"):
        content_namespaces(namespaces, excluded_namespaces=("missing namespace",))
    assert USER_TALK_NAMESPACE_ID not in allowed_namespaces
    assert count_content_pages(dump_path, allowed_namespaces) == EXPECTED_CONTENT_PAGE_COUNT
    assert raw_pages[1].redirect_target == "Skyrim:Dragon"
    assert parsed_page.document_id == "Skyrim:Dragon"
    assert parsed_page.namespace == "Skyrim"
    assert parsed_page.links == [
        "Skyrim:Nord",
        "Skyrim:Whiterun",
        "de:Drache",
        "Skyrim:High_Hrothgar",
    ]
    assert parsed_page.categories == ["Skyrim-Creatures"]
    assert [section.path for section in parsed_page.sections] == [[], ["Combat"]]
    assert [section.links for section in parsed_page.sections] == [
        ["Skyrim:Nord", "Skyrim:Whiterun", "de:Drache"],
        ["Skyrim:High_Hrothgar"],
    ]
    assert "{{Trail|Creatures}}" in parsed_page.sections[0].text
    assert "[[File:SR-creature-Dragon.jpg|thumb|A dragon]]" in parsed_page.sections[0].text
    assert "'''Dragons''' are large reptiles known to the [[Skyrim:Nord|Nords]]." in (
        parsed_page.sections[0].text
    )


def test_uesp_chunking_preserves_original_text_and_adds_augmented_context(tmp_path: Path) -> None:
    page = tiny_parsed_page(tmp_path)

    chunks = chunk_page(
        page,
        ChunkingConfig(target_chars=80, max_chars=120, min_chars=0),
        backlinks=["Skyrim:Guard", "Skyrim:Riverwood"],
    )

    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert ChunkingConfig().max_backlinks == EXPECTED_DEFAULT_BACKLINK_LIMIT
    assert chunks[0].text.startswith("{{Trail|Creatures}}\n[[File:SR-creature-Dragon.jpg")
    assert chunks[0].links == ["Skyrim:Nord", "Skyrim:Whiterun", "de:Drache"]
    assert chunks[0].augmented_text.startswith("Title: Skyrim:Dragon\nSection: Lead")
    assert "Namespace:" not in chunks[0].augmented_text
    assert "Source:" not in chunks[0].augmented_text
    assert "Section: Lead" in chunks[0].augmented_text
    assert "Links:" not in chunks[0].augmented_text
    assert "Categories: Skyrim-Creatures" in chunks[0].augmented_text
    assert "Backlinks: Skyrim:Guard, Skyrim:Riverwood" in chunks[0].augmented_text
    combat_chunk = next(chunk for chunk in chunks if chunk.section_path == ["Combat"])
    assert combat_chunk.links == ["Skyrim:High_Hrothgar"]
    assert "Skyrim:Nord" not in combat_chunk.augmented_text


def test_uesp_chunking_merges_short_final_chunk_instead_of_dropping_it() -> None:
    expected_chunk_count = 2
    max_chars = 160
    min_chars = 80
    final_tail = "C" * 30
    page = UespParsedPage(
        document_id="Skyrim:Chunk_Test",
        title="Skyrim:Chunk Test",
        namespace_id=SKYRIM_NAMESPACE_ID,
        namespace="Skyrim",
        source_uri="https://example.invalid/wiki/Skyrim:Chunk_Test",
        sections=[
            UespSection(
                text=f"{'A' * 90}\n\n{'B' * 90}\n\n{final_tail}",
            )
        ],
    )

    chunks = chunk_page(
        page,
        ChunkingConfig(
            target_chars=100,
            max_chars=max_chars,
            overlap_chars=10,
            min_chars=min_chars,
        ),
    )

    assert len(chunks) == expected_chunk_count
    assert all(len(chunk.text) <= max_chars for chunk in chunks)
    assert len(chunks[-1].text) >= min_chars
    assert final_tail in chunks[-1].text


def test_uesp_chunking_rebalances_short_final_chunk_when_merge_would_overflow() -> None:
    expected_chunk_count = 2
    max_chars = 160
    min_chars = 80
    final_tail = "C" * 30
    page = UespParsedPage(
        document_id="Skyrim:Chunk_Test",
        title="Skyrim:Chunk Test",
        namespace_id=SKYRIM_NAMESPACE_ID,
        namespace="Skyrim",
        source_uri="https://example.invalid/wiki/Skyrim:Chunk_Test",
        sections=[
            UespSection(
                text=f"{'A' * 140}\n\n{final_tail}",
            )
        ],
    )

    chunks = chunk_page(
        page,
        ChunkingConfig(
            target_chars=100,
            max_chars=max_chars,
            overlap_chars=10,
            min_chars=min_chars,
        ),
    )

    assert len(chunks) == expected_chunk_count
    assert all(len(chunk.text) <= max_chars for chunk in chunks)
    assert len(chunks[-1].text) >= min_chars
    assert "A" * 20 in chunks[-1].text
    assert final_tail in chunks[-1].text


def test_uesp_cli_limited_build_rag_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_tiny_dump(tmp_path)
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)
    runner = CliRunner()

    result = runner.invoke(
        uesp_main,
        [
            "build-rag",
            "--dump",
            str(dump_path),
            "--duckdb-path",
            str(tmp_path / "narraitor.duckdb"),
            "--lance-dir",
            str(tmp_path / "lance"),
            "--limit",
            "1",
            "--insert-batch-size",
            "1",
            "--min-article-chars",
            "0",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Pages parsed: 1" in result.output
    assert "Chunks inserted:" in result.output
    assert "Backlinks index: built" in result.output
    assert "UESP backlink prepass" in result.output
    assert "UESP content pages" in result.output


def test_uesp_cli_build_rag_excludes_comma_separated_namespaces(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_tiny_dump(tmp_path, include_oblivion=True)
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)
    runner = CliRunner()

    result = runner.invoke(
        uesp_main,
        [
            "build-rag",
            "--dump",
            str(dump_path),
            "--duckdb-path",
            str(tmp_path / "narraitor.duckdb"),
            "--lance-dir",
            str(tmp_path / "lance"),
            "--exclude-namespaces",
            "Skyrim, User talk",
            "--insert-batch-size",
            "1",
            "--min-article-chars",
            "0",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Pages parsed: 1" in result.output


def test_build_rag_skips_existing_documents_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_tiny_dump(tmp_path)
    duckdb_path = tmp_path / "narraitor.duckdb"
    lance_dir = tmp_path / "lance"
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)

    first = uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        limit=2,
        insert_batch_size=1,
        min_article_chars=0,
        chunking=ChunkingConfig(min_chars=0),
    )
    second = uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        limit=2,
        insert_batch_size=1,
        min_article_chars=0,
        chunking=ChunkingConfig(min_chars=0),
    )

    assert first.chunks_inserted > 0
    assert first.parse.pages_skipped_existing == 0
    assert second.chunks_inserted == 0
    assert second.parse.pages_skipped_existing == EXPECTED_SKIPPED_EXISTING_PAGES


def test_build_rag_reports_backlink_prepass_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_tiny_dump(tmp_path)
    duckdb_path = tmp_path / "narraitor.duckdb"
    lance_dir = tmp_path / "lance"
    backlink_progress: list[int] = []
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)

    uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        limit=1,
        insert_batch_size=1,
        min_article_chars=0,
        chunking=ChunkingConfig(min_chars=0),
        reset=True,
        backlink_progress=backlink_progress.append,
    )

    assert sum(backlink_progress) == EXPECTED_CONTENT_PAGE_COUNT


def test_build_rag_excludes_configured_namespaces(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_tiny_dump(tmp_path, include_oblivion=True)
    duckdb_path = tmp_path / "narraitor.duckdb"
    lance_dir = tmp_path / "lance"
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)

    result = uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        insert_batch_size=1,
        min_article_chars=0,
        excluded_namespaces=("Skyrim",),
        chunking=ChunkingConfig(min_chars=0),
        reset=True,
    )

    with StorageEngine(
        StorageConfig(
            duckdb_path=duckdb_path,
            lance_dir=lance_dir,
            embedding_dimension=QWEN_EMBEDDING_DIMENSION,
        )
    ) as engine:
        skyrim = engine.get_document("Skyrim:Dragon", backlinks_limit=0)
        oblivion = engine.get_document("Oblivion:Kvatch", backlinks_limit=0)

    assert result.parse.pages_parsed == 1
    assert skyrim is None
    assert oblivion is not None


def test_build_rag_skips_articles_below_stripped_symbol_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_filter_dump(tmp_path)
    duckdb_path = tmp_path / "narraitor.duckdb"
    lance_dir = tmp_path / "lance"
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)

    result = uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        insert_batch_size=1,
        reset=True,
    )

    with StorageEngine(
        StorageConfig(
            duckdb_path=duckdb_path,
            lance_dir=lance_dir,
            embedding_dimension=QWEN_EMBEDDING_DIMENSION,
        )
    ) as engine:
        long_article = engine.get_document("Skyrim:Long_Article", backlinks_limit=0)
        small_article = engine.get_document("Skyrim:Small_Stub", backlinks_limit=0)
        link_list = engine.get_document("Skyrim:Link_List", backlinks_limit=0)

    assert result.parse.pages_parsed == 1
    assert result.parse.small_pages_skipped == EXPECTED_STRIPPED_SMALL_PAGE_COUNT
    assert long_article is not None
    assert small_article is None
    assert link_list is None


def test_tiny_uesp_pipeline_retrieves_augmented_chunks(tmp_path: Path) -> None:
    page = tiny_parsed_page(tmp_path)
    chunks = [
        StoredChunk(
            document_id=chunk.document_id,
            chunk_index=chunk.chunk_index,
            source=chunk.source,
            source_uri=chunk.source_uri,
            title=chunk.title,
            section_path=chunk.section_path,
            text=chunk.text,
            augmented_text=chunk.augmented_text,
            links=chunk.links,
            embedding=[float(chunk.chunk_index + 1), 0.0, 0.0],
        )
        for chunk in chunk_page(page, ChunkingConfig(min_chars=0))
    ]
    storage_config = StorageConfig(
        duckdb_path=tmp_path / "narraitor.duckdb",
        lance_dir=tmp_path / "lance",
        embedding_dimension=3,
    )

    with StorageEngine(storage_config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(chunks)
        engine.build_indexes(IndexConfig(build_vector=False))

        results = RetrievalPipeline(
            storage=engine,
            embedder=FakeEmbedder(),
            reranker=KeywordReranker("Whiterun"),
        ).search(
            "Whiterun",
            RetrievalConfig(mode=FetchMode.BM25, candidate_limit=2, return_limit=1),
        )

    assert results[0].hit.document_id == "Skyrim:Dragon"
    assert "Skyrim:Whiterun" in results[0].hit.links
    assert "Whiterun" in results[0].hit.augmented_text


def test_tiny_uesp_build_populates_document_backlinks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_tiny_dump(tmp_path)
    duckdb_path = tmp_path / "narraitor.duckdb"
    lance_dir = tmp_path / "lance"
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)

    uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        insert_batch_size=1,
        min_article_chars=0,
        chunking=ChunkingConfig(min_chars=0),
        reset=True,
    )

    with StorageEngine(
        StorageConfig(
            duckdb_path=duckdb_path,
            lance_dir=lance_dir,
            embedding_dimension=QWEN_EMBEDDING_DIMENSION,
        )
    ) as engine:
        document = engine.get_document("Skyrim:Whiterun")
        whiterun_augmented = _stored_augmented_text(engine, "Skyrim:Whiterun")

    assert document is not None
    assert [(chunk.document_id, chunk.chunk_index) for chunk in document.backlinks] == [
        ("Skyrim:Dragon", 0)
    ]
    assert whiterun_augmented is not None
    assert "Backlinks: Skyrim:Dragon" in whiterun_augmented


def test_build_rag_augmented_backlinks_are_deduped_and_ranked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dump_path = write_backlink_ranking_dump(tmp_path)
    duckdb_path = tmp_path / "narraitor.duckdb"
    lance_dir = tmp_path / "lance"
    monkeypatch.setattr(uesp_ingest, "QwenTextEmbedder", FakeQwenEmbedder)

    uesp_ingest.build_rag(
        dump_path=dump_path,
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        insert_batch_size=1,
        min_article_chars=0,
        chunking=ChunkingConfig(min_chars=0),
        reset=True,
    )

    with StorageEngine(
        StorageConfig(
            duckdb_path=duckdb_path,
            lance_dir=lance_dir,
            embedding_dimension=QWEN_EMBEDDING_DIMENSION,
        )
    ) as engine:
        target_augmented = _stored_augmented_text(engine, "Skyrim:Target")

    assert target_augmented is not None
    backlink_line = next(
        line for line in target_augmented.splitlines() if line.startswith("Backlinks: ")
    )
    assert backlink_line == "Backlinks: Skyrim:Most, Skyrim:Middle, Skyrim:Least"


def tiny_parsed_page(tmp_path: Path) -> UespParsedPage:
    dump_path = write_tiny_dump(tmp_path)
    namespaces = read_namespaces(dump_path)
    return parse_page(next(iter_pages(dump_path)), namespaces[SKYRIM_NAMESPACE_ID])


def _stored_augmented_text(engine: StorageEngine, document_id: str) -> str | None:
    with duckdb.connect(":memory:") as connection:
        connection.execute("LOAD lance")
        row = connection.execute(
            f"""
            SELECT augmented_text
            FROM '{engine.lance_dataset_path.as_posix()}'
            WHERE document_id = ?
            ORDER BY chunk_index
            LIMIT 1
            """,
            [document_id],
        ).fetchone()
    if row is None:
        return None
    return str(row[0])


class FakeEmbedder:
    @property
    def dimension(self) -> int:
        return 3

    def embed_query(self, query: str) -> list[float]:
        del query
        return [1.0, 0.0, 0.0]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(index + 1), 0.0, 0.0] for index, _text in enumerate(texts)]


class FakeQwenEmbedder:
    def __init__(self, config: object) -> None:
        del config

    @property
    def dimension(self) -> int:
        return QWEN_EMBEDDING_DIMENSION

    def embed_query(self, query: str) -> list[float]:
        del query
        return [1.0] * QWEN_EMBEDDING_DIMENSION

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(index + 1)] * QWEN_EMBEDDING_DIMENSION for index, _text in enumerate(texts)]


class KeywordReranker:
    def __init__(self, keyword: str) -> None:
        self._keyword = keyword

    def rerank(self, query: str, candidates: Sequence[RerankCandidate]) -> list[RerankResult]:
        del query
        results = [
            RerankResult(
                candidate=candidate,
                relevance_probability=1.0 if self._keyword in candidate.text else 0.1,
            )
            for candidate in candidates
        ]
        return sorted(results, key=lambda result: result.relevance_probability, reverse=True)


def write_tiny_dump(tmp_path: Path, *, include_oblivion: bool = False) -> Path:
    dump_path = tmp_path / "uesp.xml.bz2"
    oblivion_page = (
        """\
  <page>
    <title>Oblivion:Kvatch</title>
    <ns>136</ns>
    <revision>
      <id>14</id>
      <timestamp>2026-01-05T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
'''Kvatch''' is a city in Cyrodiil.
]]></text>
    </revision>
  </page>
"""
        if include_oblivion
        else ""
    )
    xml = f"""\
<mediawiki>
  <siteinfo>
    <namespaces>
      <namespace key="0" case="first-letter"></namespace>
      <namespace key="3" case="first-letter">User talk</namespace>
      <namespace key="134" case="first-letter">Skyrim</namespace>
      <namespace key="135" case="first-letter">Skyrim talk</namespace>
      <namespace key="136" case="first-letter">Oblivion</namespace>
    </namespaces>
  </siteinfo>
  <page>
    <title>Skyrim:Dragon</title>
    <ns>134</ns>
    <revision>
      <id>10</id>
      <timestamp>2026-01-01T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
{{{{Trail|Creatures}}}}
[[File:SR-creature-Dragon.jpg|thumb|A dragon]]
'''Dragons''' are large reptiles known to the [[Skyrim:Nord|Nords]].
They attack near [[Skyrim:Whiterun|Whiterun]].
[[de:Drache]]

==Combat==
Dragon fire breath is dangerous near [[Skyrim:High Hrothgar]].
[[Category:Skyrim-Creatures]]
]]></text>
    </revision>
  </page>
  <page>
    <title>Skyrim:Dragon Redirect</title>
    <ns>134</ns>
    <redirect title="Skyrim:Dragon" />
    <revision><id>11</id><timestamp>2026-01-02T00:00:00Z</timestamp><text /></revision>
  </page>
  <page>
    <title>User talk:Ignored</title>
    <ns>3</ns>
    <revision><id>12</id><timestamp>2026-01-03T00:00:00Z</timestamp><text>Ignored</text></revision>
  </page>
  <page>
    <title>Skyrim:Whiterun</title>
    <ns>134</ns>
    <revision>
      <id>13</id>
      <timestamp>2026-01-04T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
'''Whiterun''' is a hold capital where [[Skyrim:Dragon|dragons]] may attack.
]]></text>
    </revision>
  </page>
{oblivion_page}
</mediawiki>
"""
    with bz2.open(dump_path, "wt", encoding="utf-8") as file:
        file.write(xml)
    return dump_path


def write_filter_dump(tmp_path: Path) -> Path:
    dump_path = tmp_path / "uesp-filters.xml.bz2"
    long_text = " ".join(
        [
            "'''Long Article''' keeps enough raw wikitext to pass the default article size filter.",
            "It contains real prose about holds, dragons, ruins, guilds, and local history.",
            "The passage is intentionally longer than two hundred and fifty six characters so it",
            "represents a useful retrieval document rather than a tiny wiki stub.",
            "It also links to [[Skyrim:Dragon]] without being only a list of links.",
        ]
    )
    long_template = "{{Infobox|" + ("x" * 400) + "}}"
    link_lines = "\n".join(f"* [[Skyrim:Target {index}]]" for index in range(2))
    xml = f"""\
<mediawiki>
  <siteinfo>
    <namespaces>
      <namespace key="134" case="first-letter">Skyrim</namespace>
    </namespaces>
  </siteinfo>
  <page>
    <title>Skyrim:Long Article</title>
    <ns>134</ns>
    <revision><id>1</id><timestamp>2026-01-01T00:00:00Z</timestamp><text>{long_text}</text></revision>
  </page>
  <page>
    <title>Skyrim:Small Stub</title>
    <ns>134</ns>
    <revision>
      <id>2</id>
      <timestamp>2026-01-01T00:00:00Z</timestamp>
      <text>{long_template} Tiny stub.</text>
    </revision>
  </page>
  <page>
    <title>Skyrim:Link List</title>
    <ns>134</ns>
    <revision><id>3</id><timestamp>2026-01-01T00:00:00Z</timestamp><text>{link_lines}</text></revision>
  </page>
</mediawiki>
"""
    with bz2.open(dump_path, "wt", encoding="utf-8") as file:
        file.write(xml)
    return dump_path


def write_backlink_ranking_dump(tmp_path: Path) -> Path:
    dump_path = tmp_path / "uesp-backlink-ranking.xml.bz2"
    xml = """\
<mediawiki>
  <siteinfo>
    <namespaces>
      <namespace key="134" case="first-letter">Skyrim</namespace>
    </namespaces>
  </siteinfo>
  <page>
    <title>Skyrim:Target</title>
    <ns>134</ns>
    <revision>
      <id>1</id>
      <timestamp>2026-01-01T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
'''Target''' is the destination page used for backlink ranking.
]]></text>
    </revision>
  </page>
  <page>
    <title>Skyrim:Most</title>
    <ns>134</ns>
    <revision>
      <id>2</id>
      <timestamp>2026-01-01T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
The first section links to [[Skyrim:Target]].

==Second==
The second section also links to [[Skyrim:Target]].

==Third==
The third section links to [[Skyrim:Target]] again.
]]></text>
    </revision>
  </page>
  <page>
    <title>Skyrim:Middle</title>
    <ns>134</ns>
    <revision>
      <id>3</id>
      <timestamp>2026-01-01T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
Middle links to [[Skyrim:Target]].

==Second==
Middle links to [[Skyrim:Target]] again.
]]></text>
    </revision>
  </page>
  <page>
    <title>Skyrim:Least</title>
    <ns>134</ns>
    <revision>
      <id>4</id>
      <timestamp>2026-01-01T00:00:00Z</timestamp>
      <text xml:space="preserve"><![CDATA[
Least links to [[Skyrim:Target]] once.
]]></text>
    </revision>
  </page>
</mediawiki>
"""
    with bz2.open(dump_path, "wt", encoding="utf-8") as file:
        file.write(xml)
    return dump_path
