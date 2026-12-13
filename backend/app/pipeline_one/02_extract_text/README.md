# Step 02. Extract text

**Purpose.** Turn the staged binary into clean plain text and drop the binary.

**Inputs (from state).** `r2_staging_key` and `file_hash` from step 01.

**Outputs (onto state).** `resume_text` (whitespace-normalized via
`app/nlp/text_clean.py`) and `r2_text_key` (the `.txt` written to a permanent,
content-addressed R2 key). The staging binary is deleted, so no raw resume is kept (§11).

Word documents are read in body order, including paragraphs in tables. PDF
pages with selectable text use pypdf. A page with only a scan or page number
is rendered by Poppler and read by English Tesseract. Both binaries and the
English language data are installed in the service image. PDF contents stay
in memory during OCR.

Unreadable files fail this step. A scan that exceeds ten OCR pages or its
processing budget returns a message asking for a shorter résumé or a document
with selectable text.
