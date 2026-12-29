#!/usr/bin/env python3
"""Mutation check for ragleap-memory (repository only, not part of the installed package).

For each mutation below it copies the package to a temp directory, breaks one protection in the
copy, and runs the test suite. A mutation is KILLED if a test fails, SURVIVED if every test still
passes (meaning that protection is not really tested). The real source is never modified.

  python scripts/mutation_check.py                  # every mutation, against the whole test suite
  python scripts/mutation_check.py 'consolidate:'   # only the consolidation mutations, against their own tests
  python scripts/mutation_check.py 'review:'        # only the review queue and tools mutations, against their tests
  python scripts/mutation_check.py '!consolidate:'  # everything else

Needs ragleap-security importable (installed, or on PYTHONPATH). Exit code 0 only if the unmodified
suite passes and every mutation is killed. Run from the package directory. A killed mutation shows a
protection is exercised by a test; it does not show the protection is sufficient."""
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
import sys
import tempfile
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
S = "src/ragleap_memory/sqlite_store.py"
M = "src/ragleap_memory/model.py"
SH = "src/ragleap_memory/sharded.py"
X = "src/ragleap_memory/exportcrypto.py"
RV = "src/ragleap_memory/review.py"
TO = "src/ragleap_memory/tools.py"

# (name, [(file, old, new), ...]) ; each old string must occur exactly once in its file
MUTATIONS = [
    ("scope clause ignores the tenant", [(S, 'parts, params = [f"{p}tenant = ?"], [scope.tenant]', 'parts, params = ["1 = 1"], []')]),
    ("scope clause ignores narrower parts", [(S, "        if v is not None:\n            parts.append(", "        if False:\n            parts.append(")]),
    ("get checks ids but not the scope", [(S, 'row = db.execute(f"SELECT * FROM memories WHERE id = ? AND {clause}", [entry_id, *params]).fetchone()', 'row = db.execute("SELECT * FROM memories WHERE id = ?", [entry_id]).fetchone()')]),
    ("search drops the scope condition", [(S, 'f" WHERE memories_fts MATCH ? AND {clause}"', 'f" WHERE memories_fts MATCH ? AND 1 = 1"'), (S, "args: list = [match, *params, *kinds, *trusts]", "args: list = [match, *kinds, *trusts]")]),
    ("forget deletes by id only", [(S, 'n = db.execute(f"DELETE FROM memories WHERE id IN ({\',\'.join(\'?\' * len(ids))}) AND {clause}",\n                           [*ids, *params]).rowcount', 'n = db.execute(f"DELETE FROM memories WHERE id IN ({\',\'.join(\'?\' * len(ids))})",\n                           [*ids]).rowcount')]),
    ("erase deletes everything", [(S, 'n = db.execute(f"DELETE FROM memories WHERE {clause}", params).rowcount\n            # pending', 'n = db.execute("DELETE FROM memories").rowcount\n            # pending')]),
    ("sweep ignores the scope", [(S, 'n = db.execute(f"DELETE FROM memories WHERE {clause} AND expires_at IS NOT NULL AND expires_at <= ?",\n                           [*params, _iso(self._clock())]).rowcount', 'n = db.execute("DELETE FROM memories WHERE expires_at IS NOT NULL AND expires_at <= ?",\n                           [_iso(self._clock())]).rowcount')]),
    ("export ignores the scope", [(S, 'rows = db.execute(f"SELECT * FROM memories WHERE {clause} ORDER BY created_at, id", params).fetchall()\n            self._log("memory.export", scope, {"count": len(rows)})', 'rows = db.execute("SELECT * FROM memories ORDER BY created_at, id").fetchall()\n            self._log("memory.export", scope, {"count": len(rows)})')]),
    ("count ignores the scope", [(S, 'return self._db.execute(f"SELECT COUNT(*) FROM memories WHERE {clause}", params).fetchone()[0]', 'return self._db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]')]),
    ("derived_from not checked against the scope", [(S, "            for d in derived:\n                self._visible(db, scope, d)\n", "            for d in derived:\n                pass\n")]),
    ("supersede does not check the scope", [(S, "            old = self._visible(db, scope, old_id)\n", '            old = db.execute("SELECT * FROM memories WHERE id = ?", [old_id]).fetchone()\n            if old is None:\n                raise NotFoundError("no such entry")\n')]),
    ("double supersede allowed", [(S, 'if old["superseded_by"] is not None:', "if False:")]),
    ("default trust raised to owner", [(S, 'source: str = "api", trust: str = "untrusted",\n            importance: float = 0.5', 'source: str = "api", trust: str = "owner",\n            importance: float = 0.5')]),
    ("min_trust ignored", [(S, "trusts = [t for t in TRUSTS if trust_rank(t) >= trust_rank(min_trust)]", "trusts = list(TRUSTS)")]),
    ('expired entries not hidden', [(S, '        if not include_expired:\n            sql += " AND (m.expires_at IS NULL OR m.expires_at > ?)"\n            args.append(_iso(self._clock()))\n        sql += " ORDER BY score,', '        if False:\n            sql += " AND (m.expires_at IS NULL OR m.expires_at > ?)"\n            args.append(_iso(self._clock()))\n        sql += " ORDER BY score,')]),
    ('superseded entries not hidden', [(S, 'args: list = [match, *params, *kinds, *trusts]\n        if not include_superseded:', 'args: list = [match, *params, *kinds, *trusts]\n        if False:')]),
    ("query words not quoted", [(S, """match = " OR ".join('"%s"' % t for t in words)""", """match = " OR ".join(words)""")]),
    ("query size not limited", [(S, 'check_size(query, 1000, "query")', "pass")]),
    ("result cap removed", [(S, "k = min(k, self.max_results)", "pass")]),
    ("text size not limited", [(S, "check_size(text, self.max_text_bytes, \"text\")", "pass")]),
    ("metadata shape not limited", [(S, "check_json_shape(metadata, max_depth=8, max_nodes=1000)", "pass")]),
    ("audit written after the transaction (not rolled back)", [(S, "        if self._audit is not None:  # inside the transaction: if the audit write fails, the change is rolled back\n            self._audit.append(event, data, scope)", "        pass")]),
    ("secure_delete explicitly off", [(S, 'self._db.execute("PRAGMA secure_delete = ON")', 'self._db.execute("PRAGMA secure_delete = OFF")')]),
    ("erase does not compact", [(S, "            self._log(\"memory.erase\", scope, {\"count\": n})\n        self.compact()", "            self._log(\"memory.erase\", scope, {\"count\": n})")]),
    ("database file not private", [(S, "os.O_WRONLY | os.O_CREAT, 0o600", "os.O_WRONLY | os.O_CREAT, 0o644")]),
    ("newer schema accepted", [(S, "if version > SCHEMA_VERSION:", "if False:")]),
    ("failed write not rolled back", [(S, '                self._db.execute("ROLLBACK")\n                raise', "                raise")]),
    # --- 0.2.0: token budget, usage, quotas, migration, sharding ---
    ("token budget not enforced", [(S, 'if max_tokens is not None and used + r["tokens"] > max_tokens:\n                continue', 'if False:\n                continue')]),
    ("over-budget entry stops the walk instead of being skipped", [(S, 'used + r["tokens"] > max_tokens:\n                continue', 'used + r["tokens"] > max_tokens:\n                break')]),
    ("budgeted search looks at only k candidates", [(S, "args.append(self.max_results if max_tokens is not None else k)", "args.append(k)")]),
    ("k ignored under a budget", [(S, "            if len(hits) >= k:\n                break\n", "            if False:\n                break\n")]),
    ('served tokens not counted', [(S, '        if record:\n            self._record_served(scope.tenant, used)', '        if record:\n            self._record_served(scope.tenant, 0)')]),
    ("searches not counted", [(S, '" searches = searches + 1", [tenant, period, tokens])', '" searches = searches", [tenant, period, tokens])')]),
    ("entry quota ignored", [(S, "if self.quota_entries is not None and entries + 1 > self.quota_entries:", "if False:")]),
    ("token quota ignored", [(S, "if self.quota_tokens is not None and stored + tokens > self.quota_tokens:", "if False:")]),
    ("entry quota allows one extra", [(S, "entries + 1 > self.quota_entries:", "entries + 1 > self.quota_entries + 1:")]),
    ("token quota boundary off by one", [(S, "stored + tokens > self.quota_tokens:", "stored + tokens >= self.quota_tokens:")]),
    ("totals not reduced on delete", [(S, "SET entries = entries - 1, tokens = tokens - old.tokens WHERE", "SET entries = entries, tokens = tokens WHERE")]),
    ("estimate uses 4 bytes per token", [(M, 'len(text.encode("utf-8")) / 3', 'len(text.encode("utf-8")) / 4')]),
    ("estimator result not validated", [(S, "if isinstance(n, bool) or not isinstance(n, int) or n < 1:", "if False:")]),
    ("estimator failure leaks through", [(S, '        except Exception:\n            raise InvalidEntryError("token_estimator failed") from None', '        except ZeroDivisionError:\n            raise InvalidEntryError("token_estimator failed") from None')]),
    ("migration does not fill in tokens", [(S, 'db.executemany("UPDATE memories SET tokens = ? WHERE rowid = ?",\n                                   [(self._estimate(r["text"]), r["rowid"]) for r in rows])', "pass")]),
    ("migration does not rebuild totals", [(S, '" SELECT tenant, COUNT(*), SUM(tokens) FROM memories GROUP BY tenant")', '" SELECT tenant, COUNT(*), SUM(tokens) FROM memories WHERE 0 GROUP BY tenant")')]),
    ("failed migration is committed half way", [(S, '        except BaseException:\n            db.execute("ROLLBACK")\n            raise\n        db.execute("COMMIT")', '        except BaseException:\n            db.execute("COMMIT")\n            raise\n        db.execute("COMMIT")')]),
    ("old SQLite accepted", [(S, "if sqlite3.sqlite_version_info < (3, 24, 0):", "if False:")]),
    ("tenant-wide erase keeps usage counters", [(S, 'db.execute("DELETE FROM usage WHERE tenant = ?", [scope.tenant])', "pass")]),
    ("usage period format not validated", [(S, "if not isinstance(period, str) or not _PERIOD.match(period):", "if False:")]),
    ("usage period date not validated", [(S, '        try:\n            datetime.strptime(period, "%Y-%m-%d")\n        except ValueError:\n            raise InvalidEntryError("period must be a UTC day like 2026-10-31") from None\n', "")]),
    ("shard file named after the raw tenant id", [(SH, 'hashlib.sha256(tenant.encode("utf-8")).hexdigest()[:32]', "tenant")]),
    ("shard routing ignores the tenant", [(SH, "return os.path.join(self.directory, hashlib.sha256", 'return os.path.join(self.directory, "0" * 32); (hashlib.sha256')]),
    ("tenant-wide erase leaves files", [(SH, "os.remove(self._base(sc.tenant) + suffix)", "pass")]),
    ("narrow erase deletes the whole file", [(SH, "whole_tenant = scope.subject is None and scope.agent is None and scope.session is None", "whole_tenant = True")]),
    ("shards never evicted", [(SH, "if len(self._table) <= self.max_open:\n                    return", "if True:\n                    return")]),
    ("shard directory not private", [(SH, "os.chmod(self.directory, 0o700)", "os.chmod(self.directory, 0o755)")]),
    ("store options not passed to shards", [(SH, 'holder.store = SQLiteStore(self._base(scope.tenant) + ".db", **self._options)', 'holder.store = SQLiteStore(self._base(scope.tenant) + ".db")')]),
    ("evicted shard is not marked dead", [(SH, "                    holder.dead = True\n                    if holder.store is not None:\n                        holder.store.close()\n                        holder.store = None\n                    del self._table[tenant]", "                    if holder.store is not None:\n                        holder.store.close()\n                        holder.store = None\n                    del self._table[tenant]")]),
    # --- 0.2.0: download and upload ---
    ("import does not cap trust", [(S, "        if trust_rank(trust) > trust_rank(max_trust):\n            trust = max_trust", "        if False:\n            trust = max_trust")]),
    ("import sets every trust to max_trust", [(S, "if trust_rank(trust) > trust_rank(max_trust):", "if True:")]),
    ("import skips the scope check", [(S, '        if not target.covers(sc):\n            raise bad("entry is outside the import scope")', "        if False:\n            raise bad('x')")]),
    ("rescope ignored", [(S, "        if rescope:\n            sc = Scope(", "        if False:\n            sc = Scope(")]),
    ("duplicates not skipped", [(S, "                if skip_duplicates:\n                    existing = db.execute(", "                if False:\n                    existing = db.execute(")]),
    ("duplicate check ignores the subject", [(S, "WHERE tenant = ? AND subject IS ? AND agent IS ? AND session IS ?", "WHERE tenant = ? AND (subject IS ? OR 1) AND agent IS ? AND session IS ?")]),
    ("created_at not kept on import", [(S, 'created=it["created"]).id', "created=None).id")]),
    ("links keep file ids", [(S, "mapped = idmap.get(d)\n                    if mapped is None or", "mapped = idmap.get(d, d)\n                    if mapped is None or")]),
    ("derived links across scopes kept", [(S, " or not sc.covers(scope_of[mapped]):", ":")]),
    ("supersede links across scopes kept", [(S, " or scope_of[mapped] != sc:", ":")]),
    ("dropped links not counted", [(S, "mapped in derived or not sc.covers(scope_of[mapped]):\n                        dropped += 1", "mapped in derived or not sc.covers(scope_of[mapped]):\n                        pass")]),
    ("import not audited", [(S, 'self._log("memory.import", scope, {"imported": imported, "skipped": skipped})', "pass")]),
    ("header version not checked", [(S, 'or isinstance(obj.get("version"), bool) or obj.get("version") != EXPORT_VERSION', 'or isinstance(obj.get("version"), bool)')]),
    ("header version True accepted", [(S, 'or isinstance(obj.get("version"), bool) or obj.get("version") != EXPORT_VERSION', 'or obj.get("version") != EXPORT_VERSION')]),
    ("header format not checked", [(S, 'obj.get("format") != EXPORT_FORMAT', "False")]),
    ("entry count mismatch not detected", [(S, 'if len(out) != header["count"]:', "if False:")]),
    ("line size cap removed", [(S, "if len(raw) > MAX_LINE_BYTES:", "if False:")]),
    ("entry cap removed", [(S, "if len(out) >= max_entries:", "if False:")]),
    ("file size cap removed", [(S, "if total > max_bytes:", "if False:")]),
    ("unknown fields accepted", [(S, "if not keys <= _EXPORT_KEYS:", "if False:")]),
    ("required fields not checked", [(S, "if not _EXPORT_REQUIRED <= keys:", "if False:")]),
    ("file id not validated", [(S, 'if old_id is not None and (not isinstance(old_id, str) or not ID_RE.match(old_id)):', "if False:")]),
    ("derived_from size not capped", [(S, "or len(derived) > 100", "or False")]),
    ("max_trust not validated", [(S, '        if max_trust not in TRUSTS:\n            raise InvalidEntryError("invalid max_trust")', "        if False:\n            raise InvalidEntryError('x')")]),
    ("import size options not validated", [(S, '            if isinstance(v, bool) or not isinstance(v, int) or v < 1:\n                raise InvalidEntryError(f"{name} must be a positive int")', "            if False:\n                raise InvalidEntryError('x')")]),
    ("export file not private", [(S, "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)", "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)")]),
    ("export overwrites an existing file", [(S, "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)", "os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)")]),
    ("failed export leaves a partial file", [(S, "                os.remove(os.fspath(path))", "                pass")]),
    # --- 0.3.0: embeddings, vector and hybrid search ---
    ('0.3.0: model and size may be given separately', [(S, 'if (embedding_model is None) != (embedding_dim is None):', 'if False:')]),
    ('0.3.0: embedder accepted without model and size', [(S, 'if embedder is not None and embedding_model is None:', 'if False:')]),
    ('0.3.0: embedder not checked for being callable', [(S, 'if embedder is not None and not callable(embedder):', 'if False:')]),
    ('0.3.0: embedding_model not checked against the id pattern', [(S, 'if not isinstance(embedding_model, str) or not MODEL_RE.match(embedding_model):', 'if not isinstance(embedding_model, str):')]),
    ('0.3.0: embedding_dim range not enforced', [(S, 'or not 1 <= embedding_dim <= MAX_EMBEDDING_DIM):', 'or False):')]),
    ('0.3.0: bool accepted as embedding_dim', [(S, 'isinstance(embedding_dim, bool) or not isinstance(embedding_dim, int)', 'not isinstance(embedding_dim, int)')]),
    ('0.3.0: batch size and candidate cap not validated', [(S, 'if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= high:', 'if False:')]),
    ('0.3.0: batch size upper bound removed', [(S, '("embed_batch_size", embed_batch_size, 256)', '("embed_batch_size", embed_batch_size, 10**9)')]),
    ('0.3.0: embed_quota_tokens not validated', [(S, ',\n                        ("embed_quota_tokens", embed_quota_tokens), ("consolidate_quota_tokens", consolidate_quota_tokens)):', ',\n                        ("consolidate_quota_tokens", consolidate_quota_tokens)):')]),
    ('0.3.0: no embedding config needed for vector features', [(S, '        if self.embedding_model is None:\n            raise InvalidEntryError("this store has no embedding_model and embedding_dim")', '        if False:\n            raise InvalidEntryError("x")')]),
    ('0.3.0: schema version not bumped', [(S, 'SCHEMA_VERSION = 3\n', 'SCHEMA_VERSION = 2\n')]),
    ('0.3.0: migration does not create the vector table', [(S, '            for ddl in _V3_DDL:\n                db.execute(ddl)', '            for ddl in ():\n                db.execute(ddl)')]),
    ('0.3.0: deleting an entry leaves its vector', [(S, '"CREATE TRIGGER IF NOT EXISTS embeddings_ad AFTER DELETE ON memories BEGIN"\n    " DELETE FROM embeddings WHERE rowid = old.rowid; END",', '"SELECT 1",')]),
    ('0.3.0: migration does not add the usage counters', [(S, '                if col not in usage_cols:', '                if False:')]),
    ('0.3.0: embed_pending ignores the scope', [(S, 'f"FROM memories m LEFT JOIN embeddings e ON e.rowid = m.rowid WHERE {clause}"', 'f"FROM memories m LEFT JOIN embeddings e ON e.rowid = m.rowid WHERE 1 = 1"')]),
    ('0.3.0: superseded entries are embedded', [(S, 'f" AND m.superseded_by IS NULL AND (m.expires_at IS NULL OR m.expires_at > ?)"', 'f" AND (m.expires_at IS NULL OR m.expires_at > ?)"')]),
    ('0.3.0: expired entries are embedded', [(S, 'f" AND m.superseded_by IS NULL AND (m.expires_at IS NULL OR m.expires_at > ?)"', 'f" AND m.superseded_by IS NULL AND (m.expires_at IS NULL OR m.expires_at > ? OR 1 = 1)"')]),
    ('0.3.0: entries that have a vector are embedded again', [(S, 'f" AND (e.rowid IS NULL{stale})")', 'f" AND (1 = 1{stale})")')]),
    ('0.3.0: replace_stale misses a different size', [(S, '" OR e.model != ? OR e.dim != ?"', '" OR e.model != ? OR 0 = ?"')]),
    ('0.3.0: replace_stale misses a different model', [(S, '" OR e.model != ? OR e.dim != ?"', '" OR 0 = ? OR e.dim != ?"')]),
    ('0.3.0: embed_pending takes the oldest entries first', [(S, '+ " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?", [*args, limit]).fetchall()', '+ " ORDER BY m.created_at ASC, m.rowid ASC LIMIT ?", [*args, limit]).fetchall()')]),
    ('0.3.0: embed_pending ignores limit', [(S, '[*args, limit]).fetchall()', '[*args, 1000]).fetchall()')]),
    ('0.3.0: daily cap does not trim the batch', [(S, '                if total + r["tokens"] > room:\n                    break', '                if False:\n                    break')]),
    ('0.3.0: daily cap refuses exactly at the cap', [(S, '                if total + r["tokens"] > room:', '                if total + r["tokens"] >= room:')]),
    ('0.3.0: nothing fits the cap but no error', [(S, 'if chosen and not fits and not dry_run:', 'if False:')]),
    ('0.3.0: dry run raises on the cap', [(S, 'if chosen and not fits and not dry_run:', 'if chosen and not fits:')]),
    ('0.3.0: dry run still embeds', [(S, '        if dry_run:\n            return EmbedResult(', '        if False:\n            return EmbedResult(')]),
    ('0.3.0: dry run miscounts the calls', [(S, 'batches = -(-len(chosen) // self.embed_batch_size)', 'batches = len(chosen) // self.embed_batch_size')]),
    ('0.3.0: batch size ignored', [(S, 'for i in range(0, len(chosen), self.embed_batch_size):', 'for i in range(0, len(chosen), 1000):')]),
    ('0.3.0: embedder tokens never reserved', [(S, '            self._reserve_embed(scope.tenant, batch_tokens)\n            spent += batch_tokens', '            spent += batch_tokens')]),
    ('0.3.0: batch tokens counted as zero', [(S, 'batch_tokens = sum(r["tokens"] for r in batch)', 'batch_tokens = 0')]),
    ('0.3.0: vector stored for an entry that is gone', [(S, '" WHERE EXISTS (SELECT 1 FROM memories WHERE rowid = ?)"', '" WHERE ? IS NOT NULL"')]),
    ('0.3.0: embedding not audited', [(S, '                self._log("memory.embed", scope, {"count": stored, "tokens": batch_tokens})', '                pass')]),
    ('0.3.0: embed_pending limit range not enforced', [(S, 'if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:', 'if isinstance(limit, bool) or not isinstance(limit, int):')]),
    ('0.3.0: dry_run and replace_stale not validated', [(S, 'if not isinstance(dry_run, bool) or not isinstance(replace_stale, bool):', 'if False:')]),
    ('0.3.0: embed_pending without an embedder', [(S, 'if self._embedder is None and not dry_run:', 'if False:')]),
    ('0.3.0: vectors stored without normalizing', [(S, 'return array("f", (v / norm for v in values))', 'return array("f", values)')]),
    ('0.3.0: all-zero vector accepted', [(S, 'if not math.isfinite(norm) or norm == 0.0:', 'if not math.isfinite(norm):')]),
    ('0.3.0: bool accepted in a vector', [(S, 'if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):', 'if not isinstance(x, (int, float)) or not math.isfinite(x):')]),
    ('0.3.0: text accepted in a vector', [(S, 'if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):', 'if isinstance(x, bool) or not math.isfinite(float(x)):')]),
    ('0.3.0: wrong vector size accepted', [(S, '    if n != dim:\n', '    if False:\n')]),
    ('0.3.0: wrong number of vectors accepted', [(S, '            if len(out) != len(texts):', '            if False:')]),
    ('0.3.0: embedder error passes its own message through', [(S, '        except Exception:\n            raise EmbedderError("the embedder failed") from None', '        except Exception:\n            raise')]),
    ('0.3.0: unusable embedder result raises a bare TypeError', [(S, '        except (InvalidEntryError, TypeError):\n            raise EmbedderError', '        except InvalidEntryError:\n            raise EmbedderError')]),
    ('0.3.0: query embedding not checked against the cap', [(S, 'if (row["embedded_tokens"] if row else 0) + tokens > self.embed_quota_tokens:', 'if False:')]),
    ('0.3.0: cap refuses exactly at the cap when reserving', [(S, 'if (row["embedded_tokens"] if row else 0) + tokens > self.embed_quota_tokens:', 'if (row["embedded_tokens"] if row else 0) + tokens >= self.embed_quota_tokens:')]),
    ('0.3.0: embedder calls not counted', [(S, '                       " embed_calls = embed_calls + 1", [tenant, period, tokens])', '                       " embed_calls = embed_calls", [tenant, period, tokens])')]),
    ('0.3.0: embedder tokens not counted', [(S, '" embedded_tokens = embedded_tokens + excluded.embedded_tokens,"', '" embedded_tokens = embedded_tokens,"')]),
    ('0.3.0: the cap never resets (fixed day)', [(S, '        period = self._period(None)\n        with self._tx() as db:\n            if self.embed_quota_tokens is not None:', '        period = "2000-01-01"\n        with self._tx() as db:\n            if self.embed_quota_tokens is not None:')]),
    ('0.3.0: usage hides embedded_tokens', [(S, '"embedded_tokens": row["embedded_tokens"] if row else 0,', '"embedded_tokens": 0,')]),
    ('0.3.0: usage hides embed_calls', [(S, '"embed_calls": row["embed_calls"] if row else 0,', '"embed_calls": 0,')]),
    ('0.3.0: any search mode accepted', [(S, '        if mode not in SEARCH_MODES:', '        if False:')]),
    ('0.3.0: query_vector accepted in keyword mode', [(S, '            if query_vector is not None:\n                raise InvalidEntryError("query_vector needs mode \'vector\' or \'hybrid\'")', "            if False:\n                raise InvalidEntryError('x')")]),
    ('0.3.0: vector query size not limited', [(S, 'check_size(query, MAX_QUERY_BYTES, "query")', 'pass')]),
    ('0.3.0: vector query type not checked', [(S, '        if not isinstance(query, str):\n            raise InvalidEntryError("query must be a string")\n        check_size(query, MAX_QUERY_BYTES', '        if False:\n            raise InvalidEntryError("x")\n        check_size(query, MAX_QUERY_BYTES')]),
    ('0.3.0: vector k not validated', [(S, '        check_size(query, MAX_QUERY_BYTES, "query")\n        if isinstance(k, bool) or not isinstance(k, int) or k < 1:', '        check_size(query, MAX_QUERY_BYTES, "query")\n        if False:')]),
    ('0.3.0: vector max_tokens not validated', [(S, '        top = min(k, self.max_results)\n        if max_tokens is not None and (', '        top = min(k, self.max_results)\n        if False and (')]),
    ('0.3.0: vector min_trust not validated', [(S, '        if min_trust not in TRUSTS:\n            raise InvalidEntryError("invalid min_trust")\n        wanted_kinds', '        if False:\n            raise InvalidEntryError("x")\n        wanted_kinds')]),
    ('0.3.0: vector kinds not validated', [(S, '        if not wanted_kinds or any(x not in KINDS for x in wanted_kinds):', '        if False:')]),
    ('0.3.0: vector search ignores the kinds filter', [(S, '        wanted_kinds = tuple(kinds) if kinds is not None else KINDS', '        wanted_kinds = KINDS')]),
    ('0.3.0: vector search ignores min_trust', [(S, '        trusts = [t for t in TRUSTS if trust_rank(t) >= floor]', '        trusts = list(TRUSTS)')]),
    ('0.3.0: vector search drops the scope', [(S, '        clause, params = _scope_clause(scope, "m")\n        sql = ("SELECT m.*, e.vec AS vec', '        clause, params = "1 = 1", []\n        sql = ("SELECT m.*, e.vec AS vec')]),
    ('0.3.0: vector search ignores the model', [(S, 'f" WHERE e.model = ? AND e.dim = ? AND {clause}"', 'f" WHERE (e.model = ? OR 1 = 1) AND e.dim = ? AND {clause}"')]),
    ('0.3.0: vector search shows superseded entries', [(S, '        args: list = [self.embedding_model, self.embedding_dim, *params, *wanted_kinds, *trusts]\n        if not include_superseded:', '        args: list = [self.embedding_model, self.embedding_dim, *params, *wanted_kinds, *trusts]\n        if False:')]),
    ('0.3.0: vector search shows expired entries', [(S, '        if not include_expired:\n            sql += " AND (m.expires_at IS NULL OR m.expires_at > ?)"\n            args.append(_iso(self._clock()))\n        sql += " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?"', '        if False:\n            sql += " AND (m.expires_at IS NULL OR m.expires_at > ?)"\n            args.append(_iso(self._clock()))\n        sql += " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?"')]),
    ('0.3.0: vector candidate cap ignored', [(S, '        args.append(self.max_vector_candidates)', '        args.append(100000)')]),
    ('0.3.0: vector scan takes the oldest entries first', [(S, '        sql += " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?"\n        args.append(self.max_vector_candidates)', '        sql += " ORDER BY m.created_at ASC, m.rowid ASC LIMIT ?"\n        args.append(self.max_vector_candidates)')]),
    ('0.3.0: damaged vectors not skipped', [(S, '            if len(r["vec"]) != 4 * self.embedding_dim:\n                continue', '            if False:\n                continue')]),
    ('0.3.0: vector results not ordered by similarity', [(S, '        scored.sort(key=lambda s: -s[0])', '        scored.sort(key=lambda s: s[0])')]),
    ('0.3.0: equal scores not newest first', [(S, '        scored.sort(key=lambda s: -s[0])', '        scored.reverse()\n        scored.sort(key=lambda s: -s[0])')]),
    ('0.3.0: similarity does not use the stored vector', [(S, 'sum(map(mul, qvec, _from_blob(r["vec"])))', 'sum(map(mul, qvec, qvec))')]),
    ('0.3.0: blank vector query not short-circuited', [(S, '        elif not query.strip():\n            self._record_served(scope.tenant, 0)\n            return []', '        elif False:\n            self._record_served(scope.tenant, 0)\n            return []')]),
    ('0.3.0: blank vector query not counted as a search', [(S, '        elif not query.strip():\n            self._record_served(scope.tenant, 0)', '        elif not query.strip():\n            pass')]),
    ('0.3.0: vector search without embedder or query_vector', [(S, '        elif self._embedder is None:\n            raise InvalidEntryError("vector search needs an embedder or a query_vector")', "        elif False:\n            raise InvalidEntryError('x')")]),
    ('0.3.0: query embedding not counted', [(S, '            self._reserve_embed(scope.tenant, self._estimate(query))\n', '            pass\n')]),
    ('0.3.0: query_vector not validated', [(S, '            qvec = _unit_vector(query_vector, self.embedding_dim)', "            qvec = array('f', query_vector)")]),
    ('0.3.0: vector token budget not enforced', [(S, '            if max_tokens is not None and used + tokens > max_tokens:\n                continue\n            used += tokens\n            hits.append(SearchHit(entry,', '            if False:\n                continue\n            used += tokens\n            hits.append(SearchHit(entry,')]),
    ('0.3.0: vector k not enforced', [(S, '            if len(hits) >= top:\n                break', '            if False:\n                break')]),
    ('0.3.0: vector k not capped at max_results', [(S, '        top = min(k, self.max_results)', '        top = k')]),
    ('0.3.0: vector served tokens not counted', [(S, '            hits.append(SearchHit(entry, float(score), tokens))\n        self._record_served(scope.tenant, used)', '            hits.append(SearchHit(entry, float(score), tokens))\n        self._record_served(scope.tenant, 0)')]),
    ('0.3.0: hybrid keyword part is cut to one result', [(S, '            keyword = self._keyword_search(scope, query, k=self.max_results,', '            keyword = self._keyword_search(scope, query, k=1,')]),
    ('0.3.0: hybrid counts the search twice', [(S, '                                           max_tokens=None, record=False)', '                                           max_tokens=None, record=True)')]),
    ('0.3.0: hybrid keyword part shows expired entries', [(S, '                                           include_superseded=include_superseded, include_expired=include_expired,\n                                           max_tokens=None, record=False)', '                                           include_superseded=include_superseded, include_expired=True,\n                                           max_tokens=None, record=False)')]),
    ('0.3.0: hybrid keyword part shows superseded entries', [(S, '                                           include_superseded=include_superseded, include_expired=include_expired,\n                                           max_tokens=None, record=False)', '                                           include_superseded=True, include_expired=include_expired,\n                                           max_tokens=None, record=False)')]),
    ('0.3.0: hybrid keyword part ignores the kinds filter', [(S, '            keyword = self._keyword_search(scope, query, k=self.max_results, kinds=kinds,', '            keyword = self._keyword_search(scope, query, k=self.max_results, kinds=None,')]),
    ('0.3.0: hybrid keyword part ignores min_trust', [(S, '            keyword = self._keyword_search(scope, query, k=self.max_results, kinds=kinds, min_trust=min_trust,', '            keyword = self._keyword_search(scope, query, k=self.max_results, kinds=kinds, min_trust="untrusted",')]),
    ('0.3.0: hybrid keyword rank not used', [(S, '                fused[h.entry.id] = [1.0 / (RRF_K + rank), h.entry, h.tokens]', '                fused[h.entry.id] = [0.0, h.entry, h.tokens]')]),
    ('0.3.0: hybrid vector rank not added to a keyword hit', [(S, '                    fused[entry.id][0] += 1.0 / (RRF_K + rank)', '                    fused[entry.id][0] += 0')]),
    ('0.3.0: hybrid vector-only hits get no score', [(S, '                    fused[entry.id] = [1.0 / (RRF_K + rank), entry, tokens]', '                    fused[entry.id] = [0.0, entry, tokens]')]),
    ('0.3.0: reciprocal rank constant changed', [(S, 'RRF_K = 60\n', 'RRF_K = 1\n')]),
    ('0.3.0: hybrid results not ordered by fused score', [(S, '            merged.sort(key=lambda f: -f[0])', '            merged.sort(key=lambda f: f[0])')]),
    ('0.3.0: sharded embed_pending goes to the wrong shard', [(SH, 'return self._run(scope, lambda s, sc: s.embed_pending(sc, **kw))', 'return self._run(Scope("zzz-other"), lambda s, sc: s.embed_pending(sc, **kw))')]),
    ('0.3.0: sharded embed_pending drops its options', [(SH, 'lambda s, sc: s.embed_pending(sc, **kw)', 'lambda s, sc: s.embed_pending(sc)')]),
    # encrypted export and import (0.3.1). Dropped as equivalent: making the newline optional in the line pattern
    # (a last line without its newline loses its final character in the next step and fails to decode anyway).
    ('encrypted context ignores the header hash', [(X, '    return LABEL + header_hash + struct.pack(">Q", i) + user', '    return LABEL + struct.pack(">Q", i) + user')]),
    ('encrypted context ignores the line position', [(X, '    return LABEL + header_hash + struct.pack(">Q", i) + user', '    return LABEL + header_hash + user')]),
    ("encrypted context ignores the caller's context", [(X, '    return LABEL + header_hash + struct.pack(">Q", i) + user', '    return LABEL + header_hash + struct.pack(">Q", i)')]),
    ('encrypted context ignores the label', [(X, '    return LABEL + header_hash + struct.pack(">Q", i) + user', '    return header_hash + struct.pack(">Q", i) + user')]),
    ('context type not checked', [(X, '    elif not isinstance(context, (bytes, bytearray)):\n        raise InvalidEntryError("context must be str or bytes")', '    elif False:\n        raise InvalidEntryError("context must be str or bytes")')]),
    ('context size not checked', [(X, '    check_size(context, MAX_CONTEXT_BYTES, "context")\n', '    pass\n')]),
    ('context limit raised', [(X, 'MAX_CONTEXT_BYTES = 1024', 'MAX_CONTEXT_BYTES = 4096')]),
    ('key and passphrase both allowed', [(X, '    if key is not None and passphrase is not None:\n        raise InvalidEntryError(f"give {who} or passphrase, not both")', '    if False:\n        raise InvalidEntryError(f"give {who} or passphrase, not both")')]),
    ('context allowed without a key', [(X, '        if context is not None:\n            raise InvalidEntryError(f"context needs {who} or passphrase")', '        if False:\n            raise InvalidEntryError(f"context needs {who} or passphrase")')]),
    ('key type not checked', [(X, '        if type(key) is not Key and type(key) is not KeyRing:', '        if False:')]),
    ('passphrase type not checked', [(X, '    elif not isinstance(passphrase, (str, SecretStr)):', '    elif False:')]),
    ('header field base64 not canonical', [(X, '    if len(raw) != size or base64.b64encode(raw).decode("ascii") != value:', '    if len(raw) != size:')]),
    ('header field length not checked', [(X, '    if len(raw) != size or base64.b64encode(raw).decode("ascii") != value:', '    if base64.b64encode(raw).decode("ascii") != value:')]),
    ('header field type not checked', [(X, '    if not isinstance(value, str):\n        raise InvalidEntryError(_UNSUPPORTED)\n    try:', '    if False:\n        raise InvalidEntryError(_UNSUPPORTED)\n    try:')]),
    ('passphrase file opened without a passphrase', [(X, '        if passphrase is None:\n            raise InvalidEntryError("this file was encrypted with a passphrase: give passphrase")', '        if False:\n            raise InvalidEntryError("this file was encrypted with a passphrase: give passphrase")')]),
    ('key file opened without a key', [(X, '        if decrypt_with is None:\n            raise InvalidEntryError("this file was encrypted with a key: give decrypt_with")', '        if False:\n            raise InvalidEntryError("this file was encrypted with a key: give decrypt_with")')]),
    ('unknown kdf accepted', [(X, '    else:\n        raise InvalidEntryError(_UNSUPPORTED)\n    header_hash = hashlib.sha256(header_raw[:-1]).digest()', '    else:\n        keys = decrypt_with\n    header_hash = hashlib.sha256(header_raw[:-1]).digest()')]),
    ('header count may be a bool', [(X, '    if isinstance(count, bool) or not isinstance(count, int) or count < 0 or not header_raw.endswith(b"\\n"):', '    if not isinstance(count, int) or count < 0 or not header_raw.endswith(b"\\n"):')]),
    ('header count may be negative', [(X, '    if isinstance(count, bool) or not isinstance(count, int) or count < 0 or not header_raw.endswith(b"\\n"):', '    if isinstance(count, bool) or not isinstance(count, int) or not header_raw.endswith(b"\\n"):')]),
    ('header count may be any type', [(X, '    if isinstance(count, bool) or not isinstance(count, int) or count < 0 or not header_raw.endswith(b"\\n"):', '    if isinstance(count, bool) or count < 0 or not header_raw.endswith(b"\\n"):')]),
    ('header may lack its newline', [(X, '    if isinstance(count, bool) or not isinstance(count, int) or count < 0 or not header_raw.endswith(b"\\n"):', '    if isinstance(count, bool) or not isinstance(count, int) or count < 0:')]),
    ('entry limit checked only after decrypting', [(X, '    if count > max_entries:\n        raise LimitError(f"file has more than {max_entries} entries")', '    if False:\n        raise LimitError(f"file has more than {max_entries} entries")')]),
    ('file_id not checked', [(X, '    _b64_exact(header.get("file_id"), FILE_ID_BYTES)\n', '    pass\n')]),
    ('header version not checked', [(X, 'obj.get("format") == FORMAT and obj.get("version") == ENC_VERSION:', 'obj.get("format") == FORMAT:')]),
    ('header format not checked', [(X, 'obj.get("format") == FORMAT and obj.get("version") == ENC_VERSION:', 'obj.get("version") == ENC_VERSION:')]),
    ('header may be any JSON value', [(X, '    if isinstance(obj, dict) and obj.get("format")', '    if obj.get("format")')]),
    ('plain file accepted when a key is given', [(X, '    if header is None:\n        if want:', '    if header is None:\n        if False:')]),
    ('encrypted file accepted without a key', [(X, '    if not want:\n        raise InvalidEntryError("this export file is encrypted: give decrypt_with or passphrase")', '    if False:\n        raise InvalidEntryError("this export file is encrypted: give decrypt_with or passphrase")')]),
    ('a flood of blank lines is not cut off', [(X, '        if total > max_bytes:\n            break  # the plain reader reports the limit', '        if False:\n            break  # the plain reader reports the limit')]),
    ('first blank line taken for the header', [(X, '        if raw.strip():\n            header_raw = raw', '        if True:\n            header_raw = raw')]),
    ('lines already read are not given back', [(X, '        if self._i < len(self._lines):', '        if False:')]),
    ('blank lines lose their line numbers', [(X, '        if raw == b"\\n":\n            pieces.append(b"\\n")\n            continue', '        if raw == b"\\n":\n            continue')]),
    ('leading blank lines lose their line numbers', [(X, 'pieces: List[bytes] = [b"\\n" * (n - 1),', 'pieces: List[bytes] = [b"",')]),
    ('encrypted file size not limited', [(X, '        if raw_total > 2 * max_bytes:', '        if False:')]),
    ('encrypted file size limit is one times max_bytes', [(X, '        if raw_total > 2 * max_bytes:\n            raise LimitError(f"file is larger than {2 * max_bytes} bytes")', '        if raw_total > max_bytes:\n            raise LimitError(f"file is larger than {2 * max_bytes} bytes")')]),
    ('encrypted line length not limited', [(X, '        if len(raw) > MAX_ENC_LINE_BYTES:', '        if False:')]),
    ('encrypted line limit lowered', [(X, 'MAX_ENC_LINE_BYTES = 90000', 'MAX_ENC_LINE_BYTES = 60000')]),
    ('extra lines not refused', [(X, '        if i > count:\n            raise InvalidEntryError(_COUNT)', '        if False:\n            raise InvalidEntryError(_COUNT)')]),
    ('line format not checked', [(X, '        if not _LINE.fullmatch(raw):', '        if False:')]),
    ('line base64 not canonical', [(X, '        if base64.b64encode(envelope) != raw[:-1]:', '        if False:')]),
    ('newline inside a decrypted entry accepted', [(X, '        if b"\\n" in plain:  # would add lines the header did not count', '        if False:')]),
    ('scrypt settings weakened', [(X, 'SCRYPT_SETTINGS = (15, 8, 1)', 'SCRYPT_SETTINGS = (14, 8, 1)')]),
    ('salt not random', [(X, '        salt = os.urandom(SALT_BYTES)', '        salt = bytes(SALT_BYTES)')]),
    ('file_id not random', [(X, '    file_id = os.urandom(FILE_ID_BYTES)', '    file_id = bytes(FILE_ID_BYTES)')]),
    ('header count wrong', [(X, 'header: Dict[str, Any] = {"count": count,', 'header: Dict[str, Any] = {"count": 0,')]),
    ('encrypted import never reads the encrypted file', [(S, '        stream, encrypted = exportcrypto.open_import(stream, decrypt_with, passphrase, context, max_entries, max_bytes)', '        encrypted = False')]),
    ('encrypted import not marked in the audit log', [(S, '{"imported": imported, "skipped": skipped, "encrypted": True})', '{"imported": imported, "skipped": skipped})')]),
    ('plain import marked as encrypted in the audit log', [(S, '            if encrypted:\n                self._log("memory.import"', '            if True:\n                self._log("memory.import"')]),
    ('encrypted export not marked in the audit log', [(S, '{"count": len(rows), "encrypted": True})', '{"count": len(rows)})')]),
    ('encrypted export not audited', [(S, '            self._log("memory.export", scope, {"count": len(rows), "encrypted": True})', '            pass')]),
    ('encrypted export ignores the scope', [(S, '    def _export_encrypted_rows(self, scope: Scope) -> List[Dict[str, Any]]:\n        scope = require_scope(scope)\n        clause, params = _scope_clause(scope)\n', '    def _export_encrypted_rows(self, scope: Scope) -> List[Dict[str, Any]]:\n        scope = require_scope(scope)\n        clause, params = "1 = 1", []\n')]),
    ('encryption never used on export', [(S, '        if not encrypted:\n            entries = self.export(scope)', '        if True:\n            entries = self.export(scope)')]),
    ('encrypted file written without its header', [(S, '                    f.write(plan.header_line)', '                    pass')]),
    ('encrypted lines numbered from zero', [(S, 'for i, e in enumerate(entries, 1):', 'for i, e in enumerate(entries, 0):')]),
    ('sharded export drops the encryption options', [(SH, 's.export_file(sc, path, **options))', 's.export_file(sc, path))')]),
    # --- consolidation (0.4.0, design #1766)
    ('consolidate: the default is a real run', [(S, 'dry_run: bool = True,\n                    older_than', 'dry_run: bool = False,\n                    older_than')]),
    ('consolidate: dry_run is not checked', [(S, 'if not isinstance(dry_run, bool):\n            raise InvalidEntryError("dry_run must be True or False")', 'if False:\n            raise InvalidEntryError("dry_run must be True or False")')]),
    ('consolidate: older_than type is not checked', [(S, 'if not isinstance(older_than, timedelta) or older_than <= timedelta(0)', 'if older_than <= timedelta(0)')]),
    ('consolidate: older_than zero is allowed', [(S, 'older_than <= timedelta(0) or', 'older_than < timedelta(0) or')]),
    ('consolidate: older_than upper limit is moved', [(S, 'older_than > timedelta(days=36500)', 'older_than > timedelta(days=36501)')]),
    ('consolidate: kinds as text is allowed', [(S, 'if isinstance(kinds, str) or not isinstance(kinds, (list, tuple)):', 'if False:')]),
    ('consolidate: empty kinds are allowed', [(S, 'if not kinds or len(set(kinds)) != len(kinds) or not all(k in KINDS for k in kinds):', 'if len(set(kinds)) != len(kinds) or not all(k in KINDS for k in kinds):')]),
    ('consolidate: duplicate kinds are allowed', [(S, 'if not kinds or len(set(kinds)) != len(kinds) or not all(k in KINDS for k in kinds):', 'if not kinds or not all(k in KINDS for k in kinds):')]),
    ('consolidate: unknown kinds are allowed', [(S, 'if not kinds or len(set(kinds)) != len(kinds) or not all(k in KINDS for k in kinds):', 'if not kinds or len(set(kinds)) != len(kinds):')]),
    ('consolidate: min_group lower bound is moved', [(S, '("min_group", min_group, 2, 50)', '("min_group", min_group, 1, 50)')]),
    ('consolidate: max_group upper bound is moved', [(S, '("max_group", max_group, 2, 50)', '("max_group", max_group, 2, 51)')]),
    ('consolidate: max_group_tokens lower bound is moved', [(S, '("max_group_tokens", max_group_tokens, 1, 100000)', '("max_group_tokens", max_group_tokens, 0, 100000)')]),
    ('consolidate: max_group_tokens upper bound is moved', [(S, '("max_group_tokens", max_group_tokens, 1, 100000)', '("max_group_tokens", max_group_tokens, 1, 100001)')]),
    ('consolidate: max_groups lower bound is moved', [(S, '("max_groups", max_groups, 1, 100)', '("max_groups", max_groups, 0, 100)')]),
    ('consolidate: max_groups upper bound is moved', [(S, '("max_groups", max_groups, 1, 100)', '("max_groups", max_groups, 1, 101)')]),
    ('consolidate: bool counts as an int', [(S, 'if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:', 'if not isinstance(v, int) or not low <= v <= high:')]),
    ('consolidate: a backwards group range is allowed', [(S, 'if max_group < min_group:\n            raise', 'if False:\n            raise')]),
    ('consolidate: unknown sources mode is allowed', [(S, 'if sources not in ("retire", "delete"):', 'if False:')]),
    ('consolidate: max_ratio lower bound is moved', [(S, 'not 0.05 <= max_ratio <= 0.9', 'not 0.0 <= max_ratio <= 0.9')]),
    ('consolidate: max_ratio upper bound is moved', [(S, 'not 0.05 <= max_ratio <= 0.9', 'not 0.05 <= max_ratio <= 1.0')]),
    ('consolidate: max_ratio type is not checked', [(S, 'if isinstance(max_ratio, bool) or not isinstance(max_ratio, (int, float)) or', 'if')]),
    ('consolidate: summarizer type is not checked', [(S, 'if summarizer is not None and not callable(summarizer):', 'if False:')]),
    ('consolidate: a real run without a summarizer is allowed', [(S, 'if summarizer is None and not dry_run:', 'if False:')]),
    ('consolidate: the quota option is not checked', [(S, '("embed_quota_tokens", embed_quota_tokens), ("consolidate_quota_tokens", consolidate_quota_tokens)):', '("embed_quota_tokens", embed_quota_tokens)):')]),
    ('consolidate: the age cut-off is ignored', [(S, 'args = [*params, *kinds, _iso(now - older_than)]', 'args = [*params, *kinds, _iso(now)]')]),
    ('consolidate: the age boundary includes the cut-off', [(S, 'AND created_at < ?")\n        args', 'AND created_at <= ?")\n        args')]),
    ('consolidate: superseded entries are eligible', [(S, "AND superseded_by IS NULL AND kind IN ({','.join('?' * len(kinds))})", "AND kind IN ({','.join('?' * len(kinds))})")]),
    ('consolidate: entries with an expiry date are eligible', [(S, 'AND expires_at IS NULL AND created_at < ?")\n        args', 'AND created_at < ?")\n        args')]),
    ('consolidate: other kinds are eligible', [(S, 'AND kind IN ({\',\'.join(\'?\' * len(kinds))})"\n                " AND expires_at IS NULL AND created_at < ?")', 'AND kind NOT IN ({\',\'.join(\'?\' * len(kinds))})"\n                " AND expires_at IS NULL AND created_at < ?")')]),
    ('consolidate: groups are oldest-last', [(S, 'ORDER BY first, tenant, subject, agent, session, trust"', 'ORDER BY first DESC, tenant, subject, agent, session, trust"')]),
    ('consolidate: entries inside a group are newest-first', [(S, 'AND session IS ? AND trust = ? ORDER BY created_at, rowid LIMIT ?', 'AND session IS ? AND trust = ? ORDER BY created_at DESC, rowid LIMIT ?')]),
    ('consolidate: groups mix scopes', [(S, 'AND tenant = ? AND subject IS ? AND agent IS ?"', 'AND tenant = ? AND (subject IS ? OR 1 = 1) AND agent IS ?"')]),
    ('consolidate: groups mix trust levels', [(S, 'AND session IS ? AND trust = ? ORDER BY created_at, rowid LIMIT ?', 'AND session IS ? AND (trust = ? OR 1 = 1) ORDER BY created_at, rowid LIMIT ?')]),
    ('consolidate: the key ignores the subject', [(S, 'GROUP BY tenant, subject, agent, session, trust ORDER BY first', 'GROUP BY tenant, agent, session, trust ORDER BY first')]),
    ('consolidate: the key ignores the trust', [(S, 'GROUP BY tenant, subject, agent, session, trust ORDER BY first', 'GROUP BY tenant, subject, agent, session ORDER BY first')]),
    ('consolidate: a key with exactly min_group entries is skipped', [(S, 'if k["n"] < min_group:', 'if k["n"] <= min_group:')]),
    ('consolidate: the group count is not limited inside a key', [(S, '                    if len(groups) < max_groups:\n                        groups.append(', '                    if True:\n                        groups.append(')]),
    ('consolidate: an oversize entry is not counted', [(S, 'bump("entry_too_big")', 'pass')]),
    ('consolidate: a short chunk is kept', [(S, '            if len(cur) >= min_group:\n                out.append(cur)\n            cur, total = [], 0', '            if len(cur) >= 1:\n                out.append(cur)\n            cur, total = [], 0')]),
    ('consolidate: a short leftover is kept', [(S, '    if len(cur) >= min_group:\n        out.append(cur)\n    return out, big', '    if len(cur) >= 1:\n        out.append(cur)\n    return out, big')]),
    ('consolidate: an entry of exactly max_tokens is left out', [(S, 'if r["tokens"] > max_tokens:', 'if r["tokens"] >= max_tokens:')]),
    ('consolidate: a group may hold one entry too many', [(S, 'if cur and (len(cur) >= max_group or', 'if cur and (len(cur) > max_group or')]),
    ('consolidate: a group may hold one token too many', [(S, 'or total + r["tokens"] > max_tokens):', 'or total + r["tokens"] >= max_tokens):')]),
    ('consolidate: the token limit is ignored when cutting', [(S, 'or total + r["tokens"] > max_tokens):', 'or False):')]),
    ('consolidate: importance is not the highest', [(S, 'max(r["importance"] for r in c)', 'min(r["importance"] for r in c)')]),
    ('consolidate: a group takes the wrong scope', [(S, 'groups.append(_Group(Scope(k["tenant"], k["subject"], k["agent"], k["session"]), k["trust"],', 'groups.append(_Group(Scope(k["tenant"]), k["trust"],')]),
    ('consolidate: the dry run is not used', [(S, '        if dry_run:\n            chosen', '        if False:\n            chosen')]),
    ('consolidate: the dry run ignores the cap', [(S, 'if room is not None and total + g.tokens > room:\n                    bump("cap")\n                    break\n                chosen.append(g)', 'if False:\n                    bump("cap")\n                    break\n                chosen.append(g)')]),
    ('consolidate: the dry run cap boundary is off', [(S, 'if room is not None and total + g.tokens > room:', 'if room is not None and total + g.tokens >= room:')]),
    ('consolidate: the dry run reports the wrong saving', [(S, 'sum(g.tokens - _summary_cap(g.tokens, max_ratio) for g in chosen)', 'sum(g.tokens for g in chosen)')]),
    ('consolidate: the dry run remaining is wrong', [(S, 'remaining=eligible - consumed, dry_run=True, skipped=skipped)', 'remaining=eligible, dry_run=True, skipped=skipped)')]),
    ('consolidate: the real remaining is wrong', [(S, 'remaining=eligible - consumed, dry_run=False, skipped=skipped)', 'remaining=eligible, dry_run=False, skipped=skipped)')]),
    ('consolidate: the cap room ignores what was used', [(S, 'room = self.consolidate_quota_tokens - (used["consolidated_tokens"] if used else 0)', 'room = self.consolidate_quota_tokens')]),
    ('consolidate: the cap is not reserved', [(S, 'self._reserve_consolidate(g.scope.tenant, g.tokens)', 'pass')]),
    ('consolidate: the cap boundary is off', [(S, '+ tokens > self.consolidate_quota_tokens:', '+ tokens >= self.consolidate_quota_tokens:')]),
    ('consolidate: the cap is not enforced', [(S, 'if self.consolidate_quota_tokens is not None:\n                row = db.execute("SELECT consolidated_tokens', 'if False:\n                row = db.execute("SELECT consolidated_tokens')]),
    ('consolidate: the reserved tokens are not counted', [(S, 'consolidated_tokens = consolidated_tokens + excluded.consolidated_tokens,', 'consolidated_tokens = consolidated_tokens + 0,')]),
    ('consolidate: the calls are not counted', [(S, 'consolidate_calls = consolidate_calls + 1", [tenant, period, tokens])', 'consolidate_calls = consolidate_calls + 0", [tenant, period, tokens])')]),
    ('consolidate: the cap is counted per day wrongly', [(S, 'row = db.execute("SELECT consolidated_tokens FROM usage WHERE tenant = ? AND period = ?",\n                                 [tenant, period]).fetchone()', 'row = db.execute("SELECT consolidated_tokens FROM usage WHERE tenant = ? AND period <> ?",\n                                 [tenant, period]).fetchone()')]),
    ('consolidate: the run goes on after the cap', [(S, 'except QuotaExceededError:\n                bump("cap")\n                break', 'except QuotaExceededError:\n                bump("cap")\n                continue')]),
    ('consolidate: the cap is not reported', [(S, 'bump("cap")\n                break\n            sent', 'break\n            sent')]),
    ('consolidate: the dry run cap is not reported', [(S, 'bump("cap")\n                    break\n                chosen.append(g)', 'break\n                chosen.append(g)')]),
    ('consolidate: tokens sent are not counted', [(S, '            sent += g.tokens\n', '')]),
    ('consolidate: calls are not counted', [(S, '            sent += g.tokens\n            calls += 1\n', '            sent += g.tokens\n')]),
    ('consolidate: the quota columns are not migrated', [(S, '("embedded_tokens", "embed_calls", "consolidated_tokens", "consolidate_calls")', '("embedded_tokens", "embed_calls")')]),
    ('consolidate: usage hides the consolidation tokens', [(S, '"consolidated_tokens": row["consolidated_tokens"] if row else 0,', '"consolidated_tokens": 0,')]),
    ('consolidate: usage hides the consolidation calls', [(S, '"consolidate_calls": row["consolidate_calls"] if row else 0}', '"consolidate_calls": 0}')]),
    ('consolidate: the summarizer failure is not wrapped', [(S, '        except Exception:\n            raise SummarizerError("the summarizer failed") from None', '        except KeyError:\n            raise SummarizerError("the summarizer failed") from None')]),
    ('consolidate: the summarizer failure message holds text', [(S, 'raise SummarizerError("the summarizer failed") from None', 'raise SummarizerError("the summarizer failed: " + texts[0]) from None')]),
    ('consolidate: a non-text result is accepted', [(S, 'if not isinstance(out, str) or not out.strip():', 'if not out.strip():')]),
    ('consolidate: a blank result is accepted', [(S, 'if not isinstance(out, str) or not out.strip():', 'if not isinstance(out, str):')]),
    ('consolidate: the summarizer gets the group list itself', [(S, 'out = summarizer(list(texts))', 'out = summarizer(texts)')]),
    ('consolidate: the size limit is off by one', [(S, 'if len(out.encode("utf-8")) > self.max_text_bytes:', 'if len(out.encode("utf-8")) >= self.max_text_bytes:')]),
    ('consolidate: the size limit is not checked', [(S, 'if len(out.encode("utf-8")) > self.max_text_bytes:\n                bump("too_big")', 'if False:\n                bump("too_big")')]),
    ('consolidate: the size reason is not reported', [(S, 'bump("too_big")', 'pass')]),
    ('consolidate: the ratio boundary is off', [(S, 'if self._estimate(out) > _summary_cap(g.tokens, max_ratio):', 'if self._estimate(out) >= _summary_cap(g.tokens, max_ratio):')]),
    ('consolidate: the ratio is not checked', [(S, 'if self._estimate(out) > _summary_cap(g.tokens, max_ratio):\n                bump("not_smaller")', 'if False:\n                bump("not_smaller")')]),
    ('consolidate: the ratio reason is not reported', [(S, 'bump("not_smaller")', 'pass')]),
    ('consolidate: the summary cap is one too big', [(S, 'return max(1, int(tokens * max_ratio))', 'return max(1, int(tokens * max_ratio) + 1)')]),
    ('consolidate: the summary cap ignores the ratio', [(S, 'return max(1, int(tokens * max_ratio))', 'return max(1, int(tokens * 0.99))')]),
    ('consolidate: owner trust is kept', [(S, 'trust = g.trust if trust_rank(g.trust) <= trust_rank("model") else "model"', 'trust = g.trust')]),
    ('consolidate: trust is raised to owner', [(S, 'trust = g.trust if trust_rank(g.trust) <= trust_rank("model") else "model"', 'trust = "owner"')]),
    ('consolidate: trust is lowered to untrusted', [(S, 'trust = g.trust if trust_rank(g.trust) <= trust_rank("model") else "model"', 'trust = "untrusted"')]),
    ('consolidate: the summary has the wrong source', [(S, 'new = self._insert(db, g.scope, out, "summary", CONSOLIDATION_SOURCE, trust', 'new = self._insert(db, g.scope, out, "summary", "api", trust')]),
    ('consolidate: the summary forgets its sources', [(S, 'g.ids, meta_json)', '[], meta_json)')]),
    ('consolidate: the summary has no metadata', [(S, '{"sources": len(g.ids), "mode": sources})', '{})')]),
    ('consolidate: a changed source is not noticed', [(S, 'if len(same) != len(g.ids) or any(same[i]["superseded_by"] is not None or same[i]["text"] != t', 'if len(same) != len(g.ids) or any(False or same[i]["text"] != t')]),
    ('consolidate: an edited source is not noticed', [(S, 'any(same[i]["superseded_by"] is not None or same[i]["text"] != t', 'any(same[i]["superseded_by"] is not None or False')]),
    ('consolidate: a missing source is not noticed', [(S, 'if len(same) != len(g.ids) or any(', 'if any(')]),
    ('consolidate: the re-check ignores the scope', [(S, 'f"SELECT id, text, superseded_by FROM memories WHERE id IN ({marks}) AND {clause}",\n                        [*g.ids, *params]).fetchall()}', 'f"SELECT id, text, superseded_by FROM memories WHERE id IN ({marks}) AND 1 = 1",\n                        g.ids).fetchall()}')]),
    ('consolidate: a changed group is not reported', [(S, 'except _Changed:\n                bump("changed")', 'except _Changed:\n                pass')]),
    ('consolidate: a quota refusal is not reported', [(S, 'except QuotaExceededError:\n                bump("quota")', 'except QuotaExceededError:\n                pass')]),
    ('consolidate: the sources are not retired', [(S, 'db.execute(f"UPDATE memories SET superseded_by = ? WHERE id IN ({marks})", [new.id, *g.ids])', 'pass')]),
    ('consolidate: the sources are retired to the wrong id', [(S, 'db.execute(f"UPDATE memories SET superseded_by = ? WHERE id IN ({marks})", [new.id, *g.ids])', 'db.execute(f"UPDATE memories SET superseded_by = ? WHERE id IN ({marks})", [g.ids[0], *g.ids])')]),
    ('consolidate: retire is used even when delete is asked', [(S, '                    if sources == "delete":  #', '                    if False:  #')]),
    ('consolidate: delete is used even when retire is asked', [(S, '                    if sources == "retire":\n', '                    if sources == "delete":\n')]),
    ('consolidate: the sources are not deleted', [(S, 'db.execute(f"DELETE FROM memories WHERE id IN ({marks})", g.ids)', 'pass')]),
    ('consolidate: the summary is written before the sources are deleted', [(S, '                    if sources == "delete":  # first, so that a tenant at its quota has room for the summary\n                        db.execute(f"DELETE FROM memories WHERE id IN ({marks})", g.ids)\n                    new = self._insert(db, g.scope, out, "summary", CONSOLIDATION_SOURCE, trust, g.importance, exp,\n                                       g.ids, meta_json)', '                    new = self._insert(db, g.scope, out, "summary", CONSOLIDATION_SOURCE, trust, g.importance, exp,\n                                       g.ids, meta_json)\n                    if sources == "delete":\n                        db.execute(f"DELETE FROM memories WHERE id IN ({marks})", g.ids)')]),
    ('consolidate: the group is not audited', [(S, 'self._log("memory.consolidate", scope, {"summary": new.id, "sources": len(g.ids), "mode": sources,\n                                                           "tokens_in": g.tokens, "tokens_out": new.tokens})', 'pass')]),
    ('consolidate: the audit holds the summary text', [(S, '{"summary": new.id, "sources": len(g.ids), "mode": sources,\n                                                           "tokens_in": g.tokens, "tokens_out": new.tokens}', '{"summary": new.id, "sources": len(g.ids), "mode": sources,\n                                                           "tokens_in": g.tokens, "tokens_out": new.tokens, "text": out}')]),
    ('consolidate: the audit holds the wrong mode', [(S, '"sources": len(g.ids), "mode": sources,\n                                                           "tokens_in"', '"sources": len(g.ids), "mode": "retire",\n                                                           "tokens_in"')]),
    ('consolidate: written is not counted', [(S, '            written += 1\n', '')]),
    ('consolidate: consumed is not counted', [(S, '            consumed += len(g.ids)\n', '')]),
    ('consolidate: the saving is not counted', [(S, '            saved += g.tokens - new.tokens\n', '')]),
    ('consolidate: restore accepts any entry', [(S, 'if row["kind"] != "summary" or row["source"] != CONSOLIDATION_SOURCE:', 'if False:')]),
    ('consolidate: restore accepts any summary', [(S, 'if row["kind"] != "summary" or row["source"] != CONSOLIDATION_SOURCE:', 'if row["kind"] != "summary":')]),
    ('consolidate: restore accepts any consolidation source entry', [(S, 'if row["kind"] != "summary" or row["source"] != CONSOLIDATION_SOURCE:', 'if row["source"] != CONSOLIDATION_SOURCE:')]),
    ('consolidate: restore accepts a replaced summary', [(S, 'if row["superseded_by"] is not None:\n                raise InvalidEntryError("the summary was replaced")', 'if False:\n                raise InvalidEntryError("the summary was replaced")')]),
    ('consolidate: restore accepts deleted sources', [(S, 'if not ids or retired != len(ids):', 'if not ids:')]),
    ('consolidate: restore accepts a summary without sources', [(S, 'if not ids or retired != len(ids):', 'if retired != len(ids):')]),
    ('consolidate: restore counts sources retired elsewhere', [(S, 'f"SELECT COUNT(*) FROM memories WHERE id IN ({marks}) AND superseded_by = ?",\n                                 [*ids, summary_id]).fetchone()[0] if ids else 0', 'f"SELECT COUNT(*) FROM memories WHERE id IN ({marks}) AND superseded_by IS NOT NULL",\n                                 ids).fetchone()[0] if ids else 0')]),
    ('consolidate: restore does not free the sources', [(S, 'db.execute(f"UPDATE memories SET superseded_by = NULL WHERE id IN ({marks}) AND superseded_by = ?",\n                       [*ids, summary_id])', 'pass')]),
    ('consolidate: restore frees sources of other summaries', [(S, 'UPDATE memories SET superseded_by = NULL WHERE id IN ({marks}) AND superseded_by = ?",\n                       [*ids, summary_id])', 'UPDATE memories SET superseded_by = NULL WHERE id IN ({marks}) AND superseded_by = ?",\n                       [*ids, summary_id]) if False else db.execute(f"UPDATE memories SET superseded_by = NULL WHERE superseded_by IS NOT NULL")')]),
    ('consolidate: restore keeps the summary', [(S, 'db.execute("DELETE FROM memories WHERE id = ?", [summary_id])\n            self._log("memory.restore"', 'self._log("memory.restore"')]),
    ('consolidate: restore is not audited', [(S, 'self._log("memory.restore", scope, {"summary": summary_id, "sources": len(ids)})', 'pass')]),
    ('consolidate: restore returns a wrong count', [(S, '        return len(ids)\n\n    def export', '        return len(ids) + 1\n\n    def export')]),
    ('consolidate: restore ignores the scope', [(S, 'row = self._visible(db, scope, summary_id)\n            if row["kind"] != "summary"', 'row = db.execute("SELECT * FROM memories WHERE id = ?", [summary_id]).fetchone()\n            if row is None:\n                raise NotFoundError("no such entry")\n            if row["kind"] != "summary"')]),
    ('consolidate: the result is not frozen', [(M, '@dataclass(frozen=True)\nclass ConsolidateResult:', '@dataclass\nclass ConsolidateResult:')]),
    ('consolidate: the source name is another word', [(M, 'CONSOLIDATION_SOURCE = "consolidation"', 'CONSOLIDATION_SOURCE = "consolidated"')]),
    ('consolidate: the summarizer error is not a store error', [(M, 'class SummarizerError(MemoryStoreError):', 'class SummarizerError(Exception):')]),
    ('consolidate: sharded consolidate drops the summarizer', [(SH, 'lambda s, sc: s.consolidate(sc, summarizer, **kw))', 'lambda s, sc: s.consolidate(sc, None, **kw))')]),
    ('consolidate: sharded consolidate drops the options', [(SH, 'lambda s, sc: s.consolidate(sc, summarizer, **kw))', 'lambda s, sc: s.consolidate(sc, summarizer))')]),
    ('consolidate: sharded restore uses the wrong id', [(SH, 'lambda s, sc: s.restore(sc, summary_id))', 'lambda s, sc: s.restore(sc, str(sc)))')]),
    ('review: lookup ignores the scope', [(RV, 'row = db.execute(f"SELECT * FROM proposals WHERE id = ? AND {clause}", [proposal_id, *params]).fetchone()', 'row = db.execute("SELECT * FROM proposals WHERE id = ?", [proposal_id]).fetchone()')]),
    ('review: list ignores the scope', [(RV, 'sql = f"SELECT * FROM proposals WHERE {clause} AND state = ?"\n            args = [*params, state]', 'sql = "SELECT * FROM proposals WHERE state = ?"\n            args = [state]')]),
    ('review: decided proposals can change', [(RV, 'if row["state"] != "pending":', 'if False:')]),
    ('review: expired can be decided', [(RV, 'if row["created_at"] <= self._before(store, self.pending_days):', 'if False:')]),
    ('review: expired are listed', [(RV, 'sql += " AND created_at > ?"\n                args.append(self._before(store, self.pending_days))', 'pass')]),
    ('review: closing keeps the text', [(RV, "SET state = ?, text = '', decided_at", 'SET state = ?, decided_at')]),
    ('review: hash not compared to the caller', [(RV, 'text_hash != actual or actual != row["text_hash"]', 'actual != row["text_hash"]')]),
    ('review: stored hash not rechecked', [(RV, 'text_hash != actual or actual != row["text_hash"]', 'text_hash != actual')]),
    ('review: default trust is owner', [(RV, 'trust: str = "model") -> MemoryEntry:', 'trust: str = "owner") -> MemoryEntry:')]),
    ('review: approver not checked', [(RV, '        _name("approver", approver)\n        if trust not', '        if trust not')]),
    ('review: reject approver not checked', [(RV, '        _name("approver", approver)\n\n        def work', '\n        def work')]),
    ('review: entry goes to the reviewer scope', [(RV, 'Scope(row["tenant"], row["subject"], row["agent"], row["session"]), row["text"], row["kind"],', 'sc, row["text"], row["kind"],')]),
    ('review: reserved source allowed', [(RV, 'if source == CONSOLIDATION_SOURCE:', 'if False:')]),
    ('review: queue text size not limited', [(RV, 'check_size(text, self.max_text_bytes, "text")', 'pass')]),
    ('review: store text size not limited', [(RV, 'check_size(text, store.max_text_bytes, "text")', 'pass')]),
    ('review: hidden characters allowed', [(RV, 'if any(_hidden(c) for c in text):', 'if False:')]),
    ('review: supplementary selectors allowed', [(RV, ' or 0xE0100 <= ord(ch) <= 0xE01EF', '')]),
    ('review: format characters allowed', [(RV, '("Cc", "Cf", "Cs", "Co")', '("Cc", "Cs", "Co")')]),
    ('review: duplicates allowed', [(RV, 'raise DuplicateProposalError("this text is already pending or was rejected recently")', 'pass')]),
    ('review: rejected may be re-proposed at once', [(RV, '" (\'pending\',\'rejected\')"', '" (\'pending\')"')]),
    ('review: duplicate check ignores the scope', [(RV, 'f"SELECT 1 FROM proposals WHERE {_EXACT} AND text_hash = ? AND state IN"', 'f"SELECT 1 FROM proposals WHERE (1 OR {_EXACT}) AND text_hash = ? AND state IN"')]),
    ('review: queue cap ignored', [(RV, 'if n >= self.max_pending:', 'if False:')]),
    ('review: queue cap ignores the scope', [(RV, 'f"SELECT COUNT(*) FROM proposals WHERE {_EXACT} AND state = \'pending\'", exact', '"SELECT COUNT(*) FROM proposals WHERE state = \'pending\'"')]),
    ('review: stale not expired on propose', [(RV, '            self._expire(store, db, f"{_EXACT} AND created_at <= ?", [*exact, stale], sc)\n', '')]),
    ('review: decided rows never pruned', [(RV, 'f"DELETE FROM proposals WHERE {_EXACT} AND state != \'pending\' AND decided_at <= ?"', 'f"DELETE FROM proposals WHERE {_EXACT} AND 0 AND decided_at <= ?"')]),
    ('review: expire ignores the scope', [(RV, 'return self._expire(store, db, f"{clause} AND created_at <= ?", [*params, limit], sc)', 'return self._expire(store, db, "created_at <= ?", [limit], sc)')]),
    ('review: erase keeps proposals', [(S, 'db.execute(f"DELETE FROM proposals WHERE {clause}", params)', 'pass')]),
    ('review: erase drops every proposal', [(S, 'db.execute(f"DELETE FROM proposals WHERE {clause}", params)', 'db.execute("DELETE FROM proposals")')]),
    ('review: proposed not audited', [(RV, 'store._log("memory.proposed",', '(lambda *a: None)("memory.proposed",')]),
    ('review: approved not audited', [(RV, 'store._log("memory.approved",', '(lambda *a: None)("memory.approved",')]),
    ('review: rejected not audited', [(RV, 'store._log("memory.rejected",', '(lambda *a: None)("memory.rejected",')]),
    ('review: tools: owner not required to be unfenced', [(TO, 'if h.entry.trust != "owner":', 'if h.entry.trust == "untrusted":')]),
    ('review: tools: fence mark is fixed', [(TO, 'mark = secrets.token_hex(8)', 'mark = "0"')]),
    ('review: tools: token budget dropped', [(TO, 'k=k, max_tokens=max_tokens, min_trust', 'k=k, min_trust')]),
    ('review: tools: min_trust dropped', [(TO, 'max_tokens=max_tokens, min_trust=min_trust)', 'max_tokens=max_tokens)')]),
    ('review: tools: queue of another store', [(TO, ' or queue.store is not store', '')]),
    ('review: tools: store errors leak as crashes', [(TO, '            queue.propose(scope, text, kind=kind, source=source, proposed_by=proposed_by)\n        except (MemoryStoreError, LimitError) as e:', '            queue.propose(scope, text, kind=kind, source=source, proposed_by=proposed_by)\n        except KeyError as e:')]),
]


