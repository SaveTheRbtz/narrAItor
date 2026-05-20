import pytest

from narraitor.uesp import UespPageIdError, uesp_document_id, uesp_page_url


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("Skyrim:Alchemy", "Skyrim:Alchemy"),
        ("Skyrim:Adoring Fan", "Skyrim:Adoring_Fan"),
        ("[[Skyrim:Alchemy]]", "Skyrim:Alchemy"),
        ("[[Skyrim:Alchemy|Alchemy]]", "Skyrim:Alchemy"),
        ("[[Skyrim:Alchemy#Ingredients|Ingredients]]", "Skyrim:Alchemy"),
        ("https://en.uesp.net/wiki/Skyrim:Alchemy", "Skyrim:Alchemy"),
        ("https://en.uesp.net/wiki/Skyrim:Adoring_Fan#Dialogue", "Skyrim:Adoring_Fan"),
    ],
)
def test_uesp_document_id_normalizes_page_references(reference: str, expected: str) -> None:
    assert uesp_document_id(reference) == expected


def test_uesp_page_url_uses_document_id() -> None:
    assert uesp_page_url("[[Skyrim:Adoring Fan|Adoring Fan]]") == (
        "https://en.uesp.net/wiki/Skyrim:Adoring_Fan"
    )


def test_uesp_document_id_rejects_non_uesp_urls() -> None:
    with pytest.raises(UespPageIdError, match="UESP wiki URL"):
        uesp_document_id("https://example.com/wiki/Skyrim:Alchemy")
