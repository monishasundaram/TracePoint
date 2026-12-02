from __future__ import annotations

from app.processors.common import Processor, ProcessingError
from app.processors.csv_proc import CsvProcessor
from app.processors.image import ImageProcessor
from app.processors.json_proc import JsonProcessor
from app.processors.pdf import PdfProcessor
from app.processors.text import TextProcessor

_IMAGE = ImageProcessor()
_PROCESSORS: dict[str, Processor] = {
    "pdf": PdfProcessor(),
    "jpeg": _IMAGE,
    "png": _IMAGE,
    "csv": CsvProcessor(),
    "json": JsonProcessor(),
    "txt": TextProcessor(),
}


def get_processor(detected_type: str) -> Processor:
    processor = _PROCESSORS.get(detected_type)
    if processor is None:
        raise ProcessingError(
            "UNSUPPORTED_TYPE", f"No processor is available for type '{detected_type}'", unsupported=True
        )
    return processor