# Court media intake: header observations

This opt-in library is not connected to uploads, evidence storage, tools,
or verdicts. A future authorized caller can pass an extension token, such
as .png (not a name or path), and at most the first 16 bytes of an already
admitted file to core.court.media_intake.inspect_header. The function does
not open, execute, decode, or persist a file and never returns the raw prefix
or extension token.

The record contains the checker name and version, expected and observed
format families (if recognized), and one of these statuses:

- Header matches extension: the prefix agrees with the expected family.
- Header does not match extension: it resembles another supported family.
- Header unrecognized: no supported signature was recognized; this includes
  short or unsupported prefixes and is not proof that a file is corrupt.
- Extension not checked: that token is outside the known extension list.
- Input not checked: the supplied values were invalid or exceeded the bounds.

This limited classifier covers PNG, JPEG, GIF, WebP and PDF prefixes, plus
bounded signatures for MP3, WAV, FLAC, Ogg, MP4/M4A/QuickTime and EBML
(Matroska/WebM) containers. A match does not establish that the entire file is
valid, safe, authentic, unedited, or free of another format. A mismatch is a
signal for human review, not a verdict. An upload hash can check for changes
after upload, not establish what happened beforehand. EBML signatures are
shared by Matroska and WebM, and an MP4-family brand is not a complete media
classification.

This patch does not inspect EXIF or any personal metadata; verify C2PA;
compare duplicates; detect edits; or attach results to the ledger. No
additional parser or sandbox is included. Those checks would require a
separate review and do not inherit trust from the header observation. Any
future parsers must run in the sandbox owned by the security reviewer.

Run the synthetic fixtures with:
    python -B -m unittest discover -s tests -p test_court_media_intake.py
