from __future__ import annotations

import io
import warnings
from pathlib import Path
from typing import Any

from app.processors.common import (
    DerivedFile, MetaItem, ProcessingError, ProcessingResult, ProcessorContext, absent, present,
)

# Key tags are always reported, as present or as an explicit "absent" row.
_KEY_TAGS = [
    "Make", "Model", "Software", "DateTime", "DateTimeOriginal", "DateTimeDigitized",
    "OffsetTime", "OffsetTimeOriginal", "OffsetTimeDigitized", "LensModel", "Orientation",
]
_EXTRA_TAG_NAMES = {
    0x9010: "OffsetTime", 0x9011: "OffsetTimeOriginal", 0x9012: "OffsetTimeDigitized",
    0xA434: "LensModel",
}
_IFD_POINTERS = {0x8769, 0x8825, 0xA005}  # Exif, GPS, Interop sub-IFD pointers
_SKIP_TAGS = {0x927C, 0x9286}  # MakerNote, UserComment are recorded by size only
_THUMB_MAX = 640
_MAX_PIXELS = 100_000_000
_MAX_PNG_TEXT_KEYS = 50


class ImageProcessor:
    name = "image"
    version = "1"

    def process(self, path: Path, ctx: ProcessorContext) -> ProcessingResult:
        try:
            from PIL import ExifTags, Image, ImageOps
        except ImportError:
            raise ProcessingError(
                "PROCESSOR_UNAVAILABLE", "Pillow is not installed on the server", unsupported=True
            )

        Image.MAX_IMAGE_PIXELS = _MAX_PIXELS
        result = ProcessingResult()
        tag_names = {**_EXTRA_TAG_NAMES, **ExifTags.TAGS}
        gps_names = ExifTags.GPSTAGS

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(path) as probe:
                    probe.verify()  # catches many truncated/corrupt files; invalidates `probe`
                with Image.open(path) as img:
                    img.load()
                    self._extract(img, result, tag_names, gps_names)
                    self._preview(img, result, Image, ImageOps)
        except Image.DecompressionBombError:
            raise ProcessingError(
                "IMAGE_TOO_LARGE",
                f"The image has more than {_MAX_PIXELS:,} pixels and is not decoded for safety",
                unsupported=True,
            )
        except Image.DecompressionBombWarning:
            raise ProcessingError(
                "IMAGE_TOO_LARGE", "The image is too large to decode safely", unsupported=True
            )
        except ProcessingError:
            raise
        except Exception as exc:  # Pillow raises many types for damaged files
            raise ProcessingError(
                "CORRUPT_FILE", f"The image could not be decoded ({type(exc).__name__})"
            )
        return result

    # ------------------------------------------------------------------
    def _extract(self, img: Any, result: ProcessingResult, tag_names: dict, gps_names: dict) -> None:
        w, h = img.size
        meta = result.metadata
        meta += [
            present("image", "format", img.format),
            present("image", "mode", img.mode),
            present("image", "width", w),
            present("image", "height", h),
            present("image", "frames", getattr(img, "n_frames", 1)),
        ]
        dpi = img.info.get("dpi")
        meta.append(present("image", "dpi", list(dpi)) if dpi else absent("image", "dpi", "not recorded in the file"))
        icc = img.info.get("icc_profile")
        meta.append(present("image", "icc_profile_bytes", len(icc)) if icc else absent("image", "icc_profile"))

        recorded: set[str] = set()
        has_exif = False
        try:
            exif = img.getexif()
            has_exif = len(exif) > 0
            if has_exif:
                self._dump_ifd(exif, "exif", tag_names, meta, recorded, skip_pointers=True)
                try:
                    self._dump_ifd(exif.get_ifd(0x8769), "exif", tag_names, meta, recorded)
                except Exception:
                    result.warnings.append("The EXIF sub-block could not be fully parsed.")
                try:
                    gps = exif.get_ifd(0x8825)
                except Exception:
                    gps = {}
                    result.warnings.append("The GPS block could not be parsed.")
                if gps:
                    meta.append(present("exif", "GPS", {"tags": len(gps)}))
                    self._dump_ifd(gps, "exif.gps", gps_names, meta, set())
        except Exception:
            result.warnings.append("EXIF data is present but could not be read.")

        meta.append(present("exif", "present", True) if has_exif else absent("exif", "present", "image contains no EXIF block"))
        reason = "tag not present in EXIF" if has_exif else "image contains no EXIF block"
        for name in _KEY_TAGS:
            if name not in recorded:
                meta.append(absent("exif", name, reason))
        if not any(i.namespace == "exif" and i.key == "GPS" for i in meta):
            meta.append(absent("exif", "GPS", reason))

        text = getattr(img, "text", None)
        if isinstance(text, dict) and text:
            for key in list(text)[:_MAX_PNG_TEXT_KEYS]:
                meta.append(present("png.text", str(key), text[key]))
        result.summary = {"width": w, "height": h, "has_exif": has_exif}

    @staticmethod
    def _dump_ifd(
        ifd: Any, namespace: str, names: dict, meta: list[MetaItem], recorded: set[str],
        skip_pointers: bool = False,
    ) -> None:
        for tag, value in ifd.items():
            if skip_pointers and tag in _IFD_POINTERS:
                continue
            name = names.get(tag, f"Tag_{tag:#06x}")
            if tag in _SKIP_TAGS or (isinstance(value, (bytes, bytearray)) and len(value) > 64):
                size = len(value) if hasattr(value, "__len__") else None
                item = present(namespace, name, {"binary_bytes": size})
            else:
                item = present(namespace, name, value)
            if any(m.namespace == namespace and m.key == name for m in meta):
                continue
            meta.append(item)
            if namespace == "exif":
                recorded.add(name)

    @staticmethod
    def _preview(img: Any, result: ProcessingResult, Image: Any, ImageOps: Any) -> None:
        """Re-encoded thumbnail. EXIF and every other metadata block is dropped by re-encoding,
        so the preview never leaks GPS or camera data."""
        try:
            frame = ImageOps.exif_transpose(img) or img
            if frame.mode in ("RGBA", "LA") or (frame.mode == "P" and "transparency" in frame.info):
                rgba = frame.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.split()[-1])
            else:
                flat = frame.convert("RGB")
            flat.thumbnail((_THUMB_MAX, _THUMB_MAX))
            buf = io.BytesIO()
            flat.save(buf, "JPEG", quality=85, optimize=True)
            result.derived.append(DerivedFile("preview.jpg", buf.getvalue(), "image/jpeg"))
        except Exception as exc:
            result.warnings.append(f"A preview could not be generated ({type(exc).__name__}).")