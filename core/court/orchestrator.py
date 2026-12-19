"""The chief orchestrator's plan for a case (#1881; hierarchy in #1923, work packages in #1924).

Plain code: no model, no network, no files, no regular expression on untrusted text. Every function here returns a dict with "ok" and
never raises, like messages.py and prooflog.py. The chief owns the case budget (tokens.Budget), the plan and the stop rules; a field
leader owns a share of that budget and the packages in its field; a specialist holds one validated card from specialist_cards.py.
Critics and the bench of judges stay outside this tree, so no leader can steer them.

A step is never retried against a deterministic checker with the same inputs: the same inputs give the same result, so the second run is
refused as a duplicate. A step may run again with changed inputs only inside the stop limits of evidence_stop.py (#1958), and when a
ceiling is reached the case stops with "cannot decide" and the list of what is missing, never a guess (tokens.stop_result).

Every assignment and every refusal is a record for the proof log, written by the caller through prooflog.append with kinds "spawn" and
"refusal", so a replay needs no model.
"""

from core.court import specialist_cards, tokens

FIELDS = ("documents", "internet", "audio_image", "timeline_place", "numbers")
# Which role's budget share pays for a field. DEFAULT_SHARES in tokens.py names these roles.
FIELD_ROLE = {
    "documents": "clerk",
    "internet": "investigator",
    "audio_image": "investigator",
    "timeline_place": "investigator",
    "numbers": "clerk",
}
MAX_DEPTH = 2  # chief, field leader, optional sub-leader
MAX_CHILDREN = 8  # packages a leader may hold
MAX_AGENTS = 24  # specialists in one plan
MAX_PACKAGES = 64


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


_ID_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"


def _identifier(value) -> bool:
    """A case id or a claim id: ASCII letters, digits, dash and underscore, starting with a letter."""
    return (
        isinstance(value, str)
        and 1 <= len(value) <= tokens.MAX_ID
        and value.isascii()
        and value[0].isalpha()
        and all(character in _ID_CHARS for character in value)
    )


def _whole(value) -> bool:
    return type(value) is int and value >= 0


def _claim_ids(case) -> list:
    """The claim ids of a case, in order, or [] when the case does not say."""
    if not isinstance(case, dict):
        return []
    claims = case.get("claims")
    if not isinstance(claims, (list, tuple)):
        return []
    ids = []
    for claim in claims:
        if not isinstance(claim, dict) or not _identifier(claim.get("id")):
            return []
        ids.append(claim["id"])
    return ids


def plan(
    case,
    cards,
    *,
    fields,
    checkers,
    tools,
    leaders,
    case_tokens,
    max_agents=MAX_AGENTS,
    max_children=MAX_CHILDREN,
    max_packages=MAX_PACKAGES,
):
    """Assign one claim per specialist and price the work, or refuse.

    `cards` are proposed specialist cards validated through specialist_cards.validate_card with the caller's catalogues: this function
    grants nothing. Each card takes exactly one claim, a claim is assigned once, and a second card for the same claim is refused rather
    than queued. The order is deterministic (field, then card id), so the same inputs always give the same plan.
    """
    if not isinstance(case, dict) or not _identifier(case.get("id")):
        return _fail("bad_case")
    if not _whole(case_tokens) or case_tokens == 0:
        return _fail("bad_budget")
    if not _whole(max_agents) or not _whole(max_children) or not _whole(max_packages):
        return _fail("bad_limit")
    claims = _claim_ids(case)
    if not claims:
        return _fail("bad_claims")
    wanted = case.get("fields", fields)
    if not isinstance(wanted, (list, tuple, set, frozenset)):
        return _fail("bad_field")
    wanted = list(wanted)
    if not wanted or any(field not in fields for field in wanted):
        return _fail("bad_field")
    if not isinstance(cards, (list, tuple)):
        return _fail("bad_cards")

    accepted = []
    for record in cards:
        card = specialist_cards.validate_card(
            record,
            fields=fields,
            checkers=checkers,
            tools=tools,
            leaders=leaders,
            max_tokens=case_tokens,
        )
        if card is None:
            return _fail("bad_card")
        accepted.append(card)
    accepted.sort(key=lambda card: (card.field, card.card_id))
    if len(accepted) > max_agents:
        return _fail("too_many_agents", limit=max_agents, asked=len(accepted))
    if len(accepted) > max_packages:
        return _fail("too_many_packages", limit=max_packages, asked=len(accepted))

    per_field = {}
    assignments, taken = [], set()
    for index, card in enumerate(accepted):
        claim = claims[index % len(claims)]
        if claim in taken:
            return _fail("duplicate_claim", claim=claim, card=card.card_id)
        taken.add(claim)
        per_field[card.field] = per_field.get(card.field, 0) + 1
        if per_field[card.field] > max_children:
            return _fail("too_many_children", field=card.field, limit=max_children)
        assignments.append(
            {
                "package": f"{card.field}-{per_field[card.field]:02d}",
                "claim": claim,
                "field": card.field,
                "leader": card.leader_id,
                "specialist": card.card_id,
                "depth": 2,
                "inputs": [],
                "tokens": card.token_cap,
                "must_cite": card.must_cite,
            }
        )

    asked = sum(item["tokens"] for item in assignments)
    if asked > case_tokens:
        return _fail("over_budget", case_tokens=case_tokens, asked=asked)

    by_role = tokens.allocate(case_tokens, tokens.DEFAULT_SHARES)
    by_field = tokens.allocate(
        case_tokens, {field: per_field[field] for field in sorted(per_field)}
    )
    role_asked = {}
    for item in assignments:
        role = FIELD_ROLE.get(item["field"])
        if role is None or role not in by_role:
            return _fail("bad_field", field=item["field"])
        if by_field.get(item["field"], 0) < item["tokens"]:
            return _fail(
                "field_over_budget",
                field=item["field"],
                share=by_field.get(item["field"], 0),
                asked=item["tokens"],
            )
        role_asked[role] = role_asked.get(role, 0) + item["tokens"]
    for role in sorted(role_asked):
        if role_asked[role] > by_role.get(role, 0):
            return _fail(
                "role_over_budget",
                role=role,
                share=by_role.get(role, 0),
                asked=role_asked[role],
            )

    return {
        "ok": True,
        "plan": {
            "case": case["id"],
            "depth_limit": MAX_DEPTH,
            "case_tokens": case_tokens,
            "by_role": by_role,
            "by_field": by_field,
            "assignments": assignments,
        },
    }


