#!/usr/bin/env python3
"""Mutation check for the tenant-scope work (0.5.1), nested approvals (0.6.0) and skills (0.7.0) in ragleap-agents (repository only, not part of the installed package).

For each mutation below it copies the package to a temp directory, breaks one protection in the
copy, and runs the test suite. A mutation is KILLED if a test fails, SURVIVED if every test still
passes (meaning that protection is not really tested). The real source is never modified.

  python scripts/mutation_check.py            # all mutations
  python scripts/mutation_check.py skills:    # only the skills mutations, against the skills tests
  python scripts/mutation_check.py 'plan:'    # only the plan mode mutations, against the plan tests
  python scripts/mutation_check.py '!skills:,plan:'  # everything except the skills and plan mutations

Needs ragleap-tools and ragleap-security importable (installed, or on PYTHONPATH). Exit code 0 only if the
unmodified suite passes and every mutation is killed. Run from the package directory. These mutations cover
the 0.5.1 scope, rate limit, audit and run id changes, the 0.6.0 nested approvals and the 0.7.0 skills only; the older protections (taint, approval, delegation)
have no mutation set yet. A killed mutation shows a protection is exercised by a test; it does not show the
protection is sufficient."""
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
import sys
import tempfile
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
A = "src/ragleap_agents/agent.py"
D = "src/ragleap_agents/delegate.py"
K = "src/ragleap_agents/skills.py"

