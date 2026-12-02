import pytest

pymupdf = pytest.importorskip("pymupdf")

from tests.evidence_helpers import API, make_case, process_all, upload_one  # noqa: E402


def make_pdf(pages=("First page text", "Second page has a needle", ""), metadata=None, **save_kwargs) -> bytes:
    doc = pymupdf.open()
    for page_text in pages:
        page = doc.new_page()
        if page_text:
            page.insert_text((72, 72), page_text)
    doc.set_metadata(metadata or {})
    data = doc.tobytes(**save_kwargs)
    doc.close()
    return data


def test_pdf_text_metadata_and_page_locators(new_user, db_session):
    a = new_user("pdf@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    pdf = make_pdf(metadata={"title": "Quarterly report", "author": "Alice", "creationDate": "D:20260102030405+05'30'"})
    ev = upload_one(a, inv, "report.pdf", pdf, "application/pdf")
    assert process_all(db_session) == 1

    meta = a.get(f"{base}/evidence/{ev['id']}/metadata").json()
    items = {i["key"]: i for i in meta["groups"]["pdf"]}
    assert items["page_count"]["value"] == 3 and items["encrypted"]["value"] is False
    assert items["title"]["value"] == "Quarterly report" and items["author"]["value"] == "Alice"
    assert items["creation_date"]["value"]["iso"] == "2026-01-02T03:04:05+05:30"
    assert items["subject"]["presence"] == "absent" and items["keywords"]["presence"] == "absent"
    assert items["pages_without_text"]["value"] == [3]

    job = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"][0]
    assert any("no extractable text" in w for w in job["summary"]["warnings"])

    content = a.get(f"{base}/evidence/{ev['id']}/content").json()
    assert {c["locator"]["page"] for c in content["items"]} == {1, 2}
    hits = a.get(f"{base}/evidence/{ev['id']}/content", params={"q": "needle"}).json()
    assert hits["total"] == 1 and hits["items"][0]["locator"]["page"] == 2


def test_encrypted_pdf_is_reported_unsupported(new_user, db_session):
    a = new_user("enc@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    pdf = make_pdf(pages=("secret",), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-pw", user_pw="user-pw")
    ev = upload_one(a, inv, "locked.pdf", pdf, "application/pdf")
    assert process_all(db_session) == 1
    assert a.get(f"{base}/evidence/{ev['id']}").json()["status"] == "unsupported"
    job = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"][0]
    assert job["status"] == "failed" and job["error_code"] == "ENCRYPTED_PDF"


def test_corrupt_pdf_fails_cleanly(new_user, db_session):
    a = new_user("badpdf@example.com")
    inv = make_case(a)
    base = f"{API}/investigations/{inv}"
    ev = upload_one(a, inv, "broken.pdf", b"%PDF-1.4\nthis is not a real pdf\n", "application/pdf")
    assert process_all(db_session) == 1
    assert a.get(f"{base}/evidence/{ev['id']}").json()["status"] == "failed"
    job = a.get(f"{base}/evidence/{ev['id']}/jobs").json()["items"][0]
    assert job["error_code"] == "CORRUPT_FILE" and job["error_message"]