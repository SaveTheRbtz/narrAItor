import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from click.testing import CliRunner

import narraitor.storage.__main__ as storage_cli
from narraitor.retrieval import RerankCandidate, RerankResult
from narraitor.storage import IndexConfig, StorageConfig, StorageEngine, StoredChunk

DEFAULT_SEARCH_CONTEXT_RANGE = range(10)


def test_storage_cli_get_document_and_search_uses_retrieval_pipeline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = StorageConfig(
        duckdb_path=tmp_path / "narraitor.duckdb",
        lance_dir=tmp_path / "lance",
        embedding_dimension=3,
    )
    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(
            [
                StoredChunk(
                    document_id="doc",
                    source="fixture",
                    source_uri="fixture://documents/doc",
                    title="Doc",
                    text="Original visible text.\nSecond visible line.",
                    augmented_text=(
                        "Hidden daedric keyword. Original visible text.\nSecond visible line."
                    ),
                    links=[f"link-{index:02d}" for index in range(12)],
                    embedding=[1.0, 0.0, 0.0],
                ),
                *[
                    StoredChunk(
                        document_id=f"ref-{index:02d}",
                        source="fixture",
                        source_uri=f"fixture://documents/ref-{index:02d}",
                        title=f"Ref {index:02d}",
                        text=f"Refers to Doc {index:02d}.",
                        augmented_text=f"Refers to Doc {index:02d}.",
                        links=["doc"],
                        embedding=[0.0, 1.0, 0.0],
                    )
                    for index in range(12)
                ],
            ]
        )
        engine.build_indexes(IndexConfig(build_vector=False))

    monkeypatch.setattr(storage_cli, "QwenTextEmbedder", FakeEmbedder)
    monkeypatch.setattr(storage_cli, "QwenReranker", KeywordReranker)
    runner = CliRunner()

    get_result = runner.invoke(
        storage_cli.main,
        [
            "get-document",
            "doc",
            "--duckdb-path",
            str(config.duckdb_path),
            "--lance-dir",
            str(config.lance_dir),
            "--embedding-dimension",
            "3",
        ],
    )
    search_result = runner.invoke(
        storage_cli.main,
        [
            "search",
            "daedric",
            "--mode",
            "bm25",
            "--limit",
            "1",
            "--duckdb-path",
            str(config.duckdb_path),
            "--lance-dir",
            str(config.lance_dir),
            "--embedding-dimension",
            "3",
        ],
    )
    search_json_result = runner.invoke(
        storage_cli.main,
        [
            "search",
            "daedric",
            "--mode",
            "bm25",
            "--limit",
            "1",
            "--jsonl",
            "--duckdb-path",
            str(config.duckdb_path),
            "--lance-dir",
            str(config.lance_dir),
            "--embedding-dimension",
            "3",
        ],
    )
    json_result = runner.invoke(
        storage_cli.main,
        [
            "get-document",
            "doc",
            "--backlinks-limit",
            "0",
            "--jsonl",
            "--duckdb-path",
            str(config.duckdb_path),
            "--lance-dir",
            str(config.lance_dir),
            "--embedding-dimension",
            "3",
        ],
    )

    assert get_result.exit_code == 0, get_result.output
    assert "Original visible text." in get_result.output
    assert "Backlinks:" in get_result.output
    assert "ref-00[0]" in get_result.output
    assert "ref-09[0]" in get_result.output
    assert "ref-10[0]" not in get_result.output
    assert "Hidden daedric" not in get_result.output
    assert search_result.exit_code == 0, search_result.output
    assert "Hidden daedric keyword." in search_result.output
    assert "Original visible text." in search_result.output
    assert "Second visible line." in search_result.output
    assert "fixture://documents/doc" in search_result.output
    assert "link-00" in search_result.output
    assert "link-09" in search_result.output
    assert "link-10" not in search_result.output
    assert "Backlinks" in search_result.output
    assert "ref-00[0]" in search_result.output
    assert "ref-09[0]" in search_result.output
    assert "ref-10[0]" not in search_result.output
    assert search_json_result.exit_code == 0, search_json_result.output
    search_payload = json.loads(search_json_result.output)
    assert len(search_payload["backlinks"]) == len(DEFAULT_SEARCH_CONTEXT_RANGE)
    assert search_payload["backlinks"][0]["document_id"] == "ref-00"
    assert search_payload["backlinks"][-1]["document_id"] == "ref-09"
    assert set(search_payload["backlinks"][0]) == {
        "document_id",
        "chunk_index",
        "section_path",
    }
    assert search_payload["result"]["hit"]["links"] == [
        f"link-{index:02d}" for index in DEFAULT_SEARCH_CONTEXT_RANGE
    ]
    assert json_result.exit_code == 0, json_result.output
    assert '"link-11"' in json_result.output
    assert '"backlinks":[]' in json_result.output


class FakeEmbedder:
    def __init__(self, config: object) -> None:
        del config

    @property
    def dimension(self) -> int:
        return 3

    def embed_query(self, query: str) -> list[float]:
        del query
        return [1.0, 0.0, 0.0]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0] for _text in texts]


class KeywordReranker:
    def __init__(self, config: object) -> None:
        del config

    def rerank(self, query: str, candidates: Sequence[RerankCandidate]) -> list[RerankResult]:
        return [
            RerankResult(
                candidate=candidate,
                relevance_probability=1.0 if query.casefold() in candidate.text.casefold() else 0.1,
            )
            for candidate in candidates
        ]