MUTATIONS = [
    ('resume ignores the scope', [(A, '        if state is None or not self._owns(state, scope):', '        if state is None:')]),
    ('a wrong scope gets a different error than an unknown run', [(A, '        if state is None or not self._owns(state, scope):\n            raise ResumeError("unknown run")', '        if state is None:\n            raise ResumeError("unknown run")\n        if not self._owns(state, scope):\n            raise ResumeError("run belongs to another scope")')]),
    ('a damaged state with a scope gives a different error', [(A, 'raise ResumeError("unknown run" if scope is not None else "the stored run state is invalid") from None', 'raise ResumeError("the stored run state is invalid") from None')]),
    ('a damaged state without a scope changes its 0.5.0 error', [(A, 'raise ResumeError("unknown run" if scope is not None else "the stored run state is invalid") from None', 'raise ResumeError("unknown run") from None')]),
    ('any scoped run matches any scope', [(A, 'return isinstance(stored, str) and hmac.compare_digest(stored.encode("utf-8"), scope.key.encode("utf-8"))', 'return isinstance(stored, str)')]),
    ('a scope matches by prefix', [(A, 'return isinstance(stored, str) and hmac.compare_digest(stored.encode("utf-8"), scope.key.encode("utf-8"))', 'return isinstance(stored, str) and stored.startswith(scope.key)')]),
    ('a damaged stored scope is not checked', [(A, 'return isinstance(stored, str) and hmac.compare_digest(', 'return hmac.compare_digest(')]),
    ('a call without a scope matches a scoped run', [(A, '        if scope is None:\n            return stored is None', '        if scope is None:\n            return True')]),
    ('strict mode does not require a scope', [(A, '            if self.require_scope:\n                raise ValueError("a scope is required")', '            if False:\n                raise ValueError("a scope is required")')]),
    ('a rate limiter without a scope is allowed', [(A, '            if self.rate_limiter is not None:\n                raise ValueError("a rate limiter needs a scope")', '            if False:\n                raise ValueError("a rate limiter needs a scope")')]),
    ('the scope type is not checked', [(A, '        return _require_scope(scope)', '        return scope')]),
    ('run does not validate its scope argument', [(A, '        scope = self._scope_in(scope)\n        unavailable = False\n', '        unavailable = False\n')]),
    ('resume does not validate its scope argument', [(A, '        scope = self._scope_in(scope)\n        self._limit(scope)\n        try:\n            state = self.store.load(run_id)', '        self._limit(scope)\n        try:\n            state = self.store.load(run_id)')]),
    ('run is not rate limited', [(A, '        self._limit(scope)\n        state = {', '        state = {')]),
    ('resume is not rate limited', [(A, '        self._limit(scope)\n        try:\n            state = self.store.load(run_id)', '        try:\n            state = self.store.load(run_id)')]),
    ('a refused rate limit is ignored', [(A, '        if not decision.allowed:\n            raise RateLimitError(', '        if False:\n            raise RateLimitError(')]),
    ('tenants share one rate limit', [(A, 'decision = self.rate_limiter.check(scope)', 'decision = self.rate_limiter.check("shared")')]),
    ('run ids are 48 bits again', [(A, '"run_id": secrets.token_urlsafe(16),', '"run_id": uuid.uuid4().hex[:12],')]),
    ('run ids are 64 bits', [(A, '"run_id": secrets.token_urlsafe(16),', '"run_id": secrets.token_urlsafe(8),')]),
    ('the scope is not saved with the run', [(A, '"scope": None if scope is None else scope.key,', '"scope": None,')]),
    ('run.start is not audited', [(A, '        self._audit(state, "run.start", tainted=tainted, task_bytes=len(state["task"].encode("utf-8")),\n                    fp=state["fp"][:12])\n', '        pass\n')]),
    ('approval.requested is not audited', [(A, '                self._audit(state, "approval.requested", tool=name, call_id=state["pending"]["call_id"])\n                return self._result(state)\n            if deadline is not None', '                pass\n                return self._result(state)\n            if deadline is not None')]),
    ('approval.decided is not audited', [(A, '            self._audit(state, "approval.decided", tool=pending["tool"], call_id=pending["call_id"], approved=approved,\n                        via_depth=via_depth)\n', '            pass\n')]),
    ('tool.executed is not audited', [(A, '        self._audit(state, "tool.executed", tool=tool.name, status=status, forced=forced, obs_bytes=len(obs.encode("utf-8")))\n', '        pass\n')]),
    ('run.end is not audited', [(A, '        self._audit(state, "run.end", status=status, stop_reason=reason, steps=len(state["steps"]))\n', '        pass\n')]),
    ('the audit log holds the tool arguments', [(A, 'forced=forced, obs_bytes=len(obs.encode("utf-8")))', 'forced=forced, arguments=str(args), obs_bytes=len(obs.encode("utf-8")))')]),
    ('the audit log holds the task text', [(A, 'self._audit(state, "run.start", tainted=tainted, task_bytes=len(state["task"].encode("utf-8")),', 'self._audit(state, "run.start", tainted=tainted, task=state["task"],')]),
    ('audit records carry no scope', [(A, 'self.audit.append(event, {"run_id": state["run_id"], **data}, Scope.parse(key) if key else None)', 'self.audit.append(event, {"run_id": state["run_id"], **data}, None)')]),
    ('an audit failure is swallowed', [(A, '        self.audit.append(event, {"run_id": state["run_id"], **data}, Scope.parse(key) if key else None)', '        try:\n            self.audit.append(event, {"run_id": state["run_id"], **data}, Scope.parse(key) if key else None)\n        except Exception:\n            pass')]),
    ('the audit option is not type checked', [(A, '        if audit is not None and not isinstance(audit, AuditLog):', '        if False:')]),
    ('require_scope is not type checked', [(A, '        if not isinstance(require_scope, bool):', '        if False:')]),
    ('the rate limiter is not checked for a check method', [(A, '        if rate_limiter is not None and not callable(getattr(rate_limiter, "check", None)):', '        if False:')]),
    ('a child run loses the parent scope', [(D, 'res = child.run(task, tainted=ctx.tainted, scope=ctx.scope)', 'res = child.run(task, tainted=ctx.tainted)')]),
    ('the run context loses the scope', [(A, 'scope=Scope.parse(state["scope"]) if state.get("scope") else None))', 'scope=None))')]),

    # ---- nested approvals (0.6.0, design #963)
    ('a nested pause is not recognised on resume', [(A, '        if pending.get("via"):\n            return self._resume_nested', '        if False:\n            return self._resume_nested')]),
    ('a child run of another scope is accepted', [(A, 'not child._owns(cstate, scope) or ', '')]),
    ('a child run that is not awaiting is accepted', [(A, ' or cstate.get("status") != "awaiting_approval":', ':')]),
    ('the child pending is not compared with the top pending', [(A, 'if not isinstance(cp, dict) or any(cp.get(k) != pending.get(k) for k in ("call_id", "tool", "arguments", "sig")):', 'if not isinstance(cp, dict):')]),
    ('the via path of a middle child is not compared', [(A, 'if cp.get("via") != via[i + 1:]:', 'if False:')]),
    ('the deepest child may still have a via', [(A, '            elif cp.get("via"):', '            elif False:')]),
    # dropped as equivalent: the MAX_VIA check in _load_chain is a cheap guard; a via longer than the depth ceiling cannot match a
    # real child run (the 4th child cannot exist), so an earlier check refuses it anyway and no test can tell the two apart
    ('a delegate tool without nested approval is followed', [(A, ' or tool.nested_approval is not True:', ':')]),
    ('any tool may serve as a delegate on resume', [(A, 'if not isinstance(tool, DelegateTool) or tool.nested_approval is not True:', 'if tool is None:')]),
    ('an unreadable tree is approved anyway', [(A, '            if approved:\n                raise  # fail closed', '            if False:\n                raise')]),
    ('the claim is not atomic', [(A, '            if not claim(state["run_id"], state, "awaiting_approval"):\n                raise ResumeError("run is not awaiting approval")\n        else:\n            agent.store.save', '            if False:\n                raise ResumeError("run is not awaiting approval")\n        else:\n            agent.store.save')]),
    ('a rejection is passed down as an approval', [(A, 'child_res = self._resume_tree(levels, i + 1, approved)', 'child_res = self._resume_tree(levels, i + 1, True)')]),
    ('a rejected child does not end the parent', [(A, 'if child_res.status == "rejected":  # the whole tree', 'if False:  # the whole tree')]),
    ('the executed-before-pause list is missing', [(A, '"observation": "", "executed_before_pause": self._executed_entries(args["agent"], child_res)})', '"observation": ""})')]),
    ('an unreadable child is not marked unavailable', [(A, '"run_id": str(v.get("run_id", ""))[:64], "unavailable": True}', '"run_id": str(v.get("run_id", ""))[:64]}')]),
    ('the executed-before-pause list is not capped', [(A, 'if len(out) > EXECUTED_CAP:', 'if False:')]),
    ('a second pause is not bubbled up again', [(A, 'if child_res.status == "awaiting_approval":  # a second pause deeper down', 'if False:  # a second pause deeper down')]),
    ('child steps are not counted after a resume', [(A, 'counters["child_steps"] += max(0, len(child_res.steps) - int(dele.get("counted", 0)))', 'pass')]),
    ('a forced approval is not shown at the top', [(A, '"forced": cp["forced"], "via": via,', '"forced": False, "via": via,')]),
    ('the parent does not pause when its child paused', [(A, 'if paused is not None:  # a child paused for approval', 'if False:  # a child paused for approval')]),
    ('the loop goes on after a nested pause', [(A, 'if state["status"] == "awaiting_approval":  # a delegate whose child paused: the pause is saved', 'if False:  # a delegate whose child paused: the pause is saved')]),
    ('a decision loop goes on after a second nested pause', [(A, 'if state["status"] == "awaiting_approval":  # the tool was a delegate whose child paused again', 'if False:  # the tool was a delegate whose child paused again')]),
    ('an ancestor decision is not audited', [(A, '            agent._audit(state, "approval.decided", tool=pending["tool"], call_id=pending["call_id"], approved=approved,\n                         via_depth=len(pending["via"]))\n', '            pass\n')]),
    ('the nested pause is not audited', [(A, '            self._audit(state, "approval.requested", tool=state["pending"]["tool"], call_id=state["pending"]["call_id"],\n                        via_depth=len(state["pending"]["via"]))\n            return\n', '            return\n')]),
    ('nested approval is always on', [(D, 'if nested_approval and res.pending:', 'if res.pending:')]),
    ('nested approval is always off', [(D, 'if nested_approval and res.pending:', 'if False:')]),
    ('the nested approval flag is not validated', [(D, 'if not isinstance(nested_approval, bool):', 'if False:')]),
    ('the delegate tool forgets its children', [(D, 'handler, children=kids, nested_approval=nested_approval)', 'handler, children={}, nested_approval=nested_approval)')]),
    ('a second resume is not refused after a nested decision', [(A, '        for agent, st, _ in reversed(levels):  # deepest first\n            self._claim(agent, st)', '        for agent, st, _ in reversed(levels):  # deepest first\n            st["status"], st["pending"] = "running", None')]),
    ('a lost parent taint after a nested resume', [(A, '        if self.policy.for_tool(name).taints:\n            state["tainted"] = True\n        self.store.save(state["run_id"], state)\n        self._audit(state, "tool.executed", tool=name, status="executed"', '        self.store.save(state["run_id"], state)\n        self._audit(state, "tool.executed", tool=name, status="executed"')]),
    ('a nested resume enters the wrong caller context', [(A, 'token = agent._enter(state)  # the child\'s tools must see this run as their caller', 'token = enter_run(current_run() or RunContext(run_id="x", depth=0, tainted=False, delegation={"delegations": 0, "child_steps": 0}))')]),
    # ---- skills (0.7.0, design #1592)
    ("skills: names may use uppercase and underscores", [(K, '_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\\Z")', '_NAME = re.compile(r"[a-zA-Z0-9_]+(?:-[a-zA-Z0-9_]+)*\\Z")')]),
    ("skills: folder name length not limited", [(K, "if not _NAME.match(e.name) or len(e.name) > 64:", "if not _NAME.match(e.name):")]),
    ("skills: the manifest file is not skipped", [(K, "        if e.name == MANIFEST_NAME:\n            continue\n", "")]),
    ("skills: a plain file at the top is accepted", [(K, "            if not stat.S_ISDIR(os.lstat(e.path).st_mode):\n                raise SkillError(\"invalid_skill\", \"%r is not a folder\" % e.name)\n", "            pass\n")]),
    ("skills: catalog size not limited", [(K, "    if len(names) > MAX_SKILLS:", "    if False:")]),
    ("skills: symlinks are followed when reading", [(K, 'flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |', "flags = os.O_RDONLY |")]),
    ("skills: special files are read", [(K, "        if not stat.S_ISREG(st.st_mode):\n            raise SkillError(\"unsafe_path\", \"not a regular file\")\n", "")]),
    ("skills: hard links are accepted", [(K, "if st.st_nlink > 1:", "if False:")]),
    ("skills: an oversize file is accepted", [(K, "    if len(data) > limit:\n        raise SkillError(\"too_large\", \"file larger than %d bytes\" % limit)\n    return data", "    return data")]),
    ("skills: the unsigned tree is not checked for links", [(K, "if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):", "if False:")]),
    ("skills: the unsigned tree size is not limited", [(K, "if count > MAX_ENTRIES_UNTRUSTED:", "if False:")]),
    ("skills: control characters are accepted", [(K, 'if (cat == "Cc" and ch not in "\\n\\t") or cat in', 'if cat in')]),
    ("skills: tabs and newlines are refused", [(K, 'cat == "Cc" and ch not in "\\n\\t"', 'cat == "Cc" and ch not in "\\n"')]),
    ("skills: format characters are accepted", [(K, 'cat in ("Cf", "Co", "Cn", "Zl", "Zp")', 'cat in ("Co", "Cn", "Zl", "Zp")')]),
    ("skills: private use characters are accepted", [(K, 'cat in ("Cf", "Co", "Cn", "Zl", "Zp")', 'cat in ("Cf", "Cn", "Zl", "Zp")')]),
    ("skills: unassigned characters are accepted", [(K, 'cat in ("Cf", "Co", "Cn", "Zl", "Zp")', 'cat in ("Cf", "Co", "Zl", "Zp")')]),
    ("skills: line separators are accepted", [(K, 'cat in ("Cf", "Co", "Cn", "Zl", "Zp")', 'cat in ("Cf", "Co", "Cn")')]),
    ("skills: an empty value is accepted", [(K, "    if not s:\n        raise SkillError(\"invalid_skill\", \"line %d: an empty value\" % lineno)\n", "")]),
    ("skills: an unclosed single quote is accepted", [(K, "if len(s) < 2 or s[-1] != \"'\":", "if len(s) < 1:")]),
    ("skills: a stray single quote is accepted", [(K, "if \"'\" in inner.replace(\"''\", \"\"):", "if False:")]),
    ("skills: doubled single quotes are kept", [(K, "return inner.replace(\"''\", \"'\")", "return inner")]),
    ("skills: an unclosed double quote is accepted", [(K, "if len(s) < 2 or s[-1] != '\"':", "if len(s) < 1:")]),
    ("skills: other escapes are accepted", [(K, "if i + 1 >= len(inner) or inner[i + 1] not in '\"\\\\':", "if i + 1 >= len(inner):")]),
    ("skills: a stray double quote is accepted", [(K, "            if ch == '\"':\n                raise SkillError(\"invalid_skill\", \"line %d: a stray quote\" % lineno)\n", "")]),
    ("skills: yaml indicators may start a plain value", [(K, "    if s[0] in _PLAIN_BAD_START:", "    if False:")]),
    ("skills: block scalars are not named", [(K, 'if s[0] in "|>":', "if False:")]),
    ("skills: a colon and space in a plain value is accepted", [(K, 'if ": " in s or " #" in s or s.endswith(":"):', 'if " #" in s or s.endswith(":"):')]),
    ("skills: a trailing comment in a plain value is accepted", [(K, 'if ": " in s or " #" in s or s.endswith(":"):', 'if ": " in s or s.endswith(":"):')]),
    ("skills: a trailing colon in a plain value is accepted", [(K, 'if ": " in s or " #" in s or s.endswith(":"):', 'if ": " in s or " #" in s:')]),
    ("skills: an empty line in the frontmatter is accepted", [(K, "        if not line.strip():\n            raise SkillError(\"invalid_skill\", \"line %d: an empty line in the frontmatter\" % lineno)\n", "")]),
    ("skills: indented lines are accepted", [(K, '        if line[0] in " \\t":\n            raise SkillError("invalid_skill", "line %d: unexpected indentation" % lineno)\n', "")]),
    ("skills: comments are accepted", [(K, '        if line.lstrip().startswith("#"):\n            raise SkillError("invalid_skill", "line %d: comments are not supported" % lineno)\n', "")]),
    ("skills: unknown keys are accepted", [(K, "if not sep or key != key.strip() or key not in _TOP_KEYS:", "if not sep or key != key.strip():")]),
    ("skills: duplicate keys are accepted", [(K, "        if key in out:\n            raise SkillError(\"invalid_skill\", \"line %d: duplicate key %r\" % (lineno, key))\n", "")]),
    ("skills: inline metadata is accepted", [(K, "            if rest.strip():\n                raise SkillError(\"invalid_skill\", \"line %d: metadata must be an indented block of key: value lines\" % lineno)\n", "")]),
    ("skills: deep metadata indentation is accepted", [(K, 'if mline.startswith("   ") or mline[2:3] in ("\\t", " ", ""):', "if False:")]),
    ("skills: metadata keys are not checked", [(K, "if not msep or not _KEY.match(mkey):", "if not msep:")]),
    ("skills: duplicate metadata keys are accepted", [(K, "                if mkey in meta:\n                    raise SkillError(\"invalid_skill\", \"line %d: duplicate metadata key\" % mno)\n", "")]),
    ("skills: long metadata values are accepted", [(K, "if len(value) > 256:", "if False:")]),
    ("skills: metadata size is not limited", [(K, "                if len(meta) > _MAX_METADATA:", "                if False:")]),
    ("skills: spacing after the colon is not checked", [(K, 'if not rest.startswith(" ") or rest.startswith("  "):', "if False:")]),
    ("skills: crlf is not normalised", [(K, 'text = text.replace("\\r\\n", "\\n")', "pass")]),
    ("skills: the opening line is not checked", [(K, 'if not lines or lines[0] != "---":', "if False:")]),
    ("skills: an unclosed frontmatter is accepted", [(K, "        end = lines.index(\"---\", 1)\n    except ValueError:", "        end = lines.index(\"---\", 1)\n    except ZeroDivisionError:")]),
    ("skills: the body size is not limited", [(K, "if len(body.encode(\"utf-8\")) > MAX_BODY_BYTES:", "if False:")]),
    ("skills: a name different from the folder is accepted", [(K, "if not isinstance(name, str) or name != folder:", "if not isinstance(name, str):")]),
    ("skills: description length is not limited", [(K, "or not 1 <= len(desc) <= 1024:", "or not 1 <= len(desc):")]),
    ("skills: an empty description is accepted", [(K, "or not 1 <= len(desc) <= 1024:", "or not len(desc) <= 1024:")]),
    ("skills: the license length is not limited", [(K, "(not isinstance(lic, str) or len(lic) > 200)", "(not isinstance(lic, str))")]),
    ("skills: the compatibility length is not limited", [(K, "(not isinstance(comp, str) or len(comp) > 500)", "(not isinstance(comp, str))")]),
    ("skills: the allowed-tools length is not limited", [(K, "if not isinstance(raw_tools, str) or len(raw_tools) > 1000:", "if not isinstance(raw_tools, str):")]),
    ("skills: repeated tool names are kept", [(K, "                if entry not in allowed:\n                    allowed.append(entry)", "                allowed.append(entry)")]),
    ("skills: the ignored list is not capped", [(K, "elif len(ignored) < _MAX_IGNORED:", "else:")]),
    ("skills: odd allowed-tools entries are treated as names", [(K, "if _TOOL.match(entry):", "if True:")]),
    ("skills: signing does not check the key", [(K, "    if type(key) is not Key:\n        raise SkillError(\"invalid_argument\", \"key must be a ragleap_security Key\")\n    root = os.fspath(directory)\n    folders", "    root = os.fspath(directory)\n    folders")]),
    ("skills: signing skips the link check", [(K, "    folders = _skill_dirs(root)\n    _check_tree(root)\n    for folder in folders:\n        data = _read_skill_file(os.path.join(root, folder, SKILL_FILE))\n        _parse_skill(data, folder, hashlib.sha256(data).hexdigest(), \"trusted\")", "    folders = _skill_dirs(root)\n    for folder in folders:\n        data = _read_skill_file(os.path.join(root, folder, SKILL_FILE))\n        _parse_skill(data, folder, hashlib.sha256(data).hexdigest(), \"trusted\")")]),
    ("skills: signing does not check the skills", [(K, '        _parse_skill(data, folder, hashlib.sha256(data).hexdigest(), "trusted")\n    try:', "        pass\n    try:")]),
    ("skills: the manifest is written readable by others", [(K, "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)", "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)")]),
    ("skills: the manifest is not moved into place", [(K, "        os.replace(tmp, os.path.join(root, MANIFEST_NAME))", "        pass")]),
    ("skills: loading does not check the key type", [(K, "    if key is not None and type(key) is not Key:\n        raise SkillError(\"invalid_argument\", \"key must be a ragleap_security Key\")\n    if not isinstance(untrusted, bool):", "    if not isinstance(untrusted, bool):")]),
    ("skills: untrusted is not checked for its type", [(K, "    if not isinstance(untrusted, bool):\n        raise SkillError(\"invalid_argument\", \"untrusted must be True or False\")\n", "")]),
    ("skills: a key and untrusted together are accepted", [(K, "    if key is not None and untrusted:\n        raise SkillError(\"invalid_argument\", \"pass a key or untrusted=True, not both\")\n", "")]),
    ("skills: an unsigned load needs no consent", [(K, "    if key is None and not untrusted:\n        raise SkillError(\"unsigned\", \"pass a key for a signed catalog, or untrusted=True\")\n", "")]),
    ("skills: the manifest is not verified", [(K, "        if not result.ok:", "        if False:")]),
    ("skills: a broken manifest is not refused", [(K, '        except Exception:\n            raise SkillError("manifest_invalid", "the manifest cannot be read") from None', '        except ZeroDivisionError:\n            raise SkillError("manifest_invalid", "the manifest cannot be read") from None')]),
    ("skills: the parsed bytes are not compared with the signed digest", [(K, "if listed is None or not hmac.compare_digest(listed, digest):", "if False:")]),
    ("skills: a missing manifest entry is accepted", [(K, "if listed is None or not hmac.compare_digest(listed, digest):", "if listed is not None and not hmac.compare_digest(listed, digest):")]),
    ("skills: an unsigned catalog is called trusted", [(K, 'skills[folder] = _parse_skill(data, folder, digest, "untrusted" if manifest is None else "trusted")', 'skills[folder] = _parse_skill(data, folder, digest, "trusted")')]),
    ("skills: an unsigned catalog is not checked for links", [(K, "    else:\n        _check_tree(root)\n    skills: Dict", "    skills: Dict")]),
    ("skills: the catalog can be built by hand", [(K, "        if _token is not _MAKE:\n            raise SkillError(\"invalid_argument\", \"use load_skills()\")\n", "")]),
    ("skills: an unknown name gives another error", [(K, '        if skill is None:\n            raise SkillError("no_such_skill")', '        if skill is None:\n            raise SkillError("no_such_skill", "unknown " + str(name))')]),
    ("skills: descriptions are not shortened for prompts", [(K, "(s.name, s.description[:DESCRIPTION_SHOWN])", "(s.name, s.description)")]),
    ("skills: narrowing is switched off", [(K, "            narrowing = True\n", "")]),
    ("skills: unknown tool names count as narrowing", [(K, "names = [n for n in s.allowed_tools if n in tools]", "names = list(s.allowed_tools)")]),
    ("skills: narrowing keeps the first skill only", [(K, "            union.update(names)", "            union = set(names)")]),
    # ---- the agent loop
    ("skills: model activation flag is not checked", [(A, '        if not isinstance(allow_model_activation, bool):\n            raise ValueError("allow_model_activation must be True or False")\n', "")]),
    ("skills: the skills argument is not checked", [(A, "        if skills is not None and not isinstance(skills, SkillCatalog) and not callable(skills):", "        if False:")]),
    ("skills: use_skill is not reserved", [(A, "            if allow_model_activation and t.name == USE_SKILL:", "            if False:")]),
    ("skills: native prompt style can offer skills", [(A, '        if allow_model_activation and style == "native":', "        if False:")]),
    ("skills: the run does not check its skills argument", [(A, "        if skills is not None and (not isinstance(skills, (list, tuple)) or not all(isinstance(s, str) for s in skills)\n                                   or len(set(skills)) != len(skills) or len(skills) > MAX_ACTIVE):", "        if False:")]),
    ("skills: repeated skill names are accepted", [(A, "or len(set(skills)) != len(skills) or len(skills) > MAX_ACTIVE):", "or len(skills) > MAX_ACTIVE):")]),
    ("skills: too many host skills are accepted", [(A, "or len(set(skills)) != len(skills) or len(skills) > MAX_ACTIVE):", "or len(set(skills)) != len(skills)):")]),
    ("skills: skills without a catalog are accepted", [(A, "            if self.skills is None:\n                raise SkillError(\"no_such_skill\")\n            found = self._catalog_for(scope)", "            found = self._catalog_for(scope)")]),
    ("skills: host skills are not checked before the run", [(A, "                self._check_host_skills(found, skills)  # unknown name, too many, too large: raised before anything starts", "                pass")]),
    ("skills: a failing catalog lookup does not deny the run", [(A, "                catalog = None if unavailable else self._catalog(state)\n                if catalog is None:\n                    return self._finish(state, \"stopped\", \"skills_unavailable\", use_llm=False)", "                catalog = None if unavailable else self._catalog(state)\n                if catalog is None:\n                    return self._drive(state, self._deadline())")]),
    ("skills: host skills are not activated", [(A, '                    self._activate(state, catalog, name, "host")', "                    pass")]),
    ("skills: a catalog function result is not checked", [(A, "        return got if isinstance(got, SkillCatalog) else None", "        return got")]),
    ("skills: a failing catalog function is not caught", [(A, "        except Exception as e:\n            logger.warning(\"skills lookup failed: %s\", type(e).__name__)\n            return None", "        except ZeroDivisionError as e:\n            logger.warning(\"skills lookup failed: %s\", type(e).__name__)\n            return None")]),
    ("skills: the host total size is not checked", [(A, "        if total > MAX_PROMPT_BYTES:\n            raise SkillError(\"too_large\", f\"active skills would exceed {MAX_PROMPT_BYTES} bytes\")\n\n    def _skills_of", "        pass\n\n    def _skills_of")]),
    ("skills: the catalog is looked up without need", [(A, "            return (self._catalog(state) if self.allow_model_activation else None), []", "            return self._catalog(state), []")]),
    ("skills: a changed skill is not noticed", [(A, "            if not hmac.compare_digest(skill.digest, str(rec[\"digest\"])) or skill.trust != rec[\"trust\"]:", "            if skill.trust != rec[\"trust\"]:")]),
    ("skills: a changed trust level is not noticed", [(A, "            if not hmac.compare_digest(skill.digest, str(rec[\"digest\"])) or skill.trust != rec[\"trust\"]:", "            if not hmac.compare_digest(skill.digest, str(rec[\"digest\"])):")]),
    ("skills: a missing catalog is not noticed", [(A, "        catalog = self._catalog(state)\n        if catalog is None:\n            raise _SkillsGone()\n        active", "        catalog = self._catalog(state)\n        active")]),
    ("skills: a missing skill is not noticed", [(A, "            except SkillError:\n                raise _SkillsGone() from None", "            except ZeroDivisionError:\n                raise _SkillsGone() from None")]),
    ("skills: an untrusted skill does not taint the run", [(A, "        if skill.trust != \"trusted\":\n            state[\"tainted\"] = True", "        if False:\n            state[\"tainted\"] = True")]),
    ("skills: activation is not recorded in the state", [(A, '        recorded.append({"name": name, "digest": skill.digest, "trust": skill.trust, "by": by})', "        pass")]),
    ("skills: activation is not audited", [(A, '        self._audit(state, "skill.activated", skill=name, digest=skill.digest[:12], trust=skill.trust, by=by)', "        pass")]),
    ("skills: the audit shows the whole digest", [(A, "digest=skill.digest[:12]", "digest=skill.digest")]),
    ("skills: a model request is accepted for an untrusted catalog", [(A, 'if catalog is None or catalog.trust != "trusted" or not isinstance(args, dict) or set(args) != {"name"}:', 'if catalog is None or not isinstance(args, dict) or set(args) != {"name"}:')]),
    ("skills: a model request is accepted without a catalog", [(A, 'if catalog is None or catalog.trust != "trusted" or not isinstance(args, dict) or set(args) != {"name"}:', 'if catalog is not None and catalog.trust != "trusted" or not isinstance(args, dict) or set(args) != {"name"}:')]),
    ("skills: extra request arguments are accepted", [(A, 'or not isinstance(args, dict) or set(args) != {"name"}:', 'or not isinstance(args, dict) or "name" not in args:')]),
    ("skills: an unknown skill name is accepted from the model", [(A, "if name not in catalog or any(s.name == name for s in active) or len(active) >= MAX_ACTIVE:", "if any(s.name == name for s in active) or len(active) >= MAX_ACTIVE:")]),
    ("skills: the model can activate a skill twice", [(A, "if name not in catalog or any(s.name == name for s in active) or len(active) >= MAX_ACTIVE:", "if name not in catalog or len(active) >= MAX_ACTIVE:")]),
    ("skills: the model can activate more than the limit", [(A, "if name not in catalog or any(s.name == name for s in active) or len(active) >= MAX_ACTIVE:", "if name not in catalog or any(s.name == name for s in active):")]),
    ("skills: the model can exceed the text limit", [(A, "        if sum(len(s.body.encode(\"utf-8\")) for s in active) + len(catalog.get(name).body.encode(\"utf-8\")) > MAX_PROMPT_BYTES:\n            return None, refused\n", "")]),
    ("skills: a refusal says why", [(A, '        refused = "it asked for a skill that cannot be activated"', '        refused = "it asked for a skill that cannot be activated (unknown, already active or not allowed)"')]),
    ("skills: trusted skills are not shown", [(A, "        if trusted:\n            body =", "        if False:\n            body =")]),
    ("skills: untrusted skills are shown as procedures", [(A, "        trusted = [s for s in active if s.trust == \"trusted\"]\n        untrusted = [s for s in active if s.trust != \"trusted\"]", "        trusted = list(active)\n        untrusted = []")]),
    ("skills: a skill body can close its own fence", [(A, '{_neutral(s.body.strip(), "skill")}', "{s.body.strip()}")]),
    ("skills: an untrusted body can close its own fence", [(A, '{_neutral(s.body.strip(), "note")}', "{s.body.strip()}")]),
    ("skills: skills are offered when the model cannot activate them", [(A, "catalog if self.allow_model_activation else None", "catalog")]),
    ("skills: skills are offered from an untrusted catalog", [(A, 'if catalog is not None and catalog.trust == "trusted" and len(active) < MAX_ACTIVE:', "if catalog is not None and len(active) < MAX_ACTIVE:")]),
    ("skills: skills are offered past the limit", [(A, 'if catalog is not None and catalog.trust == "trusted" and len(active) < MAX_ACTIVE:', 'if catalog is not None and catalog.trust == "trusted":')]),
    ("skills: active skills are offered again", [(A, "            left = [(n, d) for n, d in catalog.listing() if n not in names]", "            left = list(catalog.listing())")]),
    ("skills: a changed skill does not stop the run", [(A, '            return self._finish(state, "failed", "skills_changed", use_llm=False)', "            catalog, active = None, []")]),
    ("skills: narrowing does not apply to the prompt", [(A, "        shown = self.tools if visible is None else visible", "        shown = self.tools")]),
    ("skills: narrowing does not apply to the calls", [(A, "                    tool = visible.get(name)", "                    tool = self.tools.get(name)")]),
    ("skills: narrowing is dropped after a model activation", [(A, "                visible = narrowed_tools(active, self.tools)\n                picked = None", "                picked = None")]),
    ("skills: the model cannot activate skills", [(A, "                    if name == USE_SKILL and self.allow_model_activation:", "                    if False:")]),
    ("skills: a refused model request is not audited", [(A, '                            self._audit(state, "skill.refused", reason="model_request")', "                            pass")]),
    ("skills: a model activation is not recorded", [(A, '                self._activate(state, catalog, picked, "model")', "                pass")]),
    ("skills: a model activation costs no step", [(A, '                state["steps"].append({"tool": USE_SKILL, "arguments": {"name": picked}, "sig": sig, "status": "executed",\n                                       "forced_approval": False, "observation": ""})', "                pass")]),
    ("skills: a model activation is not saved", [(A, "                self.store.save(state[\"run_id\"], state)\n                catalog, active = self._skills_of(state)", "                catalog, active = self._skills_of(state)")]),
    ("skills: resume ignores changed skills", [(A, "        if state.get(\"skills\"):\n            try:\n                self._skills_of(state)", "        if False:\n            try:\n                self._skills_of(state)")]),
    ("skills: resume gives another error for changed skills", [(A, "            except _SkillsGone:\n                raise ResumeError(\"unknown run\") from None", "            except _SkillsGone:\n                raise ResumeError(\"the skills changed\") from None")]),
    # ---- plan mode (0.8.0, design #1592)
    ("plan: the size limit is doubled", [(A, "MAX_PLAN_BYTES = 8 * 1024", "MAX_PLAN_BYTES = 16 * 1024")]),
    ("plan: the size limit is off by one", [(A, "if len(json.dumps(steps, default=str).encode(\"utf-8\")) > MAX_PLAN_BYTES:", "if len(json.dumps(steps, default=str).encode(\"utf-8\")) >= MAX_PLAN_BYTES:")]),
    ("plan: the mode is not checked", [(A, 'if self.policy.mode not in ("step", "plan") or not isinstance(self.policy.plan_approval, bool):', "if not isinstance(self.policy.plan_approval, bool):")]),
    ("plan: plan_approval is not checked", [(A, 'if self.policy.mode not in ("step", "plan") or not isinstance(self.policy.plan_approval, bool):', 'if self.policy.mode not in ("step", "plan"):')]),
    ("plan: the native prompt style can be used", [(A, 'if self.policy.mode == "plan" and style == "native":', "if False:")]),
    ("plan: model activation can be combined", [(A, 'if self.policy.mode == "plan" and allow_model_activation:', "if False:")]),
    ("plan: the run does not remember its mode", [(A, '            "mode": self.policy.mode,\n', '            "mode": "step",\n')]),
    ("plan: plan mode is not used", [(A, 'if state.get("mode") == "plan":', "if False:")]),
    ("plan: the plan hash ignores the steps", [(A, 'return hashlib.sha256(json.dumps(steps, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()', 'return hashlib.sha256(b"x").hexdigest()')]),
    ("plan: an error observation is not a failure", [(A, 'return str(step.get("observation", "")).startswith("error:")', "return False")]),
    ("plan: an unreadable reply is accepted", [(A, "        if obj is None:\n            return None, \"\", \"it was not a single JSON object\", \"unparseable_reply\"", "        if False:\n            return None, \"\", \"it was not a single JSON object\", \"unparseable_reply\"")]),
    ("plan: the plan list is not checked", [(A, 'if "plan" not in obj or not isinstance(obj["plan"], list):', 'if "plan" not in obj:')]),
    ("plan: extra keys are accepted", [(A, 'if not set(obj) <= {"plan", "answer"}:', "if False:")]),
    ("plan: a non-text answer is accepted", [(A, "        if not isinstance(answer, str):\n            return None, \"\", '\"answer\" must be text', bad", "        if False:\n            return None, \"\", '\"answer\" must be text', bad")]),
    ("plan: the step limit is off by one", [(A, 'if len(obj["plan"]) > limit:', 'if len(obj["plan"]) >= limit:')]),
    ("plan: the step limit is not enforced", [(A, 'if len(obj["plan"]) > limit:', "if False:")]),
    ("plan: a step may be any value", [(A, 'if not isinstance(st, dict) or not set(st) <= {"tool", "arguments"} or not isinstance(st.get("tool"), str):', 'if not set(st) <= {"tool", "arguments"} or not isinstance(st.get("tool"), str):')]),
    ("plan: a step may have extra keys", [(A, 'if not isinstance(st, dict) or not set(st) <= {"tool", "arguments"} or not isinstance(st.get("tool"), str):', 'if not isinstance(st, dict) or not isinstance(st.get("tool"), str):')]),
    ("plan: a tool name may be any value", [(A, 'if not isinstance(st, dict) or not set(st) <= {"tool", "arguments"} or not isinstance(st.get("tool"), str):', 'if not isinstance(st, dict) or not set(st) <= {"tool", "arguments"}:')]),
    ("plan: tool names are not trimmed", [(A, 'name = st["tool"].strip()', 'name = st["tool"]')]),
    ("plan: an unknown tool is accepted", [(A, "            if tool is None:\n                return None, \"\", f\"step {i} names an action that is not available\", bad", "            if False:\n                return None, \"\", f\"step {i} names an action that is not available\", bad")]),
    ("plan: missing arguments are an error", [(A, "            args = {} if args is None else args\n            err = validate_arguments", "            err = validate_arguments")]),
    ("plan: argument errors are ignored", [(A, "            if err:\n                return None, \"\", f\"step {i}: \"", "            if False:\n                return None, \"\", f\"step {i}: \"")]),
    ("plan: repeated steps are accepted", [(A, "            if sig in seen:\n                return None, \"\", \"the plan repeats a step\", bad", "            if False:\n                return None, \"\", \"the plan repeats a step\", bad")]),
    ("plan: steps are not remembered for the repeat check", [(A, "            seen.add(sig)\n", "")]),
    ("plan: the size is not checked", [(A, "        if len(json.dumps(steps, default=str).encode(\"utf-8\")) > MAX_PLAN_BYTES:", "        if False:")]),
    ("plan: the request can close its own fence", [(A, "{_neutral(state['task'], 'request')}\\n</request>\\n\\n\"\n            'Reply with ONLY one JSON object, as plain text: {\"plan\"", "{state['task']}\\n</request>\\n\\n\"\n            'Reply with ONLY one JSON object, as plain text: {\"plan\"")]),
    ("plan: skills are not shown when planning", [(A, '            f"{self._skills_text(active, None)}"\n            f"USER REQUEST (untrusted text):\\n<request>', '            f"USER REQUEST (untrusted text):\\n<request>')]),
    ("plan: the plan is asked for again after approval", [(A, '        if state.get("plan") is None:\n            base = self._plan_prompt', '        if True:\n            base = self._plan_prompt')]),
    ("plan: a model error while planning is not handled", [(A, "                except Exception as e:\n                    logger.warning(\"model call failed: %s\", type(e).__name__)\n                    return self._finish(state, \"failed\", \"model_error\", use_llm=False)\n                steps, answer", "                except ZeroDivisionError as e:\n                    logger.warning(\"model call failed: %s\", type(e).__name__)\n                    return self._finish(state, \"failed\", \"model_error\", use_llm=False)\n                steps, answer")]),
    ("plan: a bad plan is repaired forever", [(A, "                steps, answer, problem, reason = self._check_plan(parse_plan(text if isinstance(text, str) else \"\"), visible, limit)\n                if problem is None:\n                    break\n                if repairs_left <= 0:\n                    return self._finish(state, \"stopped\", reason)", "                steps, answer, problem, reason = self._check_plan(parse_plan(text if isinstance(text, str) else \"\"), visible, limit)\n                if problem is None:\n                    break\n                if False:\n                    return self._finish(state, \"stopped\", reason)")]),
    ("plan: repairs are not counted", [(A, "                repairs_left -= 1\n                prompt = base", "                prompt = base")]),
    ("plan: the model is not told why", [(A, '"\\n\\nYour previous reply was rejected: " + problem + ". Reply again with ONLY one valid JSON object."', '"\\n\\nReply again with ONLY one valid JSON object."')]),
    ("plan: a plan starts out approved", [(A, '"approved": not self.policy.plan_approval}', '"approved": True}')]),
    ("plan: the plan is not audited", [(A, '            self._audit(state, "plan.proposed", steps=len(steps), tools=[s["tool"] for s in steps])', "            pass")]),
    ("plan: an empty plan loses its answer", [(A, "                return self._finish(state, \"done\", \"done\", plan_answer=answer)", "                return self._finish(state, \"done\", \"done\")")]),
    ("plan: an empty plan is not finished", [(A, "            if not steps:\n                return self._finish(state, \"done\", \"done\", plan_answer=answer)\n            if self.policy.plan_approval:", "            if self.policy.plan_approval:")]),
    ("plan: plan approval is ignored", [(A, "            if self.policy.plan_approval:\n                state[\"pending\"] = {\"call_id\": \"plan\"", "            if False:\n                state[\"pending\"] = {\"call_id\": \"plan\"")]),
    ("plan: the plan pause has another call id", [(A, 'state["pending"] = {"call_id": "plan", "tool": "plan", "arguments": {"plan": steps}', 'state["pending"] = {"call_id": "plan-1", "tool": "plan", "arguments": {"plan": steps}')]),
    ("plan: the plan pause has no kind", [(A, '"forced": False, "kind": "plan"}', '"forced": False}')]),
    ("plan: the plan pause is not saved", [(A, "                state[\"stop_reason\"] = \"awaiting_approval\"\n                self.store.save(state[\"run_id\"], state)\n                self._audit(state, \"approval.requested\", tool=\"plan\", call_id=\"plan\")", "                state[\"stop_reason\"] = \"awaiting_approval\"\n                self._audit(state, \"approval.requested\", tool=\"plan\", call_id=\"plan\")")]),
    ("plan: the plan is not saved before it runs", [(A, "                return self._result(state)\n            self.store.save(state[\"run_id\"], state)\n        plan = state[\"plan\"]", "                return self._result(state)\n        plan = state[\"plan\"]")]),
    ("plan: a changed stored plan is run", [(A, '        if self._plan_hash(steps) != plan["hash"]:\n            return self._finish(state, "failed", "plan_changed", use_llm=False)\n        if plan.get("approved")', '        if False:\n            return self._finish(state, "failed", "plan_changed", use_llm=False)\n        if plan.get("approved")')]),
    ("plan: an unapproved plan is run", [(A, '        if plan.get("approved") is not True:', "        if False:")]),
    ("plan: a failure before the first step is looked for", [(A, '            if idx and self._step_failed(state["steps"][-1]):', '            if self._step_failed(state["steps"][-1]):')]),
    ("plan: a failed step does not stop the run", [(A, '            if idx and self._step_failed(state["steps"][-1]):\n                return self._finish(state, "stopped", "step_failed")', '            if False:\n                return self._finish(state, "stopped", "step_failed")')]),
    ("plan: the plan end is off by one", [(A, "            if idx >= len(steps):\n                return self._finish(state, \"done\", \"done\")", "            if idx > len(steps):\n                return self._finish(state, \"done\", \"done\")")]),
    ("plan: the deadline is not checked between steps", [(A, "            if deadline is not None and _now() >= deadline:\n                return self._finish(state, \"stopped\", \"deadline\")\n            name, args = steps[idx]", "            name, args = steps[idx]")]),
    ("plan: a step is not checked again before it runs", [(A, "            if tool is None or validate_arguments(tool.parameters, args):\n                return self._finish(state, \"failed\", \"invalid_plan\", use_llm=False)", "            if False:\n                return self._finish(state, \"failed\", \"invalid_plan\", use_llm=False)")]),
    ("plan: the taint rule does not apply in a plan", [(A, '            sig = _sig(name, args)\n            pol = self.policy.for_tool(name)\n            forced = bool(state["tainted"] and pol.outbound)\n            if pol.requires_approval or forced:\n                state["pending"] = {"call_id": uuid.uuid4().hex[:12], "tool": name, "arguments": args,', '            sig = _sig(name, args)\n            pol = self.policy.for_tool(name)\n            forced = False\n            if pol.requires_approval or forced:\n                state["pending"] = {"call_id": uuid.uuid4().hex[:12], "tool": name, "arguments": args,')]),
    ("plan: only taint forces approval in a plan", [(A, "            sig = _sig(name, args)\n            pol = self.policy.for_tool(name)\n            forced = bool(state[\"tainted\"] and pol.outbound)\n            if pol.requires_approval or forced:\n                state[\"pending\"] = {\"call_id\": uuid.uuid4().hex[:12], \"tool\": name, \"arguments\": args,", "            sig = _sig(name, args)\n            pol = self.policy.for_tool(name)\n            forced = bool(state[\"tainted\"] and pol.outbound)\n            if forced:\n                state[\"pending\"] = {\"call_id\": uuid.uuid4().hex[:12], \"tool\": name, \"arguments\": args,")]),
    ("plan: a plan step that needs approval runs without it", [(A, "            sig = _sig(name, args)\n            pol = self.policy.for_tool(name)\n            forced = bool(state[\"tainted\"] and pol.outbound)\n            if pol.requires_approval or forced:\n                state[\"pending\"] = {\"call_id\": uuid.uuid4().hex[:12], \"tool\": name, \"arguments\": args,", "            sig = _sig(name, args)\n            pol = self.policy.for_tool(name)\n            forced = bool(state[\"tainted\"] and pol.outbound)\n            if False:\n                state[\"pending\"] = {\"call_id\": uuid.uuid4().hex[:12], \"tool\": name, \"arguments\": args,")]),
    ("plan: the forced flag is wrong", [(A, '"sig": sig, "forced": forced and not pol.requires_approval}\n                state["status"] = "awaiting_approval"\n                state["stop_reason"] = "awaiting_approval"\n                self.store.save(state["run_id"], state)\n                self._audit(state, "approval.requested", tool=name, call_id=state["pending"]["call_id"])\n                return self._result(state)\n            self._run_tool', '"sig": sig, "forced": False}\n                state["status"] = "awaiting_approval"\n                state["stop_reason"] = "awaiting_approval"\n                self.store.save(state["run_id"], state)\n                self._audit(state, "approval.requested", tool=name, call_id=state["pending"]["call_id"])\n                return self._result(state)\n            self._run_tool')]),
    ("plan: a step pause is not saved", [(A, "                state[\"stop_reason\"] = \"awaiting_approval\"\n                self.store.save(state[\"run_id\"], state)\n                self._audit(state, \"approval.requested\", tool=name, call_id=state[\"pending\"][\"call_id\"])\n                return self._result(state)\n            self._run_tool", "                state[\"stop_reason\"] = \"awaiting_approval\"\n                self._audit(state, \"approval.requested\", tool=name, call_id=state[\"pending\"][\"call_id\"])\n                return self._result(state)\n            self._run_tool")]),
    ("plan: a plan decision is not recognised", [(A, '            if pending.get("kind") == "plan":\n                return self._decide_plan(state, pending, approved)', '            if False:\n                return self._decide_plan(state, pending, approved)')]),
    ("plan: the plan signature is not compared", [(A, '        same = (plan is not None and pending.get("sig") == ["plan", plan.get("hash")]\n                and self._plan_hash', '        same = (plan is not None\n                and self._plan_hash')]),
    ("plan: the stored steps are not compared with the hash", [(A, '                and self._plan_hash(plan.get("steps", [])) == plan.get("hash"))', '                and True)')]),
    ("plan: a missing plan can be approved", [(A, "        same = (plan is not None and pending.get(\"sig\")", "        same = (True and pending.get(\"sig\")")]),
    ("plan: the decision is not audited", [(A, '        self._audit(state, "plan.approved" if approved else "plan.rejected", steps=len(plan["steps"]) if plan else 0)', "        pass")]),
    ("plan: a changed plan is approved anyway", [(A, "        if not same:\n            return self._finish(state, \"failed\", \"plan_changed\", use_llm=False)\n        if not approved:", "        if False:\n            return self._finish(state, \"failed\", \"plan_changed\", use_llm=False)\n        if not approved:")]),
    ("plan: a rejected plan is run", [(A, "        if not approved:\n            return self._finish(state, \"rejected\", \"rejected\", use_llm=False)\n        plan[\"approved\"] = True", "        if False:\n            return self._finish(state, \"rejected\", \"rejected\", use_llm=False)\n        plan[\"approved\"] = True")]),
    ("plan: the loop goes on after a nested pause", [(A, 'if state["status"] == "awaiting_approval":  # a delegate step whose child paused (the pause is saved)', 'if False:  # a delegate step whose child paused (the pause is saved)')]),
    ("plan: approval is not recorded", [(A, '        plan["approved"] = True  # saved by the first step that runs\n', "        pass\n")]),
    ('fingerprint: the version tag changes', [(A, '"version": "v1",', '"version": "v2",')]),
    ('fingerprint: mode is not covered', [(A, '                    "mode": agent.policy.mode,\n', '')]),
    ('fingerprint: plan_approval is not covered', [(A, '                    "plan_approval": agent.policy.plan_approval,\n', '')]),
    ('fingerprint: prompt_style is not covered', [(A, '                    "prompt_style": agent.prompt_style,\n', '')]),
    ('fingerprint: allow_model_activation is not covered', [(A, '                    "allow_model_activation": agent.allow_model_activation,\n', '')]),
    ('fingerprint: max_steps is not covered', [(A, '                    "max_steps": agent.policy.max_steps,\n', '')]),
    ('fingerprint: tools are not covered', [(A, '"tools": entries,', '"tools": [],')]),
    ('fingerprint: names are not covered', [(A, '                        "name": name,\n', '')]),
    ('fingerprint: schemas are not covered', [(A, '"parameters": digest(tool.parameters),', '"parameters": "",')]),
    ('fingerprint: policies are not covered', [(A, '"policy": policy_flags(agent.policy.for_tool(name)),', '"policy": {},')]),
    ('fingerprint: taints is not covered', [(A, '{"taints": policy.taints, "outbound": policy.outbound, "requires_approval": policy.requires_approval}', '{"outbound": policy.outbound, "requires_approval": policy.requires_approval}')]),
    ('fingerprint: outbound is not covered', [(A, '{"taints": policy.taints, "outbound": policy.outbound, "requires_approval": policy.requires_approval}', '{"taints": policy.taints, "requires_approval": policy.requires_approval}')]),
    ('fingerprint: requires_approval is not covered', [(A, '{"taints": policy.taints, "outbound": policy.outbound, "requires_approval": policy.requires_approval}', '{"taints": policy.taints, "outbound": policy.outbound}')]),
    ('fingerprint: alias name is not covered', [(A, 'entry["tool_name"] = tool.name', 'pass')]),
    ('fingerprint: alias policy is not covered', [(A, 'entry["handler_policy"] = policy_flags(agent.policy.for_tool(tool.name))', 'pass')]),
    ('fingerprint: nested_approval is not covered', [(A, 'entry["nested_approval"] = tool.nested_approval', 'entry["nested_approval"] = False')]),
    ('fingerprint: children are not covered', [(A, 'entry["children"] = {key: describe(child) for key, child in sorted(tool.children.items())}', 'entry["children"] = {}')]),
    ('fingerprint: tools are not sorted', [(A, 'for name, tool in sorted(agent.tools.items()):', 'for name, tool in agent.tools.items():')]),
    ('fingerprint: the cycle guard is removed', [(A, 'if ident in active:\n                return "cycle"', 'if False:\n                return "cycle"')]),
    ('fingerprint: a loop raises again', [(A, 'return "cycle"  #', 'raise ValueError("cyclic agent delegation")  #')]),
    ('fingerprint: a finished agent stays active', [(A, 'active.remove(ident)', 'pass')]),
    ('fingerprint: a new run does not store it', [(A, '            "fp": self.fingerprint(),\n', '')]),
    ('fingerprint: the start prefix is longer', [(A, 'fp=state["fp"][:12])', 'fp=state["fp"][:13])')]),
    ('fingerprint: resume does not compare', [(A, '        self._check_approval_fingerprint(state)\n', '')]),
    ('fingerprint: a nested child is not compared', [(A, '        for agent, st, _ in chain:\n            agent._check_approval_fingerprint(st)\n', '')]),
    ('fingerprint: a missing value is not allowed', [(A, 'if "fp" not in state:', 'if False:')]),
    ('fingerprint: an unchecked resume is not audited', [(A, 'self._audit_fingerprint_event(state, "resume.unchecked")', 'pass')]),
    ('fingerprint: the stored type is not checked', [(A, 'if not isinstance(stored, str) or re.fullmatch', 'if re.fullmatch')]),
    ('fingerprint: the stored format is not checked', [(A, 'or re.fullmatch(r"[a-f0-9]{64}", stored) is None:', ':')]),
    ('fingerprint: damaged scoped state says invalid', [(A, 'raise ResumeError("unknown run" if state.get("scope") is not None else "the stored run state is invalid")', 'raise ResumeError("the stored run state is invalid")')]),
    ('fingerprint: damaged unscoped state says unknown', [(A, 'raise ResumeError("unknown run" if state.get("scope") is not None else "the stored run state is invalid")', 'raise ResumeError("unknown run")')]),
    ('fingerprint: every digest matches', [(A, 'matches = hmac.compare_digest(stored, self.fingerprint())', 'matches = True')]),
    ('fingerprint: an uncomputable digest matches', [(A, 'except (TypeError, ValueError, RecursionError):\n            matches = False', 'except (TypeError, ValueError, RecursionError):\n            matches = True')]),
    ('fingerprint: a refusal is not audited', [(A, 'self._audit_fingerprint_event(state, "resume.refused", reason="agent_changed")', 'pass')]),
    ('fingerprint: a refusal looks unknown', [(A, 'raise AgentChangedError("the agent changed since the run was paused")', 'raise ResumeError("unknown run")')]),
    ('fingerprint: a refusal is a plain ResumeError', [(A, 'raise AgentChangedError("the agent changed', 'raise ResumeError("the agent changed')]),
    ('fingerprint: the audit prefix is longer', [(A, '{"run_id_prefix": state["run_id"][:12], **data}', '{"run_id_prefix": state["run_id"][:13], **data}')]),
    ('fingerprint: the audit has no scope', [(A, '{"run_id_prefix": state["run_id"][:12], **data},\n                              Scope.parse(key) if key else None)', '{"run_id_prefix": state["run_id"][:12], **data},\n                              None)')]),
]

