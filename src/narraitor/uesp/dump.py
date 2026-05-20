"""Streaming MediaWiki dump readers for UESP."""

import bz2
import xml.etree.ElementTree as ET
from collections.abc import Container, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Final

from narraitor.uesp.models import UespNamespace, UespRawPage

_INFRASTRUCTURE_NAMES: Final = {
    "media",
    "special",
    "talk",
    "user",
    "uespwiki",
    "file",
    "mediawiki",
    "template",
    "help",
    "category",
    "timedtext",
    "module",
    "gadget",
    "gadget definition",
}
CUSTOM_CONTENT_NAMESPACE_START: Final = 100


def read_namespaces(dump_path: Path) -> dict[int, UespNamespace]:
    """Read namespace declarations from a MediaWiki XML dump."""
    namespaces: dict[int, UespNamespace] = {}
    with bz2.open(dump_path, "rb") as file:
        for event, element in ET.iterparse(file, events=("start", "end")):
            if event == "end" and _local_name(element.tag) == "namespace":
                namespace_id = int(element.attrib["key"])
                name = element.text or ""
                namespaces[namespace_id] = UespNamespace(
                    namespace_id=namespace_id,
                    name=name,
                    case=element.attrib.get("case", ""),
                    is_content=is_default_content_namespace(namespace_id, name),
                )
                element.clear()
            elif event == "end" and _local_name(element.tag) == "namespaces":
                break
    return namespaces


def iter_pages(dump_path: Path) -> Iterator[UespRawPage]:
    """Yield raw pages from a MediaWiki XML dump without retaining prior pages."""
    with bz2.open(dump_path, "rb") as file:
        for _event, element in ET.iterparse(file, events=("end",)):
            if _local_name(element.tag) != "page":
                continue

            redirect = element.find("./{*}redirect")
            revision = element.find("./{*}revision")
            yield UespRawPage(
                title=element.findtext("./{*}title") or "",
                namespace_id=int(element.findtext("./{*}ns") or "0"),
                revision_id=_child_text(revision, "id"),
                timestamp=_child_text(revision, "timestamp"),
                wikitext=_child_text(revision, "text"),
                redirect_target=redirect.attrib.get("title", "") if redirect is not None else "",
            )
            element.clear()


def count_content_pages(dump_path: Path, allowed_namespaces: Container[int]) -> int:
    """Count non-redirect pages in allowed namespaces without parsing page text."""
    count = 0
    with bz2.open(dump_path, "rb") as file:
        for _event, element in ET.iterparse(file, events=("end",)):
            if _local_name(element.tag) != "page":
                continue

            namespace_id = int(element.findtext("./{*}ns") or "0")
            if namespace_id in allowed_namespaces and element.find("./{*}redirect") is None:
                count += 1
            element.clear()
    return count


def content_namespaces(
    namespaces: Mapping[int, UespNamespace],
    *,
    excluded_namespaces: Iterable[str] = (),
) -> set[int]:
    """Return the built-in all-TES content namespace set."""
    content = {namespace.namespace_id for namespace in namespaces.values() if namespace.is_content}
    return content - namespace_ids(namespaces, excluded_namespaces)


def namespace_ids(
    namespaces: Mapping[int, UespNamespace],
    selectors: Iterable[str],
) -> set[int]:
    """Resolve namespace names or ids from user-facing selectors."""
    names = {
        _namespace_selector_name(namespace.name): namespace.namespace_id
        for namespace in namespaces.values()
    }
    ids: set[int] = set()
    for selector in selectors:
        normalized = selector.strip()
        if not normalized:
            continue
        if normalized.isdecimal():
            ids.add(int(normalized))
            continue
        name = _namespace_selector_name(normalized)
        if name not in names:
            raise ValueError(f"Unknown namespace: {selector}")
        ids.add(names[name])
    return ids


def is_default_content_namespace(namespace_id: int, name: str) -> bool:
    """Return whether a namespace belongs in the default all-TES content corpus."""
    normalized = name.casefold()
    if namespace_id < 0:
        return False
    if namespace_id == 0:
        return True
    if namespace_id % 2 == 1 or normalized.endswith(" talk"):
        return False
    if normalized in _INFRASTRUCTURE_NAMES:
        return False
    return namespace_id >= CUSTOM_CONTENT_NAMESPACE_START


def _child_text(element: ET.Element[str] | None, name: str) -> str:
    if element is None:
        return ""
    return element.findtext(f"./{{*}}{name}") or ""


def _local_name(tag: str) -> str:
    return tag.rsplit("}", maxsplit=1)[-1]


def _namespace_selector_name(name: str) -> str:
    if name == "":
        return "main"
    return name.casefold()
