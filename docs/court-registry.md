# AI court registry and team plan: the team comes from data, not from code

Status: **library only, nothing calls it yet** (issue #2085, part of the nth agentic system, issue #2079, see ai-court.md). This page describes `core/court/registry.py`. It is plain code: no model, no network, no database. The code contains **no list of subjects, roles of people or models**. What kinds of experts exist is written in a registry, which is data reviewed in a pull request. Adding a new kind of expert means adding a template to the registry, never new code. A test fails if a subject or model name appears in the source.

## What it does

`plan(case, registry)` proposes one team for one case: which specialists work on which claim, under which leader, at what cost, and how far each result may go. It helps an operator see and approve a team before the run; it does not run anything, does not call a model, and does not decide whether a claim is true.

## The registry

A registry is a dictionary with `version` (1), `templates`, `checkers`, and optionally `packs`, `generic` and `limits`.

- `checkers`: each checker id with its `level`: `A` (a calculation that is checked in code), `B` (based on sources, not independently checked) or `C` (needs data the case does not have).
- `packs`: a pack id and the list of checker ids it holds.
- `templates`: each template id with `name`, `role` (`leader`, `specialist` or `worker`), `fields` (the fields it covers; a leader leads the fields it lists), optional `tags`, `evidence_types`, `checkers` and `packs`, `accept` (the checker that accepts its work, one of its checkers or pack members), `expected` (what it must hand back), `token_cap`, `level` and an optional `model_profile` (only a name, never interpreted here).
- `generic`: the id of the template used for a claim nobody planned for (a field researcher).
- `limits`: the control rod limits (core/court/rods.py, see court-rods.md) and `per_claim` (1 to 3 different templates per claim, default 1).

Template, field, tag and checker ids are lower-case letters, digits, hyphens, underscores or dots. Template and pack ids are at most 24 characters, the other ids at most 32. There are at most 200 templates, 200 checkers, 50 packs and 50 items in any list. A registry that does not fit gives `bad_registry` and the `where` of the first problem. `validate_registry(registry)` returns the registry in a normal form: each template's checkers include its packs, and its level is the worst of its own level and the levels of all its checkers. Here is a small registry made of invented subjects:

```json
{
  "version": 1,
  "checkers": {"count_check": {"level": "A"}, "source_check": {"level": "B"}},
  "generic": "field-researcher",
  "templates": {
    "spore-reader": {"name": "Spore reader", "role": "specialist", "fields": ["xenobotany"], "tags": ["spores"], "evidence_types": ["photo"],
                     "checkers": ["count_check"], "accept": "count_check", "expected": "a spore count with its source", "token_cap": 3000, "level": "A"},
    "lead-xeno": {"name": "Xenobotany leader", "role": "leader", "fields": ["xenobotany"], "checkers": ["source_check"], "accept": "source_check",
                  "expected": "a joined result", "token_cap": 1000, "level": "A"},
    "field-researcher": {"name": "Field researcher", "role": "specialist", "fields": ["general"], "checkers": ["source_check"], "accept": "source_check",
                         "expected": "cited sources only", "token_cap": 2500, "level": "A"}
  }
}
```

## The case

A case is `id`, `tokens` (the budget, 1 to 1000000000) and `claims` (1 to 20). A claim has an `id` (letters, digits, hyphens and underscores, at most 24, no dot), a `question` (at most 1900 characters), and optional `fields`, `tags`, `evidence_types` and `inputs` (evidence ids). Claims are taken in id order, so the same inputs always give the same plan. A bad case gives `bad_case`, `bad_budget`, `bad_claims` or `too_many_claims`.

## How a team is chosen

1. **Match.** A template fits a claim when it shares at least one field with the claim and, if both list evidence types, shares one of those too. Leaders are never chosen as specialists. The score of a fit is 10000 for each shared field, 100 for each shared evidence type and 1 for each shared tag. At most the four best fits are looked at per claim.
2. **Generic.** A claim with no fit goes to the `generic` template, and its level is never above `B`. Without a `generic` template the plan is refused with `no_generic`: it never guesses.
3. **Exact choice.** The plan covers every claim with `per_claim` different templates so that the total score is the highest that fits the token budget, and then the tokens are the fewest, then the earlier template name wins. A leader's tokens count once however many specialists it holds. This is solved exactly by a search that cuts branches that cannot win; if the case is too big for the search limit (200000 steps) the answer is `too_complex`, not a guess. If nothing fits the budget the answer is `over_budget` with the least that would be needed.
4. **No overlap.** No two agents own the same claim and the same template, and every agent has its own name and package, so work cannot overlap.
5. **Leaders.** Each specialist whose field has a leader template is placed under that leader (the earlier id when two lead the same field) in the leader's package; the others report to the orchestrator.
6. **The control rods.** Every planned agent is replayed, in start order, through `rods.admit_spawn`. If the rods would refuse one, the plan is refused with `rods_refused`, the agent and the rods' codes. Time and spawn rate are run-time rules and are not part of the replay; every other rod is.

## plan

`plan(case, registry)` answers `{"ok": True, "plan": {...}}`. The plan has the case id, `case_tokens`, `planned_tokens`, `agents` (leaders first, then specialists by claim and template), `claims` (the agents of each claim), `unmatched` (claims that went to the generic template) and a `digest` (SHA-256 of the plan, for the proof log). Each agent has the fields of a control rods request (`agent`, `parent`, `template`, `package`, `question`, `inputs`, `expected`, `accept`, `tokens`) and also its `claims`, `role`, `level`, `ceiling`, `generic`, `model_profile` and `reason` (the shared fields, evidence types and tags, and the score). The question of a specialist starts with its claim id in square brackets. The `ceiling` is the highest word a result may use: nothing for level `A`, `likely` for `B` and `cannot decide` for `C`, as in specialist_cards.py.

## spawn_request

`spawn_request(agent)` gives the control rods request of one planned agent, or `None` if the argument is not an agent of a plan.

## What it does not do

It does not start agents, check evidence, call a model or choose a model: a `model_profile` is only carried along. It cannot tell whether the templates in a registry are good: a registry is reviewed by people, and a plan is a proposal that a person can read, change and approve before a run. The defaults of the limits are chosen by the maintainers (issue #1842). Nothing here claims that a team plan makes a case result correct.
