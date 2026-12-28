# Exact evidence positions

The validator accepts a typed locator and **trusted bounds for the same already-admitted artifact**. Bounds are attached when evidence enters the ledger, never supplied by the citation author. A citation is not evidence of authenticity, interpretation, or permission. The validator performs no I/O and opens no paths.

| Locator kind | Position | Trusted bounds |
| --- | --- | --- |
| `audio`, `video` | `start_ms`, `end_ms`, half-open milliseconds | `duration_ms` |
| `image` | `x`, `y`, `w`, `h`, zero-based pixels | `width`, `height` |
| `pdf` | `page`, `line`, one-based | `lines_per_page` sequence |
| `table` | `row`, `column`, one-based | `columns_per_row` sequence |
| `text` | `line`, one-based | `lines`, the count of lines of the text item |
| `disk_image` | `path`, relative ASCII member identifier | Immutable `members` set from an admitted manifest |

Offsets are safe JSON integers. Bounds are normalized to bounded JSON values; disk-image members are sorted relative identifiers, not paths opened by this code. Paths are at most 512 characters and never interpreted as filesystem paths. Unknown bounds yield `locator_bounds_unavailable`, malformed locators `bad_locator`, malformed bounds `bad_locator_bounds`, and nonexistent positions `locator_out_of_bounds`.

```py
>>> from core.court.locators import validate_locator
>>> bounds = {"kind": "pdf", "lines_per_page": [2]}
>>> validate_locator({"kind": "pdf", "page": 1, "line": 2}, bounds)["ok"]
True
>>> validate_locator({"kind": "pdf", "page": 2, "line": 1}, bounds)["error"]
'locator_out_of_bounds'
>>> from core.court.locators import normalize_bounds
>>> normalize_bounds({"kind": "disk_image", "members": ["docs/report.txt"]})["bounds"]
{'kind': 'disk_image', 'members': ['docs/report.txt']}

```

The ledger stores bounds with the evidence row and stores a checked locator with each claim/evidence association. `verify_integrity` checks the bounds fingerprint as well as the content fingerprint. Claims without a locator remain allowed; a caller that supplies one must provide bounds at evidence intake first.
