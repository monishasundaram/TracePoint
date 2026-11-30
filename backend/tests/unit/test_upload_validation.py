import json

import pytest

from app.security.upload_validation import (
    UploadRejected, mime_warning, safe_display_filename, sniff_binary, validate_upload,
)

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def check(tmp_path, name, content, mime=None):
    p = tmp_path / "upload.part"
    p.write_bytes(content)
    return validate_upload(safe_display_filename(name), mime, p, len(content))


def reject(tmp_path, name, content, mime=None):
    with pytest.raises(UploadRejected) as exc:
        check(tmp_path, name, content, mime)
    return exc.value


def test_valid_files_of_every_supported_type(tmp_path):
    assert check(tmp_path, "a.pdf", PDF).detected_type == "pdf"
    assert check(tmp_path, "a.png", PNG).detected_type == "png"
    assert check(tmp_path, "a.JPG", JPG).detected_type == "jpeg"
    assert check(tmp_path, "a.jpeg", JPG).detected_type == "jpeg"
    assert check(tmp_path, "notes.txt", "héllo wörld\n".encode()).detected_type == "txt"
    assert check(tmp_path, "log.csv", b"ts,user\n2026-01-01T00:00:00Z,alice\n").detected_type == "csv"
    assert check(tmp_path, "d.json", b'{"a": [1, 2]}').detected_type == "json"
    assert check(tmp_path, "d.jsonl", b'{"a":1}\n\n{"a":2}\n').detected_type == "json"


def test_empty_file_rejected(tmp_path):
    assert reject(tmp_path, "a.txt", b"").code == "EMPTY_FILE"


def test_unsupported_extension_rejected_with_415(tmp_path):
    for name in ("run.exe", "a.zip", "noext", "x.tar.gz", "doc.docx", "s.ps1"):
        err = reject(tmp_path, name, b"hello")
        assert err.code == "UNSUPPORTED_FILE_TYPE" and err.status_code == 415


def test_binary_signature_must_match_extension(tmp_path):
    assert reject(tmp_path, "a.png", PDF).code == "FILE_SIGNATURE_MISMATCH"
    assert reject(tmp_path, "a.pdf", PNG).code == "FILE_SIGNATURE_MISMATCH"
    assert reject(tmp_path, "a.jpg", b"not a jpeg at all").code == "FILE_SIGNATURE_MISMATCH"
    assert reject(tmp_path, "a.pdf", b"MZ\x90\x00\x03\x00\x00\x00").code == "FILE_SIGNATURE_MISMATCH"


def test_text_extension_with_binary_content_rejected(tmp_path):
    assert reject(tmp_path, "a.txt", PDF).code == "FILE_SIGNATURE_MISMATCH"
    assert reject(tmp_path, "a.csv", PNG).code == "FILE_SIGNATURE_MISMATCH"
    assert reject(tmp_path, "a.txt", b"MZ\x90\x00\x03\x00\x00\x00 binary").code == "INVALID_TEXT_ENCODING"


def test_nul_bytes_rejected_even_across_chunk_boundaries(tmp_path):
    big = b"a" * (1024 * 1024 + 10) + b"\x00" + b"b" * 10
    assert reject(tmp_path, "a.txt", big).code == "INVALID_TEXT_ENCODING"


def test_non_utf8_text_rejected(tmp_path):
    assert reject(tmp_path, "a.txt", "hello".encode("utf-16")).code == "INVALID_TEXT_ENCODING"
    assert reject(tmp_path, "a.txt", b"caf\xe9 latin-1").code == "INVALID_TEXT_ENCODING"


def test_multibyte_character_split_by_chunk_boundary_is_accepted(tmp_path):
    content = b"a" * (1024 * 1024 - 1) + "é".encode() + b"tail"
    assert check(tmp_path, "a.txt", content).detected_type == "txt"


def test_utf8_bom_is_tolerated(tmp_path):
    assert check(tmp_path, "a.txt", b"\xef\xbb\xbfhello").detected_type == "txt"
    assert check(tmp_path, "a.json", b'\xef\xbb\xbf{"a":1}').detected_type == "json"


def test_invalid_json_rejected_with_position(tmp_path):
    err = reject(tmp_path, "a.json", b'{"a": }')
    assert err.code == "INVALID_JSON" and "line 1" in err.message
    assert reject(tmp_path, "a.json", b"").code == "EMPTY_FILE"
    assert reject(tmp_path, "a.json", b"   ").code == "INVALID_JSON"


def test_invalid_jsonl_reports_line_number(tmp_path):
    err = reject(tmp_path, "a.jsonl", b'{"a":1}\n{"a":\n')
    assert err.code == "INVALID_JSON" and "line 2" in err.message
    assert reject(tmp_path, "a.jsonl", b"\n\n \n").code == "INVALID_JSON"


def test_deeply_nested_json_rejected_not_crashed(tmp_path):
    assert reject(tmp_path, "a.json", b"[" * 200000 + b"]" * 200000).code == "INVALID_JSON"


def test_csv_with_only_blank_rows_rejected(tmp_path):
    assert reject(tmp_path, "a.csv", b"\n\n,,\n").code == "INVALID_CSV"


def test_csv_with_very_large_field_is_accepted(tmp_path):
    # Real evidence can embed large fields; the CSV processor raises csv.field_size_limit itself.
    assert check(tmp_path, "a.csv", b"a,b\n" + b"x" * 200000 + b",1\n").detected_type == "csv"


def test_mime_mismatch_is_a_warning_not_a_rejection(tmp_path):
    ok = check(tmp_path, "a.csv", b"a,b\n1,2\n", mime="application/vnd.ms-excel")
    assert ok.warnings == []
    odd = check(tmp_path, "a.pdf", PDF, mime="image/png")
    assert odd.detected_type == "pdf" and len(odd.warnings) == 1
    assert check(tmp_path, "a.pdf", PDF, mime="application/octet-stream").warnings == []
    assert check(tmp_path, "a.pdf", PDF, mime="application/pdf; charset=binary").warnings == []
    assert mime_warning("txt", "text/plain") is None


def test_sniff_binary_only_matches_at_offset_zero():
    assert sniff_binary(b"  %PDF-1.4") is None
    assert sniff_binary(b"%PDF-1.4") == "pdf"
    assert sniff_binary(b"\x89PNG\r\n\x1a\n") == "png"
    assert sniff_binary(b"\xff\xd8\xff") == "jpeg"
    assert sniff_binary(b"hello") is None


def test_filename_sanitising():
    assert safe_display_filename("../../etc/passwd") == "passwd"
    assert safe_display_filename("..\\..\\windows\\system32\\evil.txt") == "evil.txt"
    assert safe_display_filename("C:\\Users\\bob\\report.pdf") == "report.pdf"
    assert safe_display_filename("a\x00b\x1f.txt") == "ab.txt"
    assert safe_display_filename("") == "unnamed"
    assert safe_display_filename(None) == "unnamed"
    assert safe_display_filename("...") == "unnamed"
    assert safe_display_filename("  spaced name.txt  ") == "spaced name.txt"
    long = safe_display_filename("x" * 400 + ".pdf")
    assert len(long) == 255 and long.endswith(".pdf")


def test_json_validation_accepts_valid_unicode(tmp_path):
    content = json.dumps({"名前": "テスト"}, ensure_ascii=False).encode()
    assert check(tmp_path, "u.json", content).detected_type == "json"