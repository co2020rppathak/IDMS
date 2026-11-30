"""Reads the text of a PDF.

A digital PDF already contains its text, which is read directly (more accurate than OCR).
A scanned PDF contains only pictures of pages: those pages are drawn as images and read
with the same Tesseract code that reads photos. Only the first MAX_PAGES pages are read.
"""
import math

try:
    import pypdfium2 as pdfium
except ImportError:          # the packages were not installed again after the update
    pdfium = None

from ocr import OCRUnavailable, clean_text, extract_text_from_pages

MAX_PAGES = 5                  # pages read per PDF; every scanned page takes about a second
MIN_EMBEDDED_WORDS = 20        # a text layer with fewer words than this is not trusted on its own
RENDER_WIDTH = 2000            # pixels; a scanned page is drawn about this wide for OCR
MAX_RENDER_PIXELS = 25_000_000
MAX_PAGE_POINTS = 14_400       # the PDF limit for one side of a page (200 inches)

NOT_INSTALLED = "PDF support is not installed. Run: pip install -r requirements.txt"
NOT_A_PDF = "This file is not a valid PDF."
DAMAGED = "The PDF file appears to be damaged or unreadable."
PASSWORD = "This PDF is password-protected. Please remove the password and upload it again."


def is_available():
    return pdfium is not None


def looks_like_pdf(file_storage):
    """Check the first bytes of the file, not just its name."""
    header = file_storage.stream.read(1024)
    file_storage.stream.seek(0)
    return b"%PDF-" in header


def _page_size_problem(pdf, page_count):
    """Validate dimensions for every page that the application may process."""
    for page_number in range(page_count):
        page = pdf[page_number]
        try:
            width, height = page.get_size()
            if width <= 0 or height <= 0:
                return DAMAGED
            if width > MAX_PAGE_POINTS or height > MAX_PAGE_POINTS:
                return "The PDF page size is too large."
        finally:
            page.close()
    return None


def pdf_problem(file_storage):
    """Return a message if the file is not a usable PDF, else None."""
    if not is_available():
        return NOT_INSTALLED
    if not looks_like_pdf(file_storage):
        return NOT_A_PDF
    data = file_storage.stream.read()
    file_storage.stream.seek(0)
    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as error:
        return PASSWORD if "password" in str(error).lower() else DAMAGED
    try:
        if len(pdf) == 0:
            return DAMAGED
        # Only the first MAX_PAGES pages are processed, so validate every one of them
        # before rendering. Checking only page 1 could leave a later page unbounded.
        return _page_size_problem(pdf, min(len(pdf), MAX_PAGES))
    except Exception:
        return DAMAGED
    finally:
        pdf.close()


def _words(text):
    return len(text.split())


def _embedded_text(pdf, page_count):
    """The text stored inside the first pages of the PDF (empty for a scan)."""
    parts = []
    for number in range(page_count):
        page = pdf[number]
        textpage = page.get_textpage()
        parts.append(textpage.get_text_range())
        textpage.close()
        page.close()
    return clean_text("\n\n".join(parts).replace("\r", "\n"))


def _render_scale(width, height):
    """Choose a render scale whose output stays safely below the pixel limit."""
    if width <= 0 or height <= 0:
        raise ValueError("PDF page has invalid dimensions.")
    preferred = min(max(RENDER_WIDTH / width, 1.0), 4.0)
    # Leave 1% headroom for PDFium's integer rounding of rendered dimensions.
    pixel_limited = math.sqrt(MAX_RENDER_PIXELS / (width * height)) * 0.99
    return min(preferred, pixel_limited)


def _rendered_pages(pdf, page_count):
    """Draw the first pages one at a time without exceeding the pixel budget."""
    for number in range(page_count):
        page = pdf[number]
        try:
            width, height = page.get_size()
            scale = _render_scale(width, height)
            picture = page.render(scale=scale).to_pil().convert("RGB")
        finally:
            page.close()
        yield picture


def extract_pdf_text(path, good_enough=None):
    """Return the text of the PDF at `path` (may be empty).

    `good_enough` works as in ocr.extract_text. The text stored in the file is used when it
    holds what the caller is looking for, or, with no caller wishes, when it is long enough.
    Otherwise the pages are read with OCR. Raises OCRUnavailable only when OCR was needed
    and Tesseract is missing.
    """
    if not is_available():
        raise RuntimeError(NOT_INSTALLED)
    with open(path, "rb") as handle:
        data = handle.read()          # read into memory so the file is not left open on Windows

    pdf = pdfium.PdfDocument(data)
    try:
        page_count = min(len(pdf), MAX_PAGES)
        embedded = _embedded_text(pdf, page_count)

        if good_enough is not None and good_enough(embedded):
            return embedded
        if good_enough is None and _words(embedded) >= MIN_EMBEDDED_WORDS:
            return embedded

        try:
            scanned = extract_text_from_pages(_rendered_pages(pdf, page_count), good_enough)
        except OCRUnavailable:
            if embedded:
                return embedded       # some text is better than none when OCR is not installed
            raise
        if good_enough is not None and good_enough(scanned):
            return scanned
        return scanned if _words(scanned) >= _words(embedded) else embedded
    finally:
        pdf.close()
