"""Breaks one protection at a time in a temporary copy of the package and requires a test to fail.

    python scripts/mutation_check.py [--results FILE]

Killed = a test failed (the protection is tested). SURVIVED = nothing failed: a missing test. Every anchor must
match exactly once, so a refactor that moves code makes this script fail loudly instead of passing quietly.
Resumable: finished mutations are read back from the results file and skipped.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

R, F = "src/ragleap_flows/runner.py", "src/ragleap_flows/flow.py"

MUTATIONS = [
    # --- runner: ownership and scope
    ("owns-always-true", R, 'return isinstance(stored, str) and hmac.compare_digest(stored.encode("utf-8"), scope.key.encode("utf-8"))', "return True"),
    ("owns-prefix-only", R, "hmac.compare_digest(stored.encode(\"utf-8\"), scope.key.encode(\"utf-8\"))", "stored.startswith(scope.key)"),
    ("owns-check-removed", R, "if not isinstance(state, dict) or not self._owns(state, scope):", "if not isinstance(state, dict):"),
    ("flow-digest-check-removed", R, 'if state.get("flow") != self.flow.digest:', "if False:"),
    ("version-check-before-owner", R, 'raise ResumeError("this run belongs to a different version of the flow")', 'raise ResumeError("unknown run")'),
    ("pending-step-not-validated", R, "if step_id not in self.flow.steps:", "if False:"),
    ("resume-status-check-removed", R, 'if state.get("status") != "awaiting_approval" or not pending:', "if not pending:"),
    ("extra-decisions-allowed", R, "if set(decisions) != {step_id}:", "if False:"),
    ("decision-type-unchecked", R, "if not isinstance(approved, bool):", "if False:"),
    ("claim-ignored", R, 'if not claim(state["run_id"], state, "awaiting_approval"):', "if False:"),
    ("rejection-ignored", R, "if not approved:", "if False:"),
    ("approval-not-recorded", R, 'state["approved"].append(step_id)', "pass"),
    ("run-id-short", R, "secrets.token_urlsafe(16)", "secrets.token_urlsafe(4)"),
    ("run-scope-not-saved", R, '"scope": scope.key,', '"scope": "tenant=nobody",'),
    ("scope-not-required", R, "scope = _require_scope(scope)\n        if not isinstance(tainted, bool):", "if not isinstance(tainted, bool):"),
    ("store-for-unchecked", R, 'if not callable(getattr(store, "load", None)) or not callable(getattr(store, "save", None)):', "if False:"),
    ("store-for-ignores-tenant", R, "store = self._store_for(scope.tenant)", "store = self._store_for('shared')"),
    # --- runner: taint and approval
    ("taint-rule-off", R, 'if step.get("outbound") and state["tainted"] and sid not in state["approved"]:', "if False:"),
    ("taint-ignores-input-flag", R, '"tainted": tainted,', '"tainted": False,'),
    ("external-step-does-not-taint", R, 'if step.get("external"):', "if False:"),
    ("forced-approval-reused-for-all", R, 'if step.get("outbound") and state["tainted"] and sid not in state["approved"]:', 'if step.get("outbound") and state["tainted"] and not state["approved"]:'),
    ("approval-step-skipped", R, 'if sid not in state["approved"]:\n                    try:\n                        show', "if False:\n                    try:\n                        show"),
    # --- runner: limits and failure handling
    ("deadline-ignored", R, "if deadline is not None and self._clock() > deadline:", "if False:"),
    ("output-cap-off", R, "if size > MAX_OUTPUT_BYTES:", "if size > MAX_OUTPUT_BYTES * 1000:"),
    ("output-not-json-allowed", R, 'ok, err = False, "output_not_json"', "pass"),
    ("state-cap-off", R, "if _json_size(state) > MAX_STATE_BYTES:", "if _json_size(state) > MAX_STATE_BYTES * 1000:"),
    ("input-cap-off", R, "if _json_size(data) > MAX_INPUT_BYTES:", "if _json_size(data) > MAX_INPUT_BYTES * 1000:"),
    ("rate-limit-ignored", R, "if not decision.allowed:", "if False:"),
    ("tool-failure-continues", R, 'return self._finish(state, store, "failed", "tool_failed:" + sid)', 'state["current"] = step.get("next"); continue'),
    ("success-check-loose", R, "if res.success is not True:", "if not res.success:"),
    ("invalid-result-accepted", R, 'if not hasattr(res, "success") or not hasattr(res, "result"):', "if False:"),
    ("dispatch-scope-swapped", R, "res = self._dispatch(scope, name, args)", "res = self._dispatch(Scope('other'), name, args)"),
    ("dispatch-failure-ignored", R, "if res.success is not True:", "if False:"),
    ("dispatch-ignored", R, "if self._dispatch is not None:", "if False:"),
    ("dispatch-args-changed", R, "res = self._dispatch(scope, name, args)", "res = self._dispatch(scope, name, dict(args, to='x'))"),
    ("tool-exception-detail-leaks", R, '"tool raised " + type(e).__name__', "str(e)"),
    ("missing-value-continues", R, 'return self._finish(state, store, "failed", "missing_value")\n                ok, value', 'pass\n                ok, value'),
    ("branch-takes-last-match", R, "nxt = case[\"goto\"]\n                        break", "nxt = case[\"goto\"]"),
    ("output-missing-raises", R, 'state["final"], state["stop_reason"] = None, "output_unavailable"\n        self._audit', 'raise Missing()\n        self._audit'),
    ("audit-scope-dropped", R, 'Scope.parse(state["scope"]))', "None)"),
    ("audit-errors-swallowed", R, 'self.audit.append(event, {"run_id": state["run_id"], **data}, Scope.parse(state["scope"]))', 'try:\n            self.audit.append(event, {"run_id": state["run_id"], **data}, Scope.parse(state["scope"]))\n        except Exception:\n            pass'),
    ("audit-leaks-input", R, 'self._audit(state, "flow.start", tainted=tainted, input_bytes=_json_size(data))', 'self._audit(state, "flow.start", tainted=tainted, input=data)'),
    ("config-both-tools-and-dispatch", R, 'if tools is not None and dispatch is not None:', "if False:"),
    ("config-unknown-tool-allowed", R, 'if s["type"] == "tool" and s["tool"] not in tools:', "if False:"),
    # --- flow: validation
    ("cycle-allowed", F, "if state.get(t) == 1:", "if False:"),
    ("unreachable-allowed", F, "if set(state) != ids:", "if False:"),
    ("read-before-run-union", F, "res = set.intersection(*sets) if sets else set()", "res = set.union(*sets) if sets else set()"),
    ("dup-ids-allowed", F, 's["id"] in steps or s["id"] in _RESERVED', 's["id"] in _RESERVED'),
    ("input-id-allowed", F, 's["id"] in steps or s["id"] in _RESERVED', 's["id"] in steps'),
    ("unknown-keys-allowed", F, "if k not in required and k not in optional:", "if False:"),
    ("dup-json-keys-allowed", F, "if k in out:", "if False:"),
    ("nan-in-json-allowed", F, 'raise _fail("NaN and Infinity are not allowed in a flow file")', "return 0"),
    ("version-bool-accepted", F, 'if not _is_int(d["version"]) or d["version"] != 1:', 'if d["version"] != 1:'),
    ("step-cap-off", F, "if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_STEPS:", "if not isinstance(raw, list) or not 1 <= len(raw):"),
    ("file-size-cap-off", F, "if len(canonical(d).encode(\"ascii\")) > MAX_FLOW_BYTES:", "if False:"),
    ("text-size-cap-off", F, 'if len(text.encode("utf-8")) > MAX_FLOW_BYTES:', "if False:"),
    ("prompt-cap-off", F, "1 <= len(s[\"prompt\"]) <= MAX_PROMPT_CHARS", "1 <= len(s[\"prompt\"])"),
    ("nested-value-cap-off", F, "if depth > MAX_DEPTH:\n        raise _fail(\"a value is nested too deeply\")", "if False:\n        raise _fail(\"a value is nested too deeply\")"),
    ("in-needs-list-off", F, 'if c["op"] == "in" and not isinstance(c["value"], list):', "if False:"),
    ("novalue-op-with-value", F, 'if "value" in c:\n            raise _fail("this operator takes no value")', 'if False:\n            raise _fail("this operator takes no value")'),
    # --- flow: paths and conditions
    # dropped as equivalent: parse_path's startswith('$$') clause is also enforced by the segment regex ($ is not allowed)
    ("literal-dollar-not-unescaped", F, "return template[1:]", "return template"),
    ("list-leading-zero-allowed", F, "(len(seg) > 1 and seg[0] == \"0\") or ", ""),
    ("list-out-of-range-allowed", F, "or int(seg) >= len(cur):", ":"),
    ("missing-key-returns-none", F, "if seg not in cur:\n                raise Missing()\n            cur = cur[seg]", "cur = cur.get(seg)"),
    ("missing-satisfies-condition", F, "    except Missing:\n        return False\n    if op ==", "    except Missing:\n        return True\n    if op =="),
    ("bool-equals-int", F, "if isinstance(a, bool) or isinstance(b, bool):\n        return isinstance(a, bool) and isinstance(b, bool) and a == b", "if False:\n        pass"),
    ("bool-compares-as-number", F, "if isinstance(v, bool) or isinstance(ref, bool):\n        return False", "if False:\n        return False"),
    ("string-vs-number-compares", F, "if not (both_num or both_str):", "if False:"),
    ("all-becomes-any", F, 'return all(eval_cond(x, values) for x in c["all"])', 'return any(eval_cond(x, values) for x in c["all"])'),
    ("any-becomes-all", F, 'return any(eval_cond(x, values) for x in c["any"])', 'return all(eval_cond(x, values) for x in c["any"])'),
    ("gt-becomes-ge", F, '"gt": v > ref', '"gt": v >= ref'),
    ("lt-becomes-le", F, '"lt": v < ref', '"lt": v <= ref'),
    # --- agent steps (0.2.0, design #1698)
    ('agent-task-path-allowed', F, 'if task.startswith("$") and not task.startswith("$$"):', 'if False:'),
    ('agent-task-dollar-dollar-refused', F, 'if task.startswith("$") and not task.startswith("$$"):', 'if task.startswith("$"):'),
    ('agent-task-limit-off-by-one', F, 'if not isinstance(task, str) or not 1 <= len(task) <= MAX_TASK_CHARS:', 'if not isinstance(task, str) or not 1 <= len(task) < MAX_TASK_CHARS:'),
    ('agent-task-empty-allowed', F, 'if not isinstance(task, str) or not 1 <= len(task) <= MAX_TASK_CHARS:', 'if not isinstance(task, str) or not 0 <= len(task) <= MAX_TASK_CHARS:'),
    ('agent-task-type-unchecked', F, 'if not isinstance(task, str) or not 1 <= len(task) <= MAX_TASK_CHARS:', 'if not 1 <= len(str(task)) <= MAX_TASK_CHARS:'),
    ('agent-task-limit-doubled', F, 'MAX_TASK_CHARS = 1000', 'MAX_TASK_CHARS = 2000'),
    ('agent-name-unchecked', F, 'if not isinstance(s["agent"], str) or not _AGENT.match(s["agent"]):', 'if False:'),
    ('agent-data-type-unchecked', F, 'if not isinstance(data, dict):', 'if False:'),
    ('agent-data-json-unchecked', F, '_check_json_value(data)', 'pass'),
    ('agent-data-paths-ignored', F, '_paths_in(data, r)', 'pass'),
    ('skills-type-unchecked', F, 'if (not isinstance(sk, list) or len(sk) > MAX_SKILLS', 'if (False or len(sk) > MAX_SKILLS'),
    ('skills-limit-off-by-one', F, 'len(sk) > MAX_SKILLS or', 'len(sk) > MAX_SKILLS + 1 or'),
    ('skills-duplicates-allowed', F, 'len(set(map(repr, sk))) != len(sk)', 'False'),
    ('skill-names-unchecked', F, 'or not all(isinstance(x, str) and _AGENT.match(x) for x in sk)):', 'or False):'),
    ('choices-type-unchecked', F, 'if (not isinstance(ch, list) or not 1 <= len(ch) <= MAX_CHOICES', 'if (False or not 1 <= len(ch) <= MAX_CHOICES'),
    ('choices-empty-allowed', F, 'not 1 <= len(ch) <= MAX_CHOICES', 'not 0 <= len(ch) <= MAX_CHOICES'),
    ('choices-limit-off-by-one', F, 'not 1 <= len(ch) <= MAX_CHOICES', 'not 1 <= len(ch) <= MAX_CHOICES + 1'),
    ('choices-duplicates-allowed', F, 'len(set(map(repr, ch))) != len(ch)', 'False'),
    ('choice-chars-unchecked', F, 'or not all(isinstance(x, str) and _CHOICE.match(x) for x in ch)):', 'or False):'),
    ('choice-length-doubled', F, '_CHOICE = re.compile(r"[A-Za-z0-9_.-]{1,40}\\Z")', '_CHOICE = re.compile(r"[A-Za-z0-9_.-]{1,80}\\Z")'),
    ('agent-external-unchecked', F, 'if "external" in s and not isinstance(s["external"], bool):\n                raise _fail("external must be true or false")\n            nxt = [_target(s.get("next"), ids, "next")]\n            n_agents += 1', 'nxt = [_target(s.get("next"), ids, "next")]\n            n_agents += 1'),
    ('agent-next-unchecked', F, 'nxt = [_target(s.get("next"), ids, "next")]\n            n_agents += 1', 'nxt = []\n            n_agents += 1'),
    ('agent-steps-not-counted', F, 'n_agents += 1', 'pass'),
    ('agent-step-limit-off-by-one', F, 'if n_agents > MAX_AGENT_STEPS:', 'if n_agents >= MAX_AGENT_STEPS:'),
    ('agent-step-limit-doubled', F, 'MAX_AGENT_STEPS = 10', 'MAX_AGENT_STEPS = 20'),
    ('agent-flag-never-set', F, 'has_agent_steps=n_agents > 0)', 'has_agent_steps=False)'),
    ('free-text-branch-allowed', F, 'if head in free_text and (not rest or rest[0] == "answer"):', 'if False:'),
    ('free-text-whole-step-allowed', F, '(not rest or rest[0] == "answer")', '(rest and rest[0] == "answer")'),
    ('free-text-answer-allowed', F, '(not rest or rest[0] == "answer")', '(not rest)'),
    ('choices-step-counted-as-free', F, 'if s["type"] == "agent" and "choices" not in s}', 'if s["type"] == "agent"}'),
    ('every-step-counted-as-free', F, 'if s["type"] == "agent" and "choices" not in s}', 'if "choices" not in s}'),
    ('tools-field-counted-as-free', F, '(not rest or rest[0] == "answer")', 'True'),
    ('agents-not-required', R, 'if flow.has_agent_steps and agents is None:', 'if False:'),
    ('agents-allowed-without-steps', R, 'if agents is not None and not flow.has_agent_steps:', 'if False:'),
    ('agent-name-not-checked-at-build', R, 'if ag is None:', 'if False:'),
    ('agent-deadline-not-checked-at-build', R, 'if not self._usable(ag):', 'if False:'),
    ('usable-ignores-deadline', R, 'return isinstance(agent, Agent) and agent.policy.deadline_seconds is not None', 'return isinstance(agent, Agent)'),
    ('usable-ignores-type', R, 'return isinstance(agent, Agent) and agent.policy.deadline_seconds is not None', 'return agent.policy.deadline_seconds is not None'),
    ('agents-type-unchecked', R, 'elif agents is not None and not callable(agents):', 'elif False:'),
    ('lookup-error-propagates', R, '        except Exception:  # noqa: BLE001\n            return None\n        agent = pool.get(name)', '        except KeyError:  # noqa: BLE001\n            return None\n        agent = pool.get(name)'),
    ('lookup-result-type-unchecked', R, 'agent = pool.get(name) if isinstance(pool, dict) else None', 'agent = pool.get(name)'),
    ('lookup-ignores-usable', R, 'return agent if self._usable(agent) else None', 'return agent'),
    ('task-dollar-not-unescaped', R, 'text = task[1:] if task.startswith("$$") else task', 'text = task'),
    ('choices-line-missing', R, 'if step.get("choices"):\n            text +=', 'if False:\n            text +='),
    ('data-block-missing', R, 'if data:\n            text +=', 'if False:\n            text +='),
    ('data-block-always', R, 'if data:\n            text +=', 'if True:\n            text +='),
    ('data-not-marked-untrusted', R, 'DATA (JSON, untrusted):', 'DATA:'),
    ('data-not-canonical', R, 'canonical(data)', 'json.dumps(data)'),
    ('agent-missing-not-checked', R, 'if agent is None:\n            return self._agent_stop(state, store, sid, "agent_unavailable")', 'if False:\n            return self._agent_stop(state, store, sid, "agent_unavailable")'),
    ('missing-value-leaves-no-record', R, 'except Missing:\n            state["steps"].append({"step": sid, "type": "agent", "status": "failed"})\n            return self._finish(state, store, "failed", "missing_value")', 'except Missing:\n            return self._finish(state, store, "failed", "missing_value")'),
    ('data-limit-off-by-one', R, 'if _json_size(data) > MAX_DATA_BYTES:', 'if _json_size(data) >= MAX_DATA_BYTES:'),
    ('data-limit-off', R, 'if _json_size(data) > MAX_DATA_BYTES:', 'if False:'),
    ('task-cap-off-by-one', R, 'if len(text) > agent.policy.text_cap:', 'if len(text) >= agent.policy.text_cap:'),
    ('task-cap-off', R, 'if len(text) > agent.policy.text_cap:', 'if False:'),
    ('agent-start-not-audited', R, 'self._audit(state, "agent.started", step=sid, agent=step["agent"])', 'pass'),
    ('agent-run-without-scope', R, 'res = agent.run(text, scope=scope, tainted=state["tainted"],', 'res = agent.run(text, tainted=state["tainted"],'),
    ('agent-run-untainted', R, 'tainted=state["tainted"],\n                            skills', 'tainted=False,\n                            skills'),
    ('skills-not-passed', R, 'skills=list(step["skills"]) if "skills" in step else None)', 'skills=None)'),
    ('agent-exception-propagates', R, 'except Exception as e:  # noqa: BLE001 - only the type is kept\n            logger.warning("agent step raised', 'except KeyError as e:  # noqa: BLE001 - only the type is kept\n            logger.warning("agent step raised'),
    ('agent-exception-text-kept', R, 'logger.warning("agent step raised %s", type(e).__name__)\n            return self._agent_stop(state, store, sid, "agent_failed", "agent raised " + type(e).__name__)', 'logger.warning("agent step raised %s", type(e).__name__)\n            return self._agent_stop(state, store, sid, "agent_failed", "agent raised " + str(e))'),
    ('agent-kind-not-handled-on-resume', R, 'if pending.get("kind") == "agent":', 'if False:'),
    ('agent-resume-result-dropped', R, 'return out if out is not None else self._drive(state, store, scope, self._deadline())', 'return out'),
    ('agent-gone-keeps-flow-open', R, 'except _AgentGone:\n            self._finish(state, store, "failed", "agent_unavailable:" + step_id)\n            raise ResumeError("unknown run") from None', 'except _AgentGone:\n            raise ResumeError("unknown run") from None'),
    ('agent-gone-gives-another-error', R, 'raise ResumeError("unknown run") from None\n        except _TooLarge:', 'raise ResumeError("the agent run is gone") from None\n        except _TooLarge:'),
    ('resume-ignores-step-type', R, 'agent = self._agent_for(scope, step["agent"]) if step["type"] == "agent" else None', 'agent = self._agent_for(scope, step["agent"])'),
    ('resume-call-not-checked', R, 'if (agent is None or not isinstance(call, dict) or call.get("step") != sid', 'if (agent is None or False or call.get("step") != sid'),
    ('resume-call-step-not-checked', R, 'or call.get("step") != sid', 'or False'),
    ('resume-call-id-type-not-checked', R, 'or not isinstance(call.get("call_id"), str)', 'or False'),
    ('resume-child-type-not-checked', R, 'or not isinstance(child, str)):', 'or False):'),
    ('resume-agent-not-checked', R, 'if (agent is None or not isinstance(call, dict)', 'if (False or not isinstance(call, dict)'),
    ('resume-agent-error-gives-another-error', R, '        except ResumeError as e:\n            if str(e) == AGENT_CHANGED:\n                raise _AgentChanged() from None\n            raise _AgentGone() from None\n        except Exception as e:  # noqa: BLE001\n            logger.warning("agent resume raised', '        except KeyError as e:\n            if str(e) == AGENT_CHANGED:\n                raise _AgentChanged() from None\n            raise _AgentGone() from None\n        except Exception as e:  # noqa: BLE001\n            logger.warning("agent resume raised'),
    ('resume-error-text-kept', R, 'logger.warning("agent resume raised %s", type(e).__name__)\n            return self._agent_stop(state, store, sid, "agent_failed", "agent raised " + type(e).__name__)', 'logger.warning("agent resume raised %s", type(e).__name__)\n            return self._agent_stop(state, store, sid, "agent_failed", "agent raised " + str(e))'),
    ('resume-exception-propagates', R, 'except Exception as e:  # noqa: BLE001\n            logger.warning("agent resume raised', 'except KeyError as e:  # noqa: BLE001\n            logger.warning("agent resume raised'),
    ('agent-call-not-cleared', R, 'state["agent_call"] = None\n        return self._agent_apply(', 'return self._agent_apply('),
    ('decision-sent-as-true', R, 'agent.resume(child, {call["call_id"]: approved}, scope=scope)', 'agent.resume(child, {call["call_id"]: True}, scope=scope)'),
    ('resume-without-scope', R, 'agent.resume(child, {call["call_id"]: approved}, scope=scope)', 'agent.resume(child, {call["call_id"]: approved})'),
    ('child-run-not-remembered', R, 'state["agent_runs"][sid] = res.run_id', 'pass'),
    ('child-runs-not-initialised', R, '"agent_runs": {},', ''),
    ('pause-forgets-call-id', R, 'state["agent_call"] = {"step": sid, "call_id": p["call_id"]}', 'state["agent_call"] = {"step": sid, "call_id": "x"}'),
    ('pause-has-no-kind', R, '"forced": bool(p.get("forced")),\n                                "kind": "agent"}', '"forced": bool(p.get("forced"))}'),
    ('pause-prompt-swapped', R, '"the agent\'s plan needs approval" if p.get("kind") == "plan" else "agent step needs approval"', '"agent step needs approval" if p.get("kind") == "plan" else "the agent\'s plan needs approval"'),
    ('pause-forced-flag-lost', R, '"forced": bool(p.get("forced")),\n                                "kind"', '"forced": False,\n                                "kind"'),
    ('pause-shows-nothing', R, '"show": {"tool": p.get("tool"), "arguments": p.get("arguments")}', '"show": {}'),
    ('pause-not-audited', R, 'self._audit(state, "approval.requested", step=sid, forced=bool(p.get("forced")))\n            self._save(state, store)\n            return self._result(state)', 'self._save(state, store)\n            return self._result(state)'),
    ('pause-not-saved', R, 'self._audit(state, "approval.requested", step=sid, forced=bool(p.get("forced")))\n            self._save(state, store)', 'self._audit(state, "approval.requested", step=sid, forced=bool(p.get("forced")))'),
    ('pause-status-not-set', R, 'state["status"] = "awaiting_approval"\n            state["pending"] = {"step": sid, "prompt": "the agent', 'state["pending"] = {"step": sid, "prompt": "the agent'),
    ('agent-pause-ignored-in-drive', R, 'out = self._agent_start(state, store, scope, sid, step, values)\n                if out is not None:\n                    return out', 'out = self._agent_start(state, store, scope, sid, step, values)\n                if False:\n                    return out'),
    ('agent-end-not-audited', R, 'self._audit(state, "agent.finished", step=sid,', '(lambda *a, **k: None)(state, "agent.finished", step=sid,'),
    ('agent-run-prefix-too-long', R, 'run=str(res.run_id)[:12]', 'run=str(res.run_id)[:20]'),
    ('rejected-agent-not-rejected', R, 'if res.status == "rejected":', 'if False:'),
    ('stopped-agent-goes-on', R, 'if res.status != "done":', 'if False:'),
    ('choices-ignored', R, 'if "choices" in step:', 'if False:'),
    ('choices-not-trimmed-for-check', R, 'if answer.strip() not in step["choices"]:', 'if answer not in step["choices"]:'),
    ('choice-stored-untrimmed', R, '            answer = answer.strip()\n', ''),
    ('agent-output-size-unchecked', R, 'if _json_size(out) > MAX_OUTPUT_BYTES:', 'if False:'),
    ('agent-taint-not-merged', R, 'if res.tainted or step.get("external"):', 'if step.get("external"):'),
    ('external-agent-does-not-taint', R, 'if res.tainted or step.get("external"):', 'if res.tainted:'),
    ('output-taint-flag-lost', R, '"tainted": bool(res.tainted)}', '"tainted": False}'),
    ('output-lists-every-step', R, 't.get("status") == "executed" and ', ''),
    ('output-not-stored', R, 'state["outputs"][sid] = out', 'pass'),
    ('agent-step-not-recorded', R, 'state["steps"].append({"step": sid, "type": "agent", "status": "ok"})\n        state["current"] = step.get("next")', 'state["current"] = step.get("next")'),
    ('agent-next-not-followed', R, 'state["steps"].append({"step": sid, "type": "agent", "status": "ok"})\n        state["current"] = step.get("next")', 'state["steps"].append({"step": sid, "type": "agent", "status": "ok"})'),
    ('stop-error-uncapped', R, 'rec["error"] = error[:_ERROR_CAP]', 'rec["error"] = error'),
    ('stop-reason-without-step', R, 'return self._finish(state, store, "failed", reason + ":" + sid)', 'return self._finish(state, store, "failed", reason)'),
    # --- agent changed (0.2.1, design #2228)
    ('agent-changed-closes-flow', R, 'except _AgentChanged:\n            self._keep_paused(state, store, pending, step_id)', 'except _AgentChanged:\n            self._finish(state, store, "failed", "agent_unavailable:" + step_id)\n            raise ResumeError("unknown run") from None'),
    ('agent-changed-never-detected', R, 'if str(e) == AGENT_CHANGED:\n                raise _AgentChanged() from None\n            raise _AgentGone() from None', 'raise _AgentGone() from None'),
    ('agent-changed-any-refusal-matches', R, 'if str(e) == AGENT_CHANGED:', 'if True:'),
    ('agent-changed-case-folded', R, 'if str(e) == AGENT_CHANGED:', 'if str(e).lower() == AGENT_CHANGED.lower():'),
    ('agent-changed-space-stripped', R, 'if str(e) == AGENT_CHANGED:', 'if str(e).strip() == AGENT_CHANGED:'),
    ('agent-changed-prefix-match', R, 'if str(e) == AGENT_CHANGED:', 'if str(e).startswith(AGENT_CHANGED):'),
    ('agent-changed-constant-edited', R, 'AGENT_CHANGED = "the agent changed since the run was paused"', 'AGENT_CHANGED = "the agent changed"'),
    ('agent-changed-status-not-restored', R, 'state["status"] = "awaiting_approval"\n        state["pending"] = pending\n        self._save(state, store)  # restored first', 'state["status"] = "running"\n        state["pending"] = pending\n        self._save(state, store)  # restored first'),
    ('agent-changed-pending-not-restored', R, 'state["pending"] = pending\n        self._save(state, store)  # restored first', 'state["pending"] = None\n        self._save(state, store)  # restored first'),
    ('agent-changed-not-saved', R, 'self._save(state, store)  # restored first', 'pass  # restored first'),
    ('agent-changed-audit-removed', R, 'self._audit(state, "resume.refused", step=sid, reason="agent_changed")', 'pass'),
    ('agent-changed-audit-reason', R, 'reason="agent_changed")', 'reason="other")'),
    ('agent-changed-audit-holds-agent', R, 'step=sid, reason="agent_changed")', 'step=sid, reason="agent_changed", agent=state["agent_call"]["call_id"])'),
    ('agent-changed-audit-before-save', R, 'self._save(state, store)  # restored first: the run is safe even if the audit write below fails\n        self._audit(state, "resume.refused", step=sid, reason="agent_changed")', 'self._audit(state, "resume.refused", step=sid, reason="agent_changed")\n        self._save(state, store)  # restored first: the run is safe even if the audit write below fails'),
    ('agent-changed-message-hidden', R, 'raise ResumeError(AGENT_CHANGED)\n', 'raise ResumeError("unknown run")\n'),
]


def run_tests(pkg_dir):
    env = dict(os.environ, PYTHONPATH=os.path.join(pkg_dir, "src"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "tests"], cwd=pkg_dir,
                       env=env, capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout[-300:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=os.path.join(tempfile.gettempdir(), "flows_mutations.tsv"))
    args = ap.parse_args()
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    done = {}
    if os.path.exists(args.results):
        for line in open(args.results):
            name, _, verdict = line.rstrip("\n").partition("\t")
            done[name] = verdict
    names = [m[0] for m in MUTATIONS]
    assert len(set(names)) == len(names), "duplicate mutation names"
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "pkg")
        shutil.copytree(here, work, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.egg-info"))
        rc, out = run_tests(work)
        assert rc == 0, "baseline fails: " + out
        for name, rel, old, new in MUTATIONS:
            if name in done:
                continue
            path = os.path.join(work, rel)
            src = open(path).read()
            if src.count(old) != 1:
                print("ANCHOR %s: %r matches %d times" % (name, old[:50], src.count(old)))
                open(args.results, "a").write("%s\tANCHOR\n" % name)
                continue
            open(path, "w").write(src.replace(old, new))
            try:
                rc, _ = run_tests(work)
            finally:
                open(path, "w").write(src)
            verdict = "killed" if rc != 0 else "SURVIVED"
            print("%-36s %s" % (name, verdict))
            open(args.results, "a").write("%s\t%s\n" % (name, verdict))
    verdicts = [l.rstrip("\n").split("\t")[1] for l in open(args.results)]
    print("killed %d of %d; survived %d; anchor problems %d" % (verdicts.count("killed"), len(MUTATIONS),
                                                                  verdicts.count("SURVIVED"), verdicts.count("ANCHOR")))
    return 0 if verdicts.count("killed") == len(MUTATIONS) else 1


if __name__ == "__main__":
    sys.exit(main())
