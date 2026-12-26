# Exact evidence positions

The local validator accepts a typed locator and **trusted bounds for the same already-admitted artifact**. A citation is not evidence of authenticity, interpretation, or permission. Never accept bounds supplied by the citation author. The validator performs no I/O and opens no paths.

| Locator kind | Position | Trusted bounds |
| --- | --- | --- |
| `audio`, `video` | `start_ms`, `end_ms`, half-open milliseconds | `duration_ms` |
| `image` | `x`, `y`, `w`, `h`, zero-based pixels | `width`, `height` |
| `pdf` | `page`, `line`, one-based | `lines_per_page` sequence |
| `table` | `row`, `column`, one-based | `columns_per_row` sequence |
| `text` | `line`, one-based | `lines`, the count of lines of the text item |
| `disk_image` | `path`, relative ASCII member identifier | Immutable `members` set from an admitted manifest |

Offsets are safe JSON integers. Paths are at most 512 characters and never interpreted as filesystem paths. Unknown bounds yield `locator_bounds_unavailable`, malformed inputs `bad_locator`, and nonexistent positions `locator_out_of_bounds`.

```py
>>> from core.court.locators import validate_locator
>>> bounds = {"kind": "pdf", "lines_per_page": [2]}
>>> validate_locator({"kind": "pdf", "page": 1, "line": 2}, bounds)["ok"]
True
>>> validate_locator({"kind": "pdf", "page": 2, "line": 1}, bounds)["error"]
'locator_out_of_bounds'

```

This library-only slice does not change the ledger schema, proof gate, messages, or quote matching. Production integration must bind trusted bounds to both the evidence ID and an immutable evidence digest in the same tenant and case, rather than trusting a model's self-reported geometry.