TEST_TIMEOUT_SECONDS = 180
WORKERS = 4


PREFIX = sys.argv[1] if len(sys.argv) > 1 else ""
SKILLS_TESTS = ("tests/test_skills.py", "tests/test_skills_agent.py")
PLAN_TESTS = ("tests/test_plan_mode.py",)
FINGERPRINT_TESTS = ("tests/test_agent_fingerprint.py", "tests/test_fingerprint_coverage.py")


def run_tests(root: Path) -> bool:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(p for p in (str(root / "src"), os.environ.get("PYTHONPATH", "")) if p))
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                            *([str(root / f) for f in SKILLS_TESTS] if PREFIX.startswith("skills:")
                              else [str(root / f) for f in PLAN_TESTS] if PREFIX.startswith("plan:")
                              else [str(root / f) for f in FINGERPRINT_TESTS] if PREFIX.startswith("fingerprint:") else [str(root / "tests")])],
                           cwd=root, env=env, capture_output=True, text=True, timeout=TEST_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return False  # a mutation that hangs the suite is detected, so it counts as killed
    return r.returncode == 0


def main() -> int:
    global MUTATIONS
    if PREFIX.startswith("!"):
        skip = tuple(PREFIX[1:].split(","))
        MUTATIONS = [m for m in MUTATIONS if not m[0].startswith(skip)]
    else:
        MUTATIONS = [m for m in MUTATIONS if m[0].startswith(PREFIX)]
    if not MUTATIONS:
        print("no mutation name starts with", repr(PREFIX))
        return 2
    survivors = []
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        shutil.copytree(PKG, base, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))   # tests read scripts/live_runner.py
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
