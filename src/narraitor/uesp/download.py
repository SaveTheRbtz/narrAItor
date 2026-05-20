"""Fetch UESP MediaWiki dumps."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final

import aiohttp
from pydantic import BaseModel, ConfigDict, HttpUrl, PositiveInt, StringConstraints

DEFAULT_CHUNK_SIZE_BYTES: Final = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS: Final = 60.0
USER_AGENT: Final = "Mozilla/5.0"
SHA256_PATTERN: Final = r"^[a-fA-F0-9]{64}$"

type NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
type Sha256Hex = Annotated[str, StringConstraints(pattern=SHA256_PATTERN, to_lower=True)]


class UespDumpError(RuntimeError):
    """Raised when a UESP dump cannot be fetched or validated."""


class FetchStatus(StrEnum):
    """Final fetch state for a local artifact."""

    ALREADY_PRESENT = "already-present"
    FETCHED = "fetched"


class UespDumpManifest(BaseModel):
    """Source metadata for a UESP dump."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    dump_url: HttpUrl
    dump_filename: NonEmptyStr
    local_path: Path
    content_length_bytes: PositiveInt
    sha256: Sha256Hex


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Details about a completed dump fetch."""

    path: Path
    size_bytes: int
    sha256: Sha256Hex | None
    status: FetchStatus


async def fetch_uesp_dump(
    manifest: UespDumpManifest,
    target_path: Path,
    *,
    refresh: bool = False,
    check_hash: bool = True,
) -> FetchResult:
    """Fetch the UESP dump described by a manifest."""
    if refresh and target_path.exists():
        target_path.unlink()

    target_path.parent.mkdir(parents=True, exist_ok=True)

    expected_length = manifest.content_length_bytes
    expected_sha256 = manifest.sha256
    existing_size = target_path.stat().st_size if target_path.exists() else None
    has_valid_local_file = existing_size == expected_length

    digest: str | None = None
    if has_valid_local_file and check_hash:
        digest = hash_file(target_path)
        has_valid_local_file = digest.lower() == expected_sha256.lower()

    status = FetchStatus.ALREADY_PRESENT
    if not has_valid_local_file:
        await _download_fresh(str(manifest.dump_url), target_path)
        status = FetchStatus.FETCHED

    actual_size = target_path.stat().st_size
    if actual_size != expected_length:
        raise UespDumpError(
            f"Downloaded file length {actual_size} does not match expected {expected_length}."
        )

    if check_hash:
        digest = digest or hash_file(target_path)
        if digest.lower() != expected_sha256.lower():
            raise UespDumpError(
                f"Downloaded file SHA-256 {digest} does not match expected {expected_sha256}."
            )

    return FetchResult(
        path=target_path,
        size_bytes=actual_size,
        sha256=digest,
        status=status,
    )


def hash_file(path: Path) -> str:
    """Return the SHA-256 digest for a file."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


async def _download_fresh(url: str, target_path: Path) -> None:
    part_path = target_path.with_name(f"{target_path.name}.part")
    part_path.unlink(missing_ok=True)

    try:
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=DEFAULT_TIMEOUT_SECONDS)
        async with (
            aiohttp.ClientSession(headers={"User-Agent": USER_AGENT}, timeout=timeout) as session,
            session.get(url) as response,
        ):
            response.raise_for_status()
            with part_path.open("wb") as file:
                async for chunk in response.content.iter_chunked(DEFAULT_CHUNK_SIZE_BYTES):
                    file.write(chunk)

        part_path.replace(target_path)
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        part_path.unlink(missing_ok=True)
        raise UespDumpError(f"Failed to fetch {url}: {exc}") from exc