def next_step(plan, records, chain):
    """The next package to spawn, or done, or a refusal.

    `records` are what prooflog.read returned for the case and `chain` what prooflog.verify returned. A log whose chain does not verify
    is refused before anything is read out of it: a plan must not be driven by records that may have been changed.
    """
    if not isinstance(plan, dict) or not isinstance(plan.get("assignments"), list):
        return _fail("bad_plan")
    if not isinstance(chain, dict) or not chain.get("ok"):
        return _fail("chain", chain=chain if isinstance(chain, dict) else None)
    if not isinstance(records, list):
        return _fail("bad_records")

    spawned, refused, finished = set(), set(), set()
    for record in records:
        if not isinstance(record, dict):
            return _fail("bad_records")
        payload = (
            record.get("payload") if isinstance(record.get("payload"), dict) else {}
        )
        package = payload.get("package")
        if not isinstance(package, str):
            continue
        if record.get("kind") == "spawn":
            spawned.add(package)
        elif record.get("kind") == "refusal":
            refused.add(package)
        elif record.get("kind") in ("check", "message"):
            finished.add(package)

    for item in plan["assignments"]:
        if item["package"] in refused:
            return _fail("refused_step", package=item["package"])
        if item["package"] not in spawned:
            return {"ok": True, "step": dict(item), "spawned": sorted(spawned)}
    open_packages = [
        item["package"]
        for item in plan["assignments"]
        if item["package"] not in finished
    ]
    if open_packages:
        return {"ok": True, "waiting": open_packages, "spawned": sorted(spawned)}
    return {"ok": True, "done": True, "spawned": sorted(spawned)}


def budget(plan, records):
    """The case budget after the records already written, using tokens.Budget and tokens.allocate.

    Reserved tokens are rebuilt from the spawn records and settled tokens from the records that carry usage, so this never invents a
    ceiling of its own. When the budget is gone the answer is "cannot decide" (tokens.stop_result), not a plan made with what is left.
    """
    if not isinstance(plan, dict) or not _whole(plan.get("case_tokens")):
        return _fail("bad_plan")
    if not isinstance(records, list):
        return _fail("bad_records")
    try:
        book = tokens.Budget(plan["case_tokens"], role_caps=plan.get("by_role"))
    except ValueError:
        return _fail("bad_plan")

    for record in records:
        if not isinstance(record, dict):
            return _fail("bad_records")
        payload = (
            record.get("payload") if isinstance(record.get("payload"), dict) else {}
        )
        used = record.get("tokens")
        if record.get("kind") != "spawn" or not _whole(used) or used == 0:
            continue
        role = FIELD_ROLE.get(payload.get("field"))
        agent = record.get("agent") if isinstance(record.get("agent"), str) else ""
        if role is None or not agent:
            continue
        reserved = book.reserve(agent, role, used)
        if reserved["ok"]:
            book.settle(reserved["reservation"], used, 0)

    stop = tokens.stop_result(book)
    out = {"ok": True, "budget": book.snapshot()}
    if stop is not None:
        out["stop"] = stop
    return out
