# Word, Excel and PowerPoint files

An agent can make a Word (docx), Excel (xlsx) or PowerPoint (pptx) file for you. It is off by default.

This helps an operator get a first draft of a document, a small table or a few slides. The agent gives the core a small JSON outline with plain text and tables. The core builds the file itself, inside the app. No model-written code runs, and there is no network use.

## Switch it on

Set this in the environment, then restart the app:

    OFFICE_FILES_ENABLED=true

Optional: `OFFICE_FILES_DIR` sets the folder for the files. The default is a private folder in the container's temporary area.

## How it works

- The tool is called `create_office_file`. It goes through the same approval gate as every other action. In semi mode the owner approves each file first.
- The file name is made by the app (a random id). The agent never chooses a name or a path.
- The owner downloads the file from `GET /office-files/NAME` (owner role only). The download is always an attachment with a fixed content type.
- The folder is not an ingest folder and not a file-access grant.

## Limits

- The outline is at most 3500 characters of JSON, so a v1 file is short: an outline, small tables, a few slides. Long reports need a later step.
- At most 200 blocks, 10 tables, 500 rows, 20 columns, 10 sheets, 30 slides, 12 bullets per slide and 2000 characters per text.
- 16 MB per file and 100 MB for the whole folder. Files older than 7 days are deleted. A redeploy also removes them, so download a file you want to keep.
- A build that takes more than 20 seconds is refused and its output is never published. Python cannot stop a running worker thread, so it may finish in private temporary storage; that storage is removed when the worker exits.

## What it never does

- Excel: a cell that starts with `=`, `+`, `-` or `@` is stored as plain text. No formula is ever created.
- No hyperlinks, external images, external links or macros. Word sales charts are generated locally from up to 12 validated period/amount pairs; no image files, URLs or image bytes are accepted.
- It does not read your documents, and it does not send the file anywhere.

## Outline formats

    docx  kind, title, blocks (heading, paragraph, bullets, table, sales_chart)
    xlsx  kind, sheets (name, rows)
    pptx  kind, slides (title, bullets)

Example for a table: a block with type table and rows as a list of lists of text.

## Not done yet

General-purpose image embedding and other chart types are not supported.