TEST_TIMEOUT_SECONDS = 180
WORKERS = 4
PREFIX = sys.argv[1] if len(sys.argv) > 1 else ""
CONSOLIDATE_TESTS = ("tests/test_consolidate.py",)
REVIEW_TESTS = ("tests/test_review.py", "tests/test_tools.py")


def run_tests(root: Path) -> bool:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(p for p in (str(root / "src"), os.environ.get("PYTHONPATH", "")) if p))
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                            *([str(root / f) for f in CONSOLIDATE_TESTS] if PREFIX.startswith("consolidate:") else
                              [str(root / f) for f in REVIEW_TESTS] if PREFIX.startswith("review:") else [str(root / "tests")])],
                           cwd=root, env=env, capture_output=True, text=True, timeout=TEST_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return False  # a mutation that hangs the suite is detected, so it counts as killed
    return r.returncode == 0


def main() -> int:
    global MUTATIONS
    if PREFIX.startswith("!"):
        MUTATIONS = [m for m in MUTATIONS if not m[0].startswith(PREFIX[1:])]
    else:
        MUTATIONS = [m for m in MUTATIONS if m[0].startswith(PREFIX)]
    if not MUTATIONS:
        print("no mutation name starts with", repr(PREFIX))
        return 2
    survivors = []
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        shutil.copytree(PKG, base, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "scripts"))
        if not run_tests(base):
            print("The unmodified test suite fails; fix that first.")
            return 2
        print("baseline: tests pass", flush=True)

        def one(item):
            i, (name, edits) = item
            work = Path(tmp) / f"m{i}"
            shutil.copytree(base, work)
            try:
                for rel, old, new in edits:
                    p = work / rel
                    text = p.read_text()
                    if text.count(old) != 1:
                        return name, None
                    p.write_text(text.replace(old, new))
                return name, not run_tests(work)
            finally:
                shutil.rmtree(work, ignore_errors=True)

        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for name, killed in pool.map(one, enumerate(MUTATIONS)):
                if killed is None:
                    print(f"ERROR    {name}: anchor not found exactly once", flush=True)
                    survivors.append(name + " (anchor error)")
                    continue
                print(("KILLED   " if killed else "SURVIVED ") + name, flush=True)
                if not killed:
                    survivors.append(name)
    print(f"\n{len(MUTATIONS) - len(survivors)} of {len(MUTATIONS)} mutations killed")
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())
