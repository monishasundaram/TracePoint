import io

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402
from PIL.PngImagePlugin import PngInfo  # noqa: E402

from app.processors import image as image_module  # noqa: E402
from app.processors.common import ProcessingError, ProcessorContext  # noqa: E402
from app.processors.image import ImageProcessor  # noqa: E402


def ctx(name="x.jpg", kind="jpeg"):
    return ProcessorContext(filename=name, detected_type=kind, size_bytes=1, sha256="0" * 64, config={})


def run(tmp_path, data: bytes, name="x.jpg", kind="jpeg"):
    p = tmp_path / "blob"
    p.write_bytes(data)
    return ImageProcessor().process(p, ctx(name, kind))


def meta(result):
    return {(m.namespace, m.key): m for m in result.metadata}


def jpeg_with_exif(size=(800, 600)) -> bytes:
    exif = Image.Exif()
    exif[0x010F] = "TestMake"
    exif[0x0110] = "TestModel"
    exif[0x0131] = "TestSoftware 1.0"
    exif[0x0132] = "2026:01:02 03:04:05"
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def png_bytes(mode="RGB", size=(40, 30), text=None) -> bytes:
    buf = io.BytesIO()
    info = None
    if text:
        info = PngInfo()
        for k, v in text.items():
            info.add_text(k, v)
    Image.new(mode, size).save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def test_jpeg_with_exif_reports_camera_fields_and_absent_ones_explicitly(tmp_path):
    r = run(tmp_path, jpeg_with_exif())
    m = meta(r)
    assert m[("image", "format")].value == "JPEG" and m[("image", "width")].value == 800
    assert m[("image", "height")].value == 600
    assert m[("exif", "present")].presence == "present"
    assert m[("exif", "Make")].value == "TestMake" and m[("exif", "Model")].value == "TestModel"
    assert m[("exif", "Software")].value == "TestSoftware 1.0"
    assert m[("exif", "DateTime")].value == "2026:01:02 03:04:05"
    # tags that are not in the file are recorded as absent, never invented
    for key in ("DateTimeOriginal", "LensModel", "GPS", "OffsetTimeOriginal"):
        assert m[("exif", key)].presence == "absent", key
    assert m[("exif", "DateTimeOriginal")].value == {"reason": "tag not present in EXIF"}
    assert r.summary["has_exif"] is True


def test_image_without_exif_marks_everything_absent_with_reason(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (50, 50)).save(buf, "JPEG")
    m = meta(run(tmp_path, buf.getvalue()))
    assert m[("exif", "present")].presence == "absent"
    assert m[("exif", "Make")].presence == "absent"
    assert m[("exif", "Make")].value == {"reason": "image contains no EXIF block"}
    assert m[("image", "dpi")].presence == "absent"


def test_png_text_chunks_and_dimensions(tmp_path):
    r = run(tmp_path, png_bytes(text={"Author": "Alice", "Comment": "hello"}), "x.png", "png")
    m = meta(r)
    assert m[("image", "format")].value == "PNG"
    assert m[("png.text", "Author")].value == "Alice" and m[("png.text", "Comment")].value == "hello"
    assert m[("exif", "present")].presence == "absent"


def test_preview_is_a_reencoded_bounded_jpeg_without_metadata(tmp_path):
    r = run(tmp_path, jpeg_with_exif((2000, 1000)))
    assert len(r.derived) == 1 and r.derived[0].name == "preview.jpg" and r.derived[0].mime == "image/jpeg"
    with Image.open(io.BytesIO(r.derived[0].data)) as thumb:
        assert thumb.format == "JPEG" and max(thumb.size) <= 640
        assert len(thumb.getexif()) == 0  # camera/GPS metadata is not carried into the preview


def test_transparent_png_preview_flattens_alpha(tmp_path):
    r = run(tmp_path, png_bytes("RGBA", (30, 30)), "x.png", "png")
    with Image.open(io.BytesIO(r.derived[0].data)) as thumb:
        assert thumb.mode == "RGB"


def test_truncated_image_is_reported_as_corrupt(tmp_path):
    data = png_bytes(size=(200, 200))
    with pytest.raises(ProcessingError) as exc:
        run(tmp_path, data[: len(data) // 2], "x.png", "png")
    assert exc.value.code == "CORRUPT_FILE" and not exc.value.unsupported


def test_garbage_after_valid_signature_is_corrupt(tmp_path):
    with pytest.raises(ProcessingError) as exc:
        run(tmp_path, b"\x89PNG\r\n\x1a\n" + b"not really a png at all", "x.png", "png")
    assert exc.value.code == "CORRUPT_FILE"


def test_decompression_bomb_guard_blocks_oversized_images(tmp_path, monkeypatch):
    monkeypatch.setattr(image_module, "_MAX_PIXELS", 10_000)
    for size in ((150, 100), (300, 100)):  # warning zone, then hard-error zone
        with pytest.raises(ProcessingError) as exc:
            run(tmp_path, png_bytes(size=size), "x.png", "png")
        assert exc.value.code == "IMAGE_TOO_LARGE" and exc.value.unsupported