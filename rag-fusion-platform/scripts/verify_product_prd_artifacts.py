from pathlib import Path
import sys
from zipfile import ZipFile

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
DOCX_PATH = (
    Path(sys.argv[1]).resolve()
    if len(sys.argv) > 1
    else ROOT / "docs" / "product" / "rag-fusion-platform-prd-2026-07-16.docx"
)
ASSET_DIR = (
    ROOT
    / "docs"
    / "product"
    / "assets"
    / "rag-fusion-platform-prd-2026-07-16"
)


def verify_diagram_resolution() -> None:
    for name in ("diagram-03.png", "diagram-11.png"):
        path = ASSET_DIR / name
        with Image.open(path) as image:
            width, height = image.size
        assert width >= 2200, f"{name} is only {width}x{height}; expected width >= 2200"


def verify_a4_portrait() -> None:
    with ZipFile(DOCX_PATH) as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
    assert 'w:pgSz w:w="11906" w:h="16838"' in document_xml, (
        "DOCX section is not A4 portrait (11906 x 16838 twips)"
    )
    assert 'w:orient="landscape"' not in document_xml, "DOCX section is still landscape"


if __name__ == "__main__":
    verify_diagram_resolution()
    verify_a4_portrait()
    print("PRD artifact verification passed")
