"""
Memory and skills management (#734, #735): see what the AI Employees have learned, search it, fix it, switch an entry off, mark it as
reviewed, forget it for good, and take a copy out. Skills and memory are the same table (employee_memory): a skill is a learned entry.

What a person can do, and what the code guarantees:
  list / view     entries without their embedding; a text search that is plain ILIKE (the person's text is escaped, never a pattern).
  edit            text, tags, importance, permanent, disabled, review days. Every change of text, tags, importance or permanent first saves the
                  old state as a version, so history can be read and restored. A new text is embedded again; if that fails nothing changes.
  disable         a disabled entry is skipped by every search that answers questions (core/employees/memory.py), but stays listed.
  review / prune  review_after_days used to be written and never read. Now an entry is DUE when its last review (or creation) is older than
                  its review days; a person marks it reviewed or prunes it. Nothing is ever pruned automatically: prune deletes only the
                  ids a person sends, and only if they are due and not permanent.
  forget          the row is deleted and its versions go with it (ON DELETE CASCADE): nothing is kept.
  export          the entries as JSON with a sha256 over the content, so a copy can be checked. No embeddings.
  import          an export can be brought in. The sha256 must match. Every imported entry arrives SWITCHED OFF, as source "import", never
                  permanent, never with the owner_instruction tag, and without an embedding; a person switches an entry on after reading it
                  (the embedding is made then). Text that steers prompts is a supply-chain risk, so nothing imported is active by itself.
  reserved tag    owner_instruction (text that is obeyed always) cannot be added or removed here, only read, edited and switched off.
Opt-in: MEMORY_ADMIN_ENABLED=true. Needs the additive block at the end of db/schema.sql. Error texts are fixed strings.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import uuid

from core.employees._db import get_connection

logger = logging.getLogger(__name__)

MIN_TEXT, MAX_TEXT = 10, 4000
MAX_TAGS, MAX_TAG = 20, 60
MAX_REASON = 200
PAGE_MAX = 100
MAX_IDS = 100
MAX_EXPORT = 5000
MAX_IMPORT = 200
MAX_IMPORT_CHARS = 600_000
EXPORT_FORMAT = "ragleap-memory-export-1"
RESERVED_TAGS = frozenset({"owner_instruction"})
EDITABLE = ("text", "tags", "importance", "permanent", "disabled", "review_after_days")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

DUE_SQL = "(COALESCE(reviewed_at, created_at) + make_interval(days => review_after_days)) < now()"
LIST_COLUMNS = ("id, summary, tags, importance, source, permanent, disabled, review_after_days, created_at, updated_at, reviewed_at, "
                + DUE_SQL)


def enabled() -> bool:
    return os.environ.get("MEMORY_ADMIN_ENABLED", "").strip().lower() == "true"


def _fail(status, message):
    return {"ok": False, "status": status, "message": message}


def _db_failure(e):
    """A fixed text for a database problem. A missing column or table means the schema block has not been applied."""
    if getattr(e, "pgcode", "") in ("42703", "42P01"):
        return _fail(503, "The memory tables need the latest db/schema.sql applied.")
    logger.warning("memory admin: a database call failed")
    return _fail(500, "The memory could not be read or changed now.")


def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        return None


def _like(text: str) -> str:
    """The person's search text as a literal ILIKE pattern: % _ and the escape character lose their meaning."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _iso(v):
    return v.isoformat() if v is not None else None


def _item(row):
    return {"id": str(row[0]), "summary": row[1], "tags": row[2], "importance": row[3], "source": row[4], "permanent": row[5],
            "disabled": row[6], "review_after_days": row[7], "created_at": _iso(row[8]), "updated_at": _iso(row[9]),
            "reviewed_at": _iso(row[10]), "review_due": bool(row[11])}


def _embed(text):
    from core.embedding import EmbeddingService
    return EmbeddingService().embed_text(text)


def _embed_literal(text):
    """The pgvector literal for a text, or None if it could not be embedded."""
    try:
        vec = _embed(text)
    except Exception:
        vec = None
    return ("[" + ",".join(str(float(x)) for x in vec) + "]") if vec else None


def _reserved(tags):
    return {t for t in (tags or []) if t in RESERVED_TAGS}


