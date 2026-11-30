"""Tests for PDF support (Update 11): uploading, reading, showing and deleting PDFs.

Run:  python -m unittest test_pdf -v

They use the same temporary database and upload folder as test_app.py. PDFs are made by the
tests themselves: a "digital" PDF holds real text, a "scanned" PDF holds only a picture of
the page, so it has to be read with OCR.
"""
import base64
import io
import math
import os
import unittest
from datetime import date
from unittest import mock

import test_app                                    # sets up the temporary database first
from test_app import AppTestCase, app, appmod, picture
from models import Document, db
from ocr import OCRUnavailable, tesseract_version
import pdfread
from PIL import Image

NEEDS_TESSERACT = unittest.skipIf(tesseract_version() is None, "Tesseract is not installed")


def _escape(line):
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def digital_pdf(pages):
    """A PDF whose pages hold real text. `pages` is a list of lists of lines."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(count))
    bodies = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for number, lines in enumerate(pages):
        bodies.append(
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
             f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * number} 0 R >>").encode())
        stream = "BT /F1 14 Tf 50 780 Td 20 TL " + " ".join(f"({_escape(l)}) Tj T*" for l in lines) + " ET"
        bodies.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream".encode())
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(bodies, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(bodies) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(bodies) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def scanned_pdf(pages):
    """A PDF that holds only pictures of pages. `pages` is a list of lists of lines."""
    images = [Image.open(io.BytesIO(picture(lines))).convert("RGB") for lines in pages]
    buffer = io.BytesIO()
    images[0].save(buffer, "PDF", save_all=True, append_images=images[1:], resolution=200)
    return buffer.getvalue()


# A small PDF protected by a password (made once with qpdf), so the test does not need qpdf
PASSWORD_PDF = base64.b64decode(
    "JVBERi0xLjYKJb/3ov4KMSAwIG9iago8PCAvUGFnZXMgMiAwIFIgL1R5cGUgL0NhdGFsb2cgPj4K"
    "ZW5kb2JqCjIgMCBvYmoKPDwgL0NvdW50IDEgL0tpZHMgWyAzIDAgUiBdIC9UeXBlIC9QYWdlcyA+"
    "PgplbmRvYmoKMyAwIG9iago8PCAvQ29udGVudHMgNCAwIFIgL01lZGlhQm94IFsgMCAwIDU5NSA4"
    "NDIgXSAvUGFyZW50IDIgMCBSIC9SZXNvdXJjZXMgPDwgL0ZvbnQgPDwgL0YxIDUgMCBSID4+ID4+"
    "IC9UeXBlIC9QYWdlID4+CmVuZG9iago0IDAgb2JqCjw8IC9MZW5ndGggOTYgL0ZpbHRlciAvRmxh"
    "dGVEZWNvZGUgPj4Kc3RyZWFtCo+Xy+VjeR8qVV6unwCjCcrWecgett0lqHJRexkPuCSiOxQckpwS"
    "u9z2cTK8VHidw+n12qlQ2LoE6acQA+HgEaAs/llv14rnwOhiYVXtfFxJVziXVL9UHSH7Bf5gYree"
    "xWVuZHN0cmVhbQplbmRvYmoKNSAwIG9iago8PCAvQmFzZUZvbnQgL0hlbHZldGljYSAvU3VidHlw"
    "ZSAvVHlwZTEgL1R5cGUgL0ZvbnQgPj4KZW5kb2JqCjYgMCBvYmoKPDwgL0NGIDw8IC9TdGRDRiA8"
    "PCAvQXV0aEV2ZW50IC9Eb2NPcGVuIC9DRk0gL0FFU1YyIC9MZW5ndGggMTYgPj4gPj4gL0ZpbHRl"
    "ciAvU3RhbmRhcmQgL0xlbmd0aCAxMjggL08gPDBiYTM4MzVmODhmOTAzODhlNzRlNTQ1ODQxMjVj"
    "ZTE0MmJlMGRlMjRjNmIwZDM3NzQ2ZTA3NWI4OTE3NTY2NzE+IC9QIC00IC9SIDQgL1N0bUYgL1N0"
    "ZENGIC9TdHJGIC9TdGRDRiAvVSA8NzZmMjAzNzBmYTA0MWMyZWI1MmU0MGQ3Zjc2ZTA2MTMwMTIy"
    "NDU2YTkxYmFlNTEzNDI3M2E2ZGIxMzRjODdjND4gL1YgNCA+PgplbmRvYmoKeHJlZgowIDcKMDAw"
    "MDAwMDAwMCA2NTUzNSBmIAowMDAwMDAwMDE1IDAwMDAwIG4gCjAwMDAwMDAwNjQgMDAwMDAgbiAK"
    "MDAwMDAwMDEyMyAwMDAwMCBuIAowMDAwMDAwMjUxIDAwMDAwIG4gCjAwMDAwMDA0MTcgMDAwMDAg"
    "biAKMDAwMDAwMDQ4NyAwMDAwMCBuIAp0cmFpbGVyIDw8IC9Sb290IDEgMCBSIC9TaXplIDcgL0lE"
    "IFs8NjBjNGJiMmY4MWMxYTU2ZjEyZTFmOWM3NjNlN2ZiNzU+PDYwYzRiYjJmODFjMWE1NmYxMmUx"
    "ZjljNzYzZTdmYjc1Pl0gL0VuY3J5cHQgNiAwIFIgPj4Kc3RhcnR4cmVmCjc4NgolJUVPRgo="
)


def pdf_upload(client, data, name="file.pdf", title="Doc", category="Other", expiry=""):
    return client.post(
        "/upload",
        data={"title": title, "category": category, "expiry_date": expiry, "file": (io.BytesIO(data), name)},
        content_type="multipart/form-data", follow_redirects=True,
    )


class PdfTestCase(AppTestCase):
    def upload_pdf(self, data, name="file.pdf", client=None, **form):
        response = pdf_upload(client or self.client, data, name, **form)
        with app.app_context():
            last = Document.query.order_by(Document.id.desc()).first()
            return response.get_data(as_text=True), (last.id if last else None)

    def document_count(self):
        with app.app_context():
            return Document.query.count()


class PdfSafetyTests(unittest.TestCase):
    def test_render_scale_stays_within_the_pixel_budget_for_large_pages(self):
        for width, height in ((14400, 14400), (14400, 100), (100, 14400), (595, 842)):
            scale = pdfread._render_scale(width, height)
            rendered_pixels = math.ceil(width * scale) * math.ceil(height * scale)
            self.assertLessEqual(rendered_pixels, pdfread.MAX_RENDER_PIXELS)

    def test_page_size_validation_checks_every_page_that_will_be_processed(self):
        class FakePage:
            def __init__(self, size):
                self.size = size
                self.closed = False

            def get_size(self):
                return self.size

            def close(self):
                self.closed = True

        class FakePdf:
            def __init__(self, sizes):
                self.pages = [FakePage(size) for size in sizes]
                self.closed = False

            def __len__(self):
                return len(self.pages)

            def __getitem__(self, number):
                return self.pages[number]

            def close(self):
                self.closed = True

        class FakePdfium:
            @staticmethod
            def PdfDocument(_data):
                return pages

        pages = FakePdf([(595, 842), (595, 842), (14401, 842)])
        upload = type("Upload", (), {"stream": io.BytesIO(b"%PDF-1.4 fake")})()
        with mock.patch.object(pdfread, "pdfium", FakePdfium):
            problem = pdfread.pdf_problem(upload)
        self.assertEqual(problem, "The PDF page size is too large.")
        self.assertTrue(all(page.closed for page in pages.pages))
        self.assertTrue(pages.closed)


class UploadPdfTests(PdfTestCase):
    def test_a_digital_pdf_is_read_directly_and_its_date_is_found(self):
        with mock.patch.object(pdfread, "extract_text_from_pages", side_effect=AssertionError("OCR was used")):
            html, doc = self.upload_pdf(digital_pdf([["Motor Insurance Policy", "Valid until 15 Mar 2031"]]))
        fields = self.fields(doc)
        self.assertEqual((fields["expiry"], fields["source"]), (date(2031, 3, 15), "detected"))
        self.assertIn("Valid until 15 Mar 2031", fields["text"])
        self.assertIn("Document uploaded successfully", html)
        with app.app_context():
            self.assertTrue(db.session.get(Document, doc).filename.endswith(".pdf"))

    def test_a_short_digital_text_with_a_month_and_year_is_enough(self):
        with mock.patch.object(pdfread, "extract_text_from_pages", side_effect=AssertionError("OCR was used")):
            _, doc = self.upload_pdf(digital_pdf([["EXP 10/2028"]]))
        expiry = self.fields(doc)["expiry"]
        self.assertEqual((expiry.year, expiry.month), (2028, 10))

    def test_the_date_can_be_on_a_later_page_of_a_digital_pdf(self):
        _, doc = self.upload_pdf(digital_pdf([["Policy schedule", "Policy No 12345"], ["Valid until 20 Sep 2029"]]))
        self.assertEqual(self.fields(doc)["expiry"], date(2029, 9, 20))

    def test_only_the_first_five_pages_are_read(self):
        filler = [["Page text"]] * 4
        _, on_fifth = self.upload_pdf(digital_pdf(filler + [["Valid until 20 Sep 2029"]]))
        _, on_sixth = self.upload_pdf(digital_pdf(filler + [["More text"], ["Valid until 20 Sep 2029"]]))
        self.assertEqual(self.fields(on_fifth)["expiry"], date(2029, 9, 20))
        self.assertIsNone(self.fields(on_sixth)["expiry"])

    @NEEDS_TESSERACT
    def test_a_scanned_pdf_is_read_with_ocr_and_its_date_is_found(self):
        _, doc = self.upload_pdf(scanned_pdf([["Policy", "Valid until 15 Mar 2031"]]))
        fields = self.fields(doc)
        self.assertEqual((fields["expiry"], fields["source"]), (date(2031, 3, 15), "detected"))

    @NEEDS_TESSERACT
    def test_the_date_can_be_on_a_later_page_of_a_scanned_pdf(self):
        _, doc = self.upload_pdf(scanned_pdf([["Policy schedule", "Policy No 12345"], ["Valid until 20 Sep 2029"]]))
        self.assertEqual(self.fields(doc)["expiry"], date(2029, 9, 20))

    @NEEDS_TESSERACT
    def test_a_text_layer_without_a_date_does_not_stop_the_scan_from_being_read(self):
        with mock.patch.object(pdfread, "_embedded_text", return_value="Page 1 of 1"):
            _, doc = self.upload_pdf(scanned_pdf([["Policy", "Valid until 15 Mar 2031"]]))
        self.assertEqual(self.fields(doc)["expiry"], date(2031, 3, 15))

    def test_a_date_the_user_typed_is_kept(self):
        _, doc = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]), expiry="2029-01-15")
        fields = self.fields(doc)
        self.assertEqual((fields["expiry"], fields["source"]), (date(2029, 1, 15), "user"))


class RefusedPdfTests(PdfTestCase):
    def assert_refused(self, data, name, message):
        before = len(os.listdir(appmod.UPLOAD_FOLDER))
        count = self.document_count()
        html, _ = self.upload_pdf(data, name)
        self.assertIn(message, html)
        self.assertEqual(self.document_count(), count)
        self.assertEqual(len(os.listdir(appmod.UPLOAD_FOLDER)), before)     # nothing was left on disk

    def test_a_damaged_pdf_is_refused(self):
        self.assert_refused(b"%PDF-1.4\nthis is not a real pdf", "broken.pdf", "damaged or unreadable")

    def test_a_password_protected_pdf_is_refused_with_its_own_message(self):
        self.assert_refused(PASSWORD_PDF, "locked.pdf", "password-protected")

    def test_a_text_file_named_pdf_is_refused(self):
        self.assert_refused(b"hello world", "notes.pdf", "not a valid PDF")

    def test_a_picture_named_pdf_is_refused(self):
        self.assert_refused(picture(), "photo.pdf", "not a valid PDF")

    def test_a_pdf_named_png_is_refused(self):
        self.assert_refused(digital_pdf([["Valid until 15 Mar 2031"]]), "doc.png", "Only JPG, PNG and PDF files are supported")

    def test_other_file_types_are_still_refused(self):
        self.assert_refused(b"GIF89a....", "image.gif", "Only JPG, PNG and PDF files are supported")

    def test_a_pdf_of_several_megabytes_is_accepted(self):
        big = digital_pdf([["Valid until 15 Mar 2031"]]) + b"\n%" + b"x" * (7 * 1024 * 1024) + b"\n"
        html, doc = self.upload_pdf(big, "scan.pdf")
        self.assertIn("Document uploaded successfully", html)
        self.assertEqual(self.fields(doc)["expiry"], date(2031, 3, 15))

    def test_a_file_over_ten_megabytes_is_refused(self):
        html, _ = self.upload_pdf(b"%PDF-" + b"0" * (10 * 1024 * 1024 + 10), "huge.pdf")
        self.assertIn("The maximum size is 10 MB", html)

    def test_a_missing_pdf_package_gives_a_clear_message_and_images_still_work(self):
        with mock.patch.object(pdfread, "pdfium", None):
            html, _ = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        self.assertIn("PDF support is not installed", html)
        doc = self.upload("Valid until 15 Mar 2031")           # a picture is not affected
        self.assertEqual(self.fields(doc)["expiry"], date(2031, 3, 15))


class OcrNotAvailableForPdfTests(PdfTestCase):
    def test_a_scanned_pdf_is_kept_and_the_user_is_told_text_reading_is_unavailable(self):
        with mock.patch.object(pdfread, "extract_text_from_pages", side_effect=OCRUnavailable("no")):
            html, doc = self.upload_pdf(scanned_pdf([["Valid until 15 Mar 2031"]]))
        self.assertIn("Text extraction is unavailable", html)
        self.assertIsNotNone(doc)
        self.assertIsNone(self.fields(doc)["text"])

    def test_the_text_stored_in_a_pdf_is_used_when_ocr_is_not_available(self):
        with mock.patch.object(pdfread, "extract_text_from_pages", side_effect=OCRUnavailable("no")):
            _, doc = self.upload_pdf(digital_pdf([["Hello there"]]))
        self.assertEqual(self.fields(doc)["text"], "Hello there")


class ShowingPdfTests(PdfTestCase):
    def test_the_document_page_embeds_a_pdf_and_still_shows_a_picture_as_an_image(self):
        _, pdf_doc = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        picture_doc = self.upload("Valid until 15 Mar 2031")
        pdf_page, picture_page = self.page(pdf_doc), self.page(picture_doc)
        self.assertIn('type="application/pdf"', pdf_page)
        self.assertIn("Open the PDF in a new tab", pdf_page)
        self.assertNotIn('<img class="preview"', pdf_page)
        self.assertIn('<img class="preview"', picture_page)
        self.assertNotIn('type="application/pdf"', picture_page)

    def test_the_pdf_file_is_served_with_its_own_type_and_without_guessing(self):
        _, doc = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        with self.client.get(f"/document/{doc}/file") as response:
            self.assertEqual(response.mimetype, "application/pdf")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertTrue(response.data.startswith(b"%PDF-"))

    def test_only_the_owner_can_open_a_pdf_or_its_page(self):
        _, doc = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        other = self.new_user("pdf_other")
        self.assertEqual(other.get(f"/document/{doc}/file").status_code, 404)
        self.assertEqual(other.get(f"/document/{doc}").status_code, 404)
        with self.client.get(f"/document/{doc}/file") as response:
            self.assertEqual(response.status_code, 200)

    def test_deleting_a_pdf_document_removes_the_stored_file(self):
        _, doc = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        with app.app_context():
            path = os.path.join(appmod.UPLOAD_FOLDER, db.session.get(Document, doc).filename)
        self.assertTrue(os.path.exists(path))
        self.client.post(f"/document/{doc}/delete")
        self.assertFalse(os.path.exists(path))

    def test_the_file_type_comes_from_the_stored_name(self):
        self.assertTrue(Document(filename="a.pdf").is_pdf)
        self.assertTrue(Document(filename="A.PDF").is_pdf)
        self.assertFalse(Document(filename="a.png").is_pdf)


class ReadingPdfAgainTests(PdfTestCase):
    def test_checking_again_reads_the_pdf_and_keeps_the_users_date(self):
        _, doc = self.upload_pdf(digital_pdf([["Policy", "Valid until 31/12/2030"]]), expiry="2029-01-15")
        response = self.client.post(f"/document/{doc}/expiry/recheck", follow_redirects=True)
        page = response.get_data(as_text=True)
        fields = self.fields(doc)
        self.assertEqual((fields["expiry"], fields["source"]), (date(2029, 1, 15), "user"))
        self.assertEqual(fields["suggested"], date(2030, 12, 31))
        self.assertIn("Your saved date has not been changed", page)

    def test_extracting_the_text_again_reads_the_pdf_again(self):
        _, doc = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        with app.app_context():
            record = db.session.get(Document, doc)
            record.extracted_text = "old text"
            db.session.commit()
        self.client.post(f"/document/{doc}/extract", follow_redirects=True)
        self.assertIn("Valid until 15 Mar 2031", self.fields(doc)["text"])

    def test_a_pdf_message_says_pdf_and_not_image(self):
        with mock.patch.object(appmod, "extract_pdf_text", return_value=""):
            html, _ = self.upload_pdf(digital_pdf([["Valid until 15 Mar 2031"]]))
        self.assertIn("No readable text was found in this PDF.", html)
        self.assertNotIn("No readable text was found in this image.", html)


class ChoosingTheTextTests(PdfTestCase):
    """Which text is kept when the text layer and the scan disagree. OCR is replaced here."""

    def test_the_longer_text_wins_when_neither_holds_a_date(self):
        words = "Policy holder name address phone number policy type vehicle"
        with mock.patch.object(pdfread, "extract_text_from_pages", return_value="Page"):
            _, doc = self.upload_pdf(digital_pdf([[words]]))
        self.assertEqual(self.fields(doc)["text"], words)
        with mock.patch.object(pdfread, "_embedded_text", return_value="Page 1"), \
                mock.patch.object(pdfread, "extract_text_from_pages", return_value=words):
            _, doc = self.upload_pdf(scanned_pdf([["x"]]))
        self.assertEqual(self.fields(doc)["text"], words)

    def test_a_pdf_with_no_pages_is_refused(self):
        count = self.document_count()
        html, _ = self.upload_pdf(digital_pdf([]), "empty.pdf")
        self.assertIn("damaged or unreadable", html)
        self.assertEqual(self.document_count(), count)


class ReadingSeveralPagesTests(unittest.TestCase):
    """ocr.extract_text_from_pages with Tesseract replaced by a fake that answers from a table."""

    def read(self, pages, answers, good_enough):
        import ocr
        from expiry import has_expiry_date
        seen = []

        def fake(image, config=""):
            seen.append((image.size[0], config))
            return answers[(image.size[0], config)]

        pictures = (Image.new("L", (width, 50)) for width in pages)
        with mock.patch.object(ocr, "read_image", side_effect=fake):
            text = ocr.extract_text_from_pages(pictures, has_expiry_date if good_enough else None)
        return text, seen

    def test_a_second_reading_is_used_when_the_first_finds_no_date(self):
        text, seen = self.read([100], {(1600, ""): "Policy", (1600, "--psm 6"): "Valid until 15 Mar 2031"}, True)
        self.assertEqual(text, "Valid until 15 Mar 2031")
        self.assertEqual([config for _, config in seen], ["", "--psm 6"])

    def test_the_first_reading_is_kept_when_the_second_finds_no_date_either(self):
        text, _ = self.read([100], {(1600, ""): "Policy", (1600, "--psm 6"): "Something else"}, True)
        self.assertEqual(text, "Policy")

    def test_later_pages_are_not_read_once_the_date_is_found(self):
        text, seen = self.read([100, 200, 300], {(1600, ""): "Valid until 15 Mar 2031"}, True)
        self.assertEqual(len(seen), 1)

    def test_without_a_wish_every_page_is_read_once_and_nothing_is_read_twice(self):
        answers = {(1600, ""): "one", (1600, "--psm 6"): "again"}
        text, seen = self.read([100, 100], answers, False)
        self.assertEqual(text, "one\n\none")
        self.assertEqual([config for _, config in seen], ["", ""])


if __name__ == "__main__":
    unittest.main()