def _text_without_embedding(eid):
    """The text of an entry that has no embedding yet (an imported one), else None."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT text_content FROM employee_memory WHERE id = %s AND embedding IS NULL", (eid,))
        row = cur.fetchone()
        cur.close()
        return row[0] if row else None
    except Exception:
        conn.rollback()
        return None
    finally:
        conn.close()


def list_entries(q="", source="", tag="", due=None, disabled=None, limit=25, offset=0):
    """{"ok": True, "total", "items"} newest first. `source` may be several names separated by commas."""
    where, params = [], []
    q = _CONTROL.sub("", q or "").strip()[:200]
    if q:
        where.append("(text_content ILIKE %s ESCAPE '\\' OR summary ILIKE %s ESCAPE '\\')")
        params += [_like(q), _like(q)]
    sources = [s.strip() for s in (source or "").split(",") if s.strip()][:10]
    if sources:
        where.append("source = ANY(%s)")
        params.append(sources)
    tag = (tag or "").strip()[:MAX_TAG]
    if tag:
        where.append("tags ? %s")
        params.append(tag)
    if due is True:
        where.append(DUE_SQL)
    elif due is False:
        where.append("NOT " + DUE_SQL)
    if disabled is True or disabled is False:
        where.append("disabled = %s")
        params.append(disabled)
    limit = max(1, min(int(limit), PAGE_MAX)) if isinstance(limit, int) and not isinstance(limit, bool) else 25
    offset = max(0, int(offset)) if isinstance(offset, int) and not isinstance(offset, bool) else 0
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM employee_memory" + clause, params)
        total = cur.fetchone()[0]
        cur.execute(f"SELECT {LIST_COLUMNS} FROM employee_memory{clause} ORDER BY created_at DESC, id LIMIT %s OFFSET %s", params + [limit, offset])
        items = [_item(r) for r in cur.fetchall()]
        cur.close()
        return {"ok": True, "total": total, "items": items}
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()


def get_entry(entry_id):
    """{"ok": True, "item": {... , "text": full text, "versions": n}} or a failure."""
    eid = _uuid(entry_id)
    if eid is None:
        return _fail(404, "No such entry.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT {LIST_COLUMNS}, text_content, (SELECT COUNT(*) FROM employee_memory_versions v WHERE v.memory_id = employee_memory.id) "
                    "FROM employee_memory WHERE id = %s", (eid,))
        row = cur.fetchone()
        cur.close()
        if row is None:
            return _fail(404, "No such entry.")
        item = _item(row)
        item["text"], item["versions"] = row[12], row[13]
        return {"ok": True, "item": item}
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()


def _validate_changes(changes):
    """(clean changes, None) or (None, fixed message)."""
    if not isinstance(changes, dict) or not changes or set(changes) - set(EDITABLE):
        return None, "Send at least one of: " + ", ".join(EDITABLE) + "."
    out = {}
    if "text" in changes:
        t = changes["text"]
        t = _CONTROL.sub("", t).strip() if isinstance(t, str) else None
        if not t or not MIN_TEXT <= len(t) <= MAX_TEXT:
            return None, f"The text must be {MIN_TEXT} to {MAX_TEXT} characters."
        out["text"] = t
    if "tags" in changes:
        tags = changes["tags"]
        if not isinstance(tags, list) or len(tags) > MAX_TAGS or any(not isinstance(x, str) or not x.strip() or len(x) > MAX_TAG for x in tags):
            return None, f"Tags must be a list of up to {MAX_TAGS} texts of up to {MAX_TAG} characters."
        out["tags"] = list(dict.fromkeys(_CONTROL.sub("", x).strip() for x in tags))
    if "importance" in changes:
        v = changes["importance"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            return None, "Importance must be a number from 0 to 1."
        out["importance"] = float(v)
    for k in ("permanent", "disabled"):
        if k in changes:
            if not isinstance(changes[k], bool):
                return None, f"{k} must be true or false."
            out[k] = changes[k]
    if "review_after_days" in changes:
        v = changes["review_after_days"]
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 3650:
            return None, "review_after_days must be a whole number from 1 to 3650."
        out["review_after_days"] = v
    return out, None


def update_entry(entry_id, changes, reason=""):
    """Apply changes. A change of text, tags, importance or permanent first saves the old state as a version."""
    eid = _uuid(entry_id)
    if eid is None:
        return _fail(404, "No such entry.")
    clean, problem = _validate_changes(changes)
    if clean is None:
        return _fail(400, problem)
    reason = _CONTROL.sub("", reason).strip()[:MAX_REASON] if isinstance(reason, str) else ""
    embedding_literal = None
    if "text" in clean:
        embedding_literal = _embed_literal(clean["text"])
        if not embedding_literal:
            return _fail(502, "The new text could not be embedded now, so nothing was changed. Try again later.")
    elif clean.get("disabled") is False:
        # Switching an imported entry on: it has no embedding yet, so make it now (nothing changes if that fails).
        waiting = _text_without_embedding(eid)
        if waiting is not None:
            embedding_literal = _embed_literal(waiting)
            if not embedding_literal:
                return _fail(502, "The entry could not be embedded now, so it was not switched on. Try again later.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT text_content, tags, importance, permanent, source FROM employee_memory WHERE id = %s FOR UPDATE", (eid,))
        row = cur.fetchone()
        if row is None:
            conn.rollback()
            return _fail(404, "No such entry.")
        old_text, old_tags, old_imp, old_perm, source = row
        if "tags" in clean and _reserved(clean["tags"]) != _reserved(old_tags):
            conn.rollback()
            return _fail(400, "The owner_instruction tag cannot be added or removed here.")
        if any(k in clean for k in ("text", "tags", "importance", "permanent")):
            cur.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM employee_memory_versions WHERE memory_id = %s", (eid,))
            version = cur.fetchone()[0]
            cur.execute("INSERT INTO employee_memory_versions (memory_id, version, text_content, tags, importance, permanent, reason) "
                        "VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s)", (eid, version, old_text, json.dumps(old_tags), old_imp, old_perm, reason))
        sets, params = ["updated_at = now()"], []
        if embedding_literal and "text" not in clean:
            sets.append("embedding = %s")
            params.append(embedding_literal)
        if "text" in clean:
            t = clean["text"]
            sets += ["text_content = %s", "summary = %s", "content_hash = %s", "embedding = %s", "token_count = %s"]
            params += [t, t[:300], hashlib.md5(t[:200].encode()).hexdigest()[:8], embedding_literal, len(t.split())]
        if "tags" in clean:
            tags = clean["tags"] + ([f"source:{source}"] if f"source:{source}" not in clean["tags"] else [])
            sets.append("tags = %s::jsonb")
            params.append(json.dumps(tags))
        for k in ("importance", "permanent", "disabled", "review_after_days"):
            if k in clean:
                sets.append(f"{k} = %s")
                params.append(clean[k])
        cur.execute("UPDATE employee_memory SET " + ", ".join(sets) + " WHERE id = %s", params + [eid])
        conn.commit()
        cur.close()
    except Exception as e:
        conn.rollback()
        if getattr(e, "pgcode", "") == "23505":
            return _fail(409, "An entry with the same beginning of text already exists for this source.")
        return _db_failure(e)
    finally:
        conn.close()
    return get_entry(eid)


def list_versions(entry_id):
    eid = _uuid(entry_id)
    if eid is None:
        return _fail(404, "No such entry.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT version, edited_at, reason, text_content, tags, importance, permanent FROM employee_memory_versions "
                    "WHERE memory_id = %s ORDER BY version DESC LIMIT 200", (eid,))
        rows = cur.fetchall()
        cur.close()
        return {"ok": True, "versions": [{"version": r[0], "edited_at": _iso(r[1]), "reason": r[2], "text": r[3], "tags": r[4],
                                          "importance": r[5], "permanent": r[6]} for r in rows]}
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()


def restore_version(entry_id, version):
    """Make an older state current again. The state it replaces is saved as a new version first."""
    eid = _uuid(entry_id)
    if eid is None:
        return _fail(404, "No such entry.")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return _fail(400, "The version must be a whole number.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT text_content, tags, importance, permanent FROM employee_memory_versions WHERE memory_id = %s AND version = %s", (eid, version))
        row = cur.fetchone()
        cur.close()
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()
    if row is None:
        return _fail(404, "No such version.")
    return update_entry(eid, {"text": row[0], "tags": row[1], "importance": float(row[2]), "permanent": row[3]}, f"restored version {version}")


def mark_reviewed(entry_id):
    eid = _uuid(entry_id)
    if eid is None:
        return _fail(404, "No such entry.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE employee_memory SET reviewed_at = now() WHERE id = %s RETURNING id", (eid,))
        found = cur.fetchone() is not None
        conn.commit()
        cur.close()
        return {"ok": True} if found else _fail(404, "No such entry.")
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()


def forget(entry_id):
    """Delete the entry. Its versions are deleted with it. Nothing is kept."""
    eid = _uuid(entry_id)
    if eid is None:
        return _fail(404, "No such entry.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM employee_memory WHERE id = %s RETURNING id", (eid,))
        found = cur.fetchone() is not None
        conn.commit()
        cur.close()
        return {"ok": True} if found else _fail(404, "No such entry.")
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()


def prune(ids):
    """Delete the listed entries that are due for review and not permanent. Only what a person sends; never automatic."""
    if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS:
        return _fail(400, f"Send 1 to {MAX_IDS} ids.")
    clean = [_uuid(i) for i in ids]
    if any(c is None for c in clean):
        return _fail(400, "An id is not valid.")
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM employee_memory WHERE id = ANY(%s::uuid[]) AND NOT permanent AND " + DUE_SQL + " RETURNING id", (list(dict.fromkeys(clean)),))
        deleted = [str(r[0]) for r in cur.fetchall()]
        conn.commit()
        cur.close()
        return {"ok": True, "deleted": deleted, "skipped": len(set(clean)) - len(deleted)}
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()


def _digest(items):
    """sha256 over the items in one canonical form. importance is always a float and review_after_days a whole number, because a copy
    that went through JSON in a browser turns 1.0 into 1."""
    canon = []
    for it in items:
        c = dict(it) if isinstance(it, dict) else it
        if isinstance(c, dict) and isinstance(c.get("importance"), (int, float)) and not isinstance(c.get("importance"), bool):
            c["importance"] = float(c["importance"])
        canon.append(c)
    return hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def export_entries():
    """All entries as plain data (no embeddings) with a sha256 over the content, so a copy can be checked."""
    import datetime
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, text_content, tags, importance, source, permanent, disabled, review_after_days, created_at "
                    "FROM employee_memory ORDER BY created_at, id LIMIT %s", (MAX_EXPORT,))
        items = [{"id": str(r[0]), "text": r[1], "tags": r[2], "importance": r[3], "source": r[4], "permanent": r[5], "disabled": r[6],
                  "review_after_days": r[7], "created_at": _iso(r[8])} for r in cur.fetchall()]
        cur.close()
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()
    return {"ok": True, "format": EXPORT_FORMAT, "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "count": len(items), "items": items, "sha256": _digest(items)}


def _clean_import_item(it):
    """(row values, None) or (None, fixed reason). Whatever the file says about source, id, permanent or disabled is ignored."""
    if not isinstance(it, dict):
        return None, "is not an entry"
    t = it.get("text")
    t = _CONTROL.sub("", t).strip() if isinstance(t, str) else ""
    if not MIN_TEXT <= len(t) <= MAX_TEXT:
        return None, f"needs a text of {MIN_TEXT} to {MAX_TEXT} characters"
    tags = it.get("tags", [])
    if not isinstance(tags, list) or len(tags) > MAX_TAGS * 2 or any(not isinstance(x, str) for x in tags):
        return None, "has tags that are not a list of texts"
    tags = [x for x in dict.fromkeys(_CONTROL.sub("", x).strip() for x in tags)
            if x and len(x) <= MAX_TAG and x not in RESERVED_TAGS and not x.startswith("source:")][:MAX_TAGS - 1]
    imp = it.get("importance", 0.5)
    imp = float(imp) if isinstance(imp, (int, float)) and not isinstance(imp, bool) and 0 <= imp <= 1 else 0.5
    days = it.get("review_after_days", 180)
    days = days if isinstance(days, int) and not isinstance(days, bool) and 1 <= days <= 3650 else 180
    return (t, tags + ["source:import"], imp, days), None


def import_entries(bundle):
    """Bring in an export. All or nothing: a wrong format, count or digest, or one bad entry, imports nothing. Every entry arrives
    switched off (source "import", not permanent, no owner_instruction tag, no embedding). An entry whose first 200 characters match an
    existing imported one is skipped."""
    if not isinstance(bundle, dict) or bundle.get("format") != EXPORT_FORMAT:
        return _fail(400, "This is not a RagLeap memory export.")
    items = bundle.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_IMPORT:
        return _fail(400, f"An import must hold 1 to {MAX_IMPORT} entries.")
    if bundle.get("count") != len(items) or isinstance(bundle.get("count"), bool):
        return _fail(400, "The count does not match the entries, so nothing was imported.")
    try:
        size = len(json.dumps(items, ensure_ascii=False))
        digest = _digest(items)
    except (TypeError, ValueError, RecursionError):
        return _fail(400, "The entries could not be read, so nothing was imported.")
    if size > MAX_IMPORT_CHARS:
        return _fail(400, "The file is too big, so nothing was imported.")
    claimed = bundle.get("sha256")
    if not isinstance(claimed, str) or not hmac.compare_digest(claimed.lower(), digest):
        return _fail(400, "The sha256 does not match the entries, so nothing was imported.")
    rows = []
    for n, it in enumerate(items, 1):
        row, why = _clean_import_item(it)
        if row is None:
            return _fail(400, f"Entry {n} {why}, so nothing was imported.")
        rows.append(row)
    conn = get_connection()
    imported = 0
    try:
        cur = conn.cursor()
        for text, tags, imp, days in rows:
            cur.execute("INSERT INTO employee_memory (text_content, summary, tags, importance, source, permanent, review_after_days, content_hash, "
                        "token_count, disabled) VALUES (%s, %s, %s::jsonb, %s, 'import', false, %s, %s, %s, true) "
                        "ON CONFLICT (tenant_id, content_hash, source) DO NOTHING RETURNING id",
                        (text, text[:300], json.dumps(tags), imp, days, hashlib.md5(text[:200].encode()).hexdigest()[:8], len(text.split())))
            imported += 1 if cur.fetchone() else 0
        conn.commit()
        cur.close()
    except Exception as e:
        conn.rollback()
        return _db_failure(e)
    finally:
        conn.close()
    return {"ok": True, "imported": imported, "skipped": len(rows) - imported}
