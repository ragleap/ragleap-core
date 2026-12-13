"""Consolidation (design: issue #1766): groups of old entries become one summary entry, under hard cost caps.

The summarizer is always a plain Python function (no provider is ever called). The rules under test: nothing
changes unless the caller asks (dry run by default), a group never mixes scopes or trust levels, trust never goes
up, the cost cap is counted before the call, one transaction per group, and a wrong scope gets the same error as an
unknown id."""
import os
from datetime import timedelta

import pytest
from ragleap_security import Scope

from ragleap_memory import (ConsolidateResult, InvalidEntryError, NotFoundError, QuotaExceededError, SQLiteStore,
                            ShardedStore, SummarizerError)

A = Scope("acme")
ALICE = Scope("acme", "alice")
BOB = Scope("acme", "bob")
G = Scope("globex")


# ---------------------------------------------------------------- helpers
def txt(i, size=30):
    """30 bytes = 10 estimated tokens (one token per 3 bytes)."""
    return ("e%03d" % i).ljust(size, "x")


def fill(store, scope, n, *, kind="episode", trust="model", importance=0.5, start=0, size=30):
    return [store.add(scope, txt(start + i, size), kind=kind, trust=trust, importance=importance).id for i in range(n)]


class Spy:
    """A summarizer that records every list of texts it is given."""
    def __init__(self, out="short summary"):
        self.out, self.calls = out, []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return self.out


def run(store, scope=A, spy=None, **kw):
    spy = spy or Spy()
    kw.setdefault("dry_run", False)
    return store.consolidate(scope, spy, **kw), spy


def old(clock, days=40):
    clock.advance(days=days)


def entries(store, scope):
    return {e["id"]: e for e in store.export(scope)}


@pytest.fixture
def st(clock):
    s = SQLiteStore(clock=clock)
    yield s
    s.close()


# ---------------------------------------------------------------- dry run is the default; nothing changes unless asked
def test_a_call_with_no_options_is_a_dry_run_and_changes_nothing(st, clock):
    ids = fill(st, A, 6)
    old(clock)
    before = entries(st, A)
    r = st.consolidate(A)
    assert isinstance(r, ConsolidateResult) and r.dry_run is True and r.written == 0
    assert (r.groups, r.consumed, r.tokens_sent, r.calls, r.remaining) == (1, 6, 60, 1, 0)
    assert entries(st, A) == before and st.usage(A)["consolidate_calls"] == 0 and len(ids) == 6


def test_a_summarizer_is_not_called_unless_dry_run_is_turned_off(st, clock):
    fill(st, A, 6)
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy)
    assert r.dry_run is True and spy.calls == [] and len(entries(st, A)) == 6
    r = st.consolidate(A, spy, dry_run=True)
    assert spy.calls == [] and len(entries(st, A)) == 6


def test_a_real_run_needs_a_summarizer(st, clock):
    fill(st, A, 6)
    old(clock)
    with pytest.raises(InvalidEntryError, match="needs a summarizer"):
        st.consolidate(A, dry_run=False)


def test_a_dry_run_changes_no_counter_and_writes_no_audit_event(clock, tmp_path):
    from ragleap_security import AuditLog
    log = AuditLog(str(tmp_path / "audit.jsonl"))
    s = SQLiteStore(clock=clock, audit=log, consolidate_quota_tokens=1000)
    fill(s, A, 6)
    old(clock)
    n_events = len(open(tmp_path / "audit.jsonl").read().splitlines())
    r = s.consolidate(A, Spy())
    assert r.groups == 1 and s.usage(A)["consolidated_tokens"] == 0
    assert len(open(tmp_path / "audit.jsonl").read().splitlines()) == n_events
    s.close()


def test_the_dry_run_reports_the_guaranteed_saving(st, clock):
    fill(st, A, 6)                                   # 60 tokens; the summary may have at most 30
    old(clock)
    assert st.consolidate(A, max_ratio=0.5).tokens_saved == 30
    assert st.consolidate(A, max_ratio=0.9).tokens_saved == 60 - 54


# ---------------------------------------------------------------- the arguments are checked
BAD = {
    "dry_run": [None, 1, "yes"],
    "older_than": [None, 30, timedelta(0), timedelta(days=-1), timedelta(days=36501)],
    "kinds": ["episode", [], ["episode", "episode"], ["nope"], None, 5, [1]],
    "min_group": [1, 51, True, "5", 2.5],
    "max_group": [1, 51, True, "5"],
    "max_group_tokens": [0, 100001, True],
    "max_groups": [0, 101, True],
    "sources": ["keep", "", None, "Retire"],
    "max_ratio": [0.04, 0.91, True, "0.5", None, 1],
}


@pytest.mark.parametrize("name,bad", [(n, b) for n, vals in sorted(BAD.items()) for b in vals])
def test_bad_arguments_are_refused(st, clock, name, bad):
    fill(st, A, 6)
    old(clock)
    with pytest.raises(InvalidEntryError):
        st.consolidate(A, Spy(), **{name: bad})


def test_a_summarizer_that_is_not_callable_and_a_group_range_that_is_backwards_are_refused(st):
    with pytest.raises(InvalidEntryError, match="callable"):
        st.consolidate(A, "summarize")
    with pytest.raises(InvalidEntryError, match="max_group"):
        st.consolidate(A, min_group=10, max_group=5)


def test_the_edges_of_the_allowed_ranges_are_accepted(st, clock):
    fill(st, A, 6)
    old(clock)
    for kw in ({"min_group": 2}, {"min_group": 50, "max_group": 50}, {"max_ratio": 0.05}, {"max_ratio": 0.9},
               {"max_group_tokens": 1}, {"max_group_tokens": 100000}, {"max_groups": 1}, {"max_groups": 100},
               {"older_than": timedelta(seconds=1)}, {"older_than": timedelta(days=36500)}, {"kinds": ["episode", "fact", "summary"]}):
        st.consolidate(A, Spy(), **kw)


@pytest.mark.parametrize("bad", [0, -1, True, "5", 1.5])
def test_a_bad_consolidation_quota_is_refused(bad):
    with pytest.raises(InvalidEntryError, match="consolidate_quota_tokens"):
        SQLiteStore(consolidate_quota_tokens=bad)


# ---------------------------------------------------------------- which entries are eligible
def test_only_entries_older_than_older_than_are_eligible_and_the_boundary_is_exact(st, clock):
    fill(st, A, 5)
    clock.advance(days=30)
    r = st.consolidate(A, older_than=timedelta(days=30))
    assert r.groups == 0                             # exactly 30 days old is not older than 30 days
    clock.advance(seconds=1)
    assert st.consolidate(A, older_than=timedelta(days=30)).groups == 1


def test_only_the_chosen_kinds_are_eligible(st, clock):
    fill(st, A, 5, kind="fact", start=0)
    fill(st, A, 5, kind="episode", start=10)
    fill(st, A, 5, kind="summary", start=20)
    old(clock)
    spy = Spy()
    run(st, spy=spy)
    assert len(spy.calls) == 1 and all(t.startswith("e01") for t in spy.calls[0])      # only the episodes
    spy2 = Spy()
    run(st, spy=spy2, kinds=["fact"])
    assert len(spy2.calls) == 1 and all(t.startswith("e00") for t in spy2.calls[0])
    spy3 = Spy()
    run(st, spy=spy3, kinds=["summary"])
    assert len(spy3.calls) == 1 and all(t.startswith("e02") for t in spy3.calls[0])


def test_superseded_entries_are_not_given_to_the_summarizer_and_keep_their_replacement(st, clock):
    ids = fill(st, A, 5)
    new = st.supersede(A, ids[0], txt(99), kind="episode", trust="model")
    old(clock)
    r, spy = run(st)
    assert r.groups == 1 and r.consumed == 5 and len(spy.calls[0]) == 5
    assert txt(0) not in spy.calls[0] and txt(99) in spy.calls[0]
    assert entries(st, A)[ids[0]]["superseded_by"] == new.id            # still points at its replacement, not at the summary


def test_expired_entries_are_not_eligible(st, clock):
    for i in range(5):
        st.add(A, txt(i), kind="episode", trust="model", expires_at=clock.now + timedelta(days=35))
    old(clock)                                        # 40 days later: all five have expired
    r, spy = run(st)
    assert r.groups == 0 and spy.calls == [] and r.remaining == 0


def test_a_group_needs_min_group_entries(st, clock):
    fill(st, A, 4)
    old(clock)
    assert st.consolidate(A).groups == 0
    fill(st, A, 1, start=50)
    old(clock)
    assert st.consolidate(A).groups == 1
    assert st.consolidate(A, min_group=6).groups == 0


def test_groups_are_cut_by_max_group_and_a_short_leftover_stays(st, clock):
    fill(st, A, 13)
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy, dry_run=False, min_group=3, max_group=5, max_groups=10)
    assert [len(c) for c in spy.calls] == [5, 5, 3] and r.groups == 3 and r.consumed == 13 and r.remaining == 0
    fill(st, A, 12, start=100)
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy, dry_run=False, min_group=3, max_group=5)
    assert [len(c) for c in spy.calls] == [5, 5] and r.consumed == 10 and r.remaining == 2    # 2 is shorter than min_group


def test_groups_are_cut_by_max_group_tokens_and_the_boundary_is_exact(st, clock):
    fill(st, A, 9)                                    # 10 tokens each
    old(clock)
    spy = Spy()
    st.consolidate(A, spy, dry_run=False, min_group=2, max_group=50, max_group_tokens=30)
    assert [len(c) for c in spy.calls] == [3, 3, 3]
    st2 = SQLiteStore(clock=clock)
    fill(st2, A, 4, start=200)
    old(clock)
    spy = Spy()
    st2.consolidate(A, spy, dry_run=False, min_group=2, max_group=50, max_group_tokens=39)
    assert [len(c) for c in spy.calls] == [3] or spy.calls == []        # 3 x 10 = 30 fits, the 4th would make 40
    st2.close()


def test_an_entry_bigger_than_max_group_tokens_is_left_out_and_counted(st, clock):
    fill(st, A, 5)
    st.add(A, "b" * 300, kind="episode", trust="model")               # 100 tokens
    old(clock)
    r, spy = run(st, max_group_tokens=60)
    assert r.skipped == {"entry_too_big": 1} and r.groups == 1 and r.consumed == 5 and r.remaining == 1
    assert all(not t.startswith("b") for t in spy.calls[0])


def test_the_oldest_entries_are_summarized_first_and_max_groups_limits_a_call(st, clock):
    fill(st, A, 5, start=0)
    clock.advance(days=1)
    fill(st, A, 5, start=10)
    clock.advance(days=1)
    fill(st, A, 5, start=20)
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy, dry_run=False, max_groups=2, max_group=5)
    assert r.groups == 2 and r.remaining == 5 and len(spy.calls) == 2
    assert spy.calls[0][0].startswith("e000") and spy.calls[1][0].startswith("e010")
    assert st.consolidate(A, Spy(), dry_run=False, max_group=5).groups == 1


# ---------------------------------------------------------------- scopes and trust: nothing mixes
def test_a_group_never_mixes_scopes_and_the_summary_takes_the_exact_scope_of_its_sources(st, clock):
    fill(st, ALICE, 5, start=0)
    fill(st, BOB, 5, start=100)
    old(clock)
    spy = Spy("alice or bob")
    r = st.consolidate(A, spy, dry_run=False)                          # tenant-wide scope
    assert r.groups == 2 and len(spy.calls) == 2
    for call in spy.calls:
        assert len({t[:2] for t in call}) == 1                         # "e0" for alice, "e1" for bob; never both
    kinds = {t[:3] for c in spy.calls for t in c}
    assert kinds == {"e00", "e10"}
    summaries = [e for e in st.export(A) if e["kind"] == "summary"]
    assert sorted(e["scope"] for e in summaries) == ["tenant=acme/subject=alice", "tenant=acme/subject=bob"]
    assert [e["scope"] for e in st.export(ALICE) if e["kind"] == "summary"] == ["tenant=acme/subject=alice"]
    assert [e["scope"] for e in st.export(BOB) if e["kind"] == "summary"] == ["tenant=acme/subject=bob"]


def test_a_narrower_scope_cannot_consolidate_what_it_cannot_see(st, clock):
    fill(st, A, 6, start=0)                                           # tenant-wide entries: no subject
    fill(st, BOB, 6, start=100)
    old(clock)
    spy = Spy()
    r = st.consolidate(ALICE, spy, dry_run=False)
    assert r.groups == 0 and spy.calls == [] and r.remaining == 0
    r = st.consolidate(BOB, spy, dry_run=False)
    assert r.groups == 1 and all(t.startswith("e1") for t in spy.calls[0])


def test_another_tenants_text_is_never_given_to_the_summarizer(st, clock):
    fill(st, A, 5, start=0)
    fill(st, G, 5, start=500)
    old(clock)
    spy = Spy()
    st.consolidate(A, spy, dry_run=False)
    assert len(spy.calls) == 1 and all(t.startswith("e00") for t in spy.calls[0])
    assert len(entries(st, G)) == 5 and not [e for e in st.export(G) if e["kind"] == "summary"]
    spy2 = Spy()
    st.consolidate(G, spy2, dry_run=False)
    assert len(spy2.calls) == 1 and all(t.startswith("e50") for t in spy2.calls[0])


def test_a_group_never_mixes_trust_levels(st, clock):
    fill(st, A, 5, trust="owner", start=0)
    fill(st, A, 5, trust="model", start=100)
    fill(st, A, 5, trust="untrusted", start=200)
    old(clock)
    r, spy = run(st)
    assert r.groups == 3
    for call in spy.calls:
        assert len({t[:2] for t in call}) == 1


def test_trust_can_only_go_down_and_never_above_model(st, clock):
    fill(st, A, 5, trust="owner", start=0)
    fill(st, A, 5, trust="model", start=100)
    fill(st, A, 5, trust="untrusted", start=200)
    old(clock)
    run(st)
    by_first = {}
    for e in st.export(A):
        if e["kind"] == "summary":
            src = st.export(A)
            by_first[e["trust"]] = by_first.get(e["trust"], 0) + 1
    assert by_first == {"model": 2, "untrusted": 1}                   # the owner group is now "model"; nothing is "owner"
    assert not [e for e in st.export(A) if e["kind"] == "summary" and e["trust"] == "owner"]


def test_a_min_trust_filter_still_excludes_a_summary_of_untrusted_entries(st, clock):
    fill(st, A, 5, trust="untrusted")
    old(clock)
    run(st, spy=Spy("zzsummary of things"))
    assert st.search(A, "zzsummary") and st.search(A, "zzsummary")[0].entry.trust == "untrusted"
    assert st.search(A, "zzsummary", min_trust="model") == [] and st.search(A, "zzsummary", min_trust="owner") == []


# ---------------------------------------------------------------- the cost cap is counted before the call
def test_the_daily_cap_is_counted_before_the_summarizer_is_called(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=1000)
    fill(s, A, 5)
    old(clock)
    seen = {}

    def summarizer(texts):
        seen["during"] = s.usage(A)
        return "short"
    s.consolidate(A, summarizer, dry_run=False)
    assert seen["during"]["consolidated_tokens"] == 50 and seen["during"]["consolidate_calls"] == 1
    assert s.usage(A)["consolidated_tokens"] == 50 and s.usage(A)["consolidate_calls"] == 1
    s.close()


def test_a_failing_summarizer_stays_counted_and_changes_nothing(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=1000)
    fill(s, A, 5)
    old(clock)
    before = entries(s, A)

    def boom(texts):
        raise RuntimeError("provider down, texts were " + texts[0])
    with pytest.raises(SummarizerError) as e:
        s.consolidate(A, boom, dry_run=False)
    assert "provider down" not in str(e.value) and "e000" not in str(e.value)
    assert entries(s, A) == before and s.usage(A)["consolidated_tokens"] == 50 and s.usage(A)["consolidate_calls"] == 1
    s.close()


def test_the_run_stops_at_the_cap_and_the_boundary_is_exact(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=100)
    fill(s, A, 15)                                    # three groups of 5 x 10 tokens = 50 each
    old(clock)
    spy = Spy()
    r = s.consolidate(A, spy, dry_run=False, max_group=5)
    assert r.groups == 3 and r.written == 2 and r.skipped == {"cap": 1} and r.tokens_sent == 100 and r.remaining == 5
    assert s.usage(A)["consolidated_tokens"] == 100 and len(spy.calls) == 2      # exactly at the cap is allowed
    s.close()
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=99)
    fill(s, A, 10)
    old(clock)
    spy = Spy()
    r = s.consolidate(A, spy, dry_run=False, max_group=5)
    assert r.written == 1 and r.skipped == {"cap": 1} and len(spy.calls) == 1    # 50 + 50 = 100 > 99
    s.close()


def test_the_cap_is_per_tenant_and_per_utc_day(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=50)
    fill(s, A, 5)
    fill(s, G, 5)
    old(clock)
    assert s.consolidate(A, Spy(), dry_run=False).written == 1
    assert s.consolidate(G, Spy(), dry_run=False).written == 1        # another tenant has its own cap
    fill(s, A, 5, start=300)
    old(clock)                                        # the next day
    assert s.consolidate(A, Spy(), dry_run=False).written == 1
    fill(s, A, 5, start=400)
    old(clock, 0)
    clock.advance(days=40)
    spy = Spy()
    assert s.consolidate(A, spy, dry_run=False).written == 1
    s.close()


def test_a_dry_run_respects_the_cap_and_reports_it(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=60)
    fill(s, A, 10)
    old(clock)
    r = s.consolidate(A, max_group=5)
    assert r.groups == 1 and r.tokens_sent == 50 and r.skipped == {"cap": 1}
    s.close()


def test_without_a_cap_nothing_is_limited_and_usage_shows_the_counters(st, clock):
    fill(st, A, 10)
    old(clock)
    st.consolidate(A, Spy(), dry_run=False, max_group=5)
    u = st.usage(A)
    assert u["consolidated_tokens"] == 100 and u["consolidate_calls"] == 2


# ---------------------------------------------------------------- the summary is checked before anything is written
def test_a_summary_must_be_small_enough_and_the_boundary_is_exact(st, clock):
    fill(st, A, 5)                                    # 50 tokens: at most 25 allowed (75 bytes)
    old(clock)
    r, _ = run(st, spy=Spy("s" * 75))
    assert r.written == 1 and r.skipped == {}
    fill(st, A, 5, start=50)
    old(clock)
    r, _ = run(st, spy=Spy("s" * 76))
    assert r.written == 0 and r.skipped == {"not_smaller": 1} and r.consumed == 0 and r.remaining == 5


def test_a_summary_longer_than_the_entry_limit_is_skipped(clock):
    s = SQLiteStore(clock=clock, max_text_bytes=100)
    fill(s, A, 5, size=90)                            # 150 tokens: the ratio allows 75 tokens, the entry limit allows 100 bytes
    old(clock)
    r = s.consolidate(A, Spy("s" * 101), dry_run=False)
    assert r.skipped == {"too_big": 1} and r.written == 0
    r = s.consolidate(A, Spy("s" * 100), dry_run=False)
    assert r.written == 1
    s.close()


@pytest.mark.parametrize("out", [None, 5, "", "   \n", b"bytes", ["a"]])
def test_an_unusable_summarizer_result_raises_and_changes_nothing(st, clock, out):
    fill(st, A, 5)
    old(clock)
    before = entries(st, A)
    with pytest.raises(SummarizerError, match="unusable"):
        st.consolidate(A, lambda texts: out, dry_run=False)
    assert entries(st, A) == before


def test_groups_finished_before_a_failure_stay_committed_and_the_failing_group_changes_nothing(st, clock):
    fill(st, A, 10)
    old(clock)
    calls = []

    def second_fails(texts):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("x")
        return "short"
    with pytest.raises(SummarizerError):
        st.consolidate(A, second_fails, dry_run=False, max_group=5)
    e = st.export(A)
    assert sum(1 for x in e if x["kind"] == "summary") == 1
    assert sum(1 for x in e if x["kind"] == "episode" and x["superseded_by"] is None) == 5


def test_the_summarizer_gets_a_copy_it_cannot_use_to_change_the_group(st, clock):
    fill(st, A, 5)
    old(clock)

    def greedy(texts):
        texts.clear()
        return "short"
    r = st.consolidate(A, greedy, dry_run=False)
    assert r.written == 1 and r.consumed == 5


# ---------------------------------------------------------------- retire: reversible, and it does not free space
def hits(store, scope, i, **kw):
    return [h.entry.id for h in store.search(scope, txt(i), **kw)]


def test_retire_hides_the_sources_keeps_them_and_links_them_to_the_summary(st, clock):
    ids = fill(st, A, 5, importance=0.3)
    st.add(A, "other note", kind="fact", trust="owner")
    old(clock)
    assert hits(st, A, 0) == [ids[0]]
    r, spy = run(st, spy=Spy("the gist"))
    assert r.written == 1 and r.consumed == 5
    assert hits(st, A, 0) == [] and hits(st, A, 0, include_superseded=True) == [ids[0]]
    e = entries(st, A)
    summary = next(x for x in e.values() if x["kind"] == "summary")
    assert summary["source"] == "consolidation" and summary["text"] == "the gist" and summary["trust"] == "model"
    assert summary["derived_from"] == ids and summary["superseded_by"] is None and summary["expires_at"] is None
    assert summary["metadata"] == {"sources": 5, "mode": "retire"} and summary["importance"] == 0.3
    assert all(e[i]["superseded_by"] == summary["id"] for i in ids)
    assert st.search(A, "gist")[0].entry.id == summary["id"]


def test_the_summary_takes_the_highest_importance_of_its_sources(st, clock):
    for i, imp in enumerate((0.1, 0.9, 0.2, 0.3, 0.4)):
        st.add(A, txt(i), kind="episode", trust="model", importance=imp)
    old(clock)
    run(st)
    assert next(x for x in st.export(A) if x["kind"] == "summary")["importance"] == 0.9


def test_retire_keeps_counting_towards_the_quota_and_adds_the_summary(clock):
    s = SQLiteStore(clock=clock)
    fill(s, A, 5)
    old(clock)
    before = s.usage(A)
    s.consolidate(A, Spy("gist"), dry_run=False)
    after = s.usage(A)
    assert after["entries"] == before["entries"] + 1 and after["stored_tokens"] == before["stored_tokens"] + 2
    s.close()


def test_a_summary_that_does_not_fit_the_quota_is_skipped_and_nothing_changes(clock):
    s = SQLiteStore(clock=clock, quota_entries=5)
    fill(s, A, 5)
    old(clock)
    before = entries(s, A)
    r = s.consolidate(A, Spy("gist"), dry_run=False)
    assert r.written == 0 and r.consumed == 0 and r.skipped == {"quota": 1} and r.remaining == 5
    assert entries(s, A) == before
    s.close()


# ---------------------------------------------------------------- delete: frees space, not reversible
def test_delete_removes_the_sources_and_frees_the_quota(clock):
    s = SQLiteStore(clock=clock, quota_entries=5)
    ids = fill(s, A, 5)
    old(clock)
    r = s.consolidate(A, Spy("gist"), dry_run=False, sources="delete")
    assert r.written == 1 and r.consumed == 5 and r.skipped == {}
    e = entries(s, A)
    assert len(e) == 1 and next(iter(e.values()))["derived_from"] == ids and next(iter(e.values()))["metadata"]["mode"] == "delete"
    assert s.usage(A)["entries"] == 1 and hits(s, A, 0, include_superseded=True) == []
    s.close()


def test_deleted_text_is_gone_from_the_file_after_compact(clock, tmp_path):
    path = str(tmp_path / "m.db")
    s = SQLiteStore(path, clock=clock)
    for i in range(5):
        s.add(A, ("UNIQUE-MARKER-%d " % i) + "x" * 20, kind="episode", trust="model")
    s.compact()

    def raw():
        data = b""
        for suffix in ("", "-wal"):
            if os.path.exists(path + suffix):
                data += open(path + suffix, "rb").read()
        return data
    assert b"UNIQUE-MARKER-3" in raw()                           # the check is meaningful: the text is in the file
    old(clock)
    s.consolidate(A, Spy("gist"), dry_run=False, sources="delete")
    s.compact()
    assert b"UNIQUE-MARKER" not in raw()
    s.close()


# ---------------------------------------------------------------- one transaction per group, with a re-check
def test_a_source_deleted_by_the_summarizer_itself_skips_the_group(st, clock):
    ids = fill(st, A, 5)
    old(clock)

    def meddling(texts):
        st.forget(A, [ids[0]])
        return "short"
    r = st.consolidate(A, meddling, dry_run=False)
    assert r.written == 0 and r.consumed == 0 and r.skipped == {"changed": 1}
    e = entries(st, A)
    assert len(e) == 4 and all(x["superseded_by"] is None for x in e.values())
    assert st.usage(A)["consolidate_calls"] == 1                      # the call happened and stays counted


def test_a_source_superseded_by_the_summarizer_itself_skips_the_group(st, clock):
    ids = fill(st, A, 5)
    old(clock)

    def meddling(texts):
        st.supersede(A, ids[1], "a replacement", kind="episode", trust="model")
        return "short"
    r = st.consolidate(A, meddling, dry_run=False)
    assert r.skipped == {"changed": 1} and r.written == 0
    assert not [x for x in st.export(A) if x["kind"] == "summary"]


def test_a_failing_audit_write_rolls_the_whole_group_back(clock):
    class BadAudit:
        def append(self, event, data, scope):
            if event == "memory.consolidate":
                raise OSError("disk full")
    s = SQLiteStore(clock=clock, audit=BadAudit())
    fill(s, A, 5)
    old(clock)
    before = entries(s, A)
    with pytest.raises(OSError):
        s.consolidate(A, Spy(), dry_run=False)
    assert entries(s, A) == before
    s.close()


def test_a_failing_audit_write_also_rolls_back_a_delete(clock):
    class BadAudit:
        def append(self, event, data, scope):
            if event == "memory.consolidate":
                raise OSError("disk full")
    s = SQLiteStore(clock=clock, audit=BadAudit())
    fill(s, A, 5)
    old(clock)
    before = entries(s, A)
    with pytest.raises(OSError):
        s.consolidate(A, Spy(), dry_run=False, sources="delete")
    assert entries(s, A) == before
    s.close()


def test_a_second_run_finds_nothing_to_do(st, clock):
    fill(st, A, 5)
    old(clock)
    assert run(st)[0].written == 1
    again, spy = run(st)
    assert again.groups == 0 and again.remaining == 0 and spy.calls == []


def test_summaries_can_be_consolidated_again_only_when_asked(st, clock):
    for batch in range(5):
        fill(st, A, 5, start=batch * 10)
        old(clock, 1)
    old(clock)
    r, spy = run(st, max_group=5)
    assert r.written == 5
    old(clock)                                        # the summaries are new: they must grow old too
    again, spy2 = run(st)
    assert again.groups == 0 and spy2.calls == []                    # the default kinds do not include summaries
    top, spy3 = run(st, kinds=["summary"])
    assert top.written == 1 and top.consumed == 5 and len(spy3.calls[0]) == 5
    final = next(x for x in st.export(A) if x["kind"] == "summary" and x["superseded_by"] is None)
    assert len(final["derived_from"]) == 5 and final["trust"] == "model"


# ---------------------------------------------------------------- restore
def test_restore_makes_the_sources_current_again_and_deletes_the_summary(st, clock):
    ids = fill(st, A, 5)
    old(clock)
    run(st)
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    assert st.restore(A, summary["id"]) == 5
    e = entries(st, A)
    assert len(e) == 5 and all(x["superseded_by"] is None for x in e.values()) and hits(st, A, 2) == [ids[2]]
    with pytest.raises(NotFoundError):
        st.get(A, summary["id"])
    assert run(st)[0].written == 1                                    # and they can be consolidated again


def test_restore_refuses_what_is_not_a_consolidation_summary(st, clock):
    plain = st.add(A, "an ordinary fact", kind="fact", trust="owner")
    api_summary = st.add(A, "written by hand", kind="summary", trust="owner")
    with pytest.raises(InvalidEntryError, match="not a consolidation summary"):
        st.restore(A, plain.id)
    with pytest.raises(InvalidEntryError, match="not a consolidation summary"):
        st.restore(A, api_summary.id)
    assert len(entries(st, A)) == 2


def test_restore_refuses_a_summary_whose_sources_were_deleted(st, clock):
    fill(st, A, 5)
    old(clock)
    run(st, sources="delete")
    summary = next(iter(entries(st, A).values()))
    with pytest.raises(InvalidEntryError, match="no longer all retired"):
        st.restore(A, summary["id"])
    assert summary["id"] in entries(st, A)


def test_restore_refuses_when_one_source_was_deleted_afterwards_and_changes_nothing(st, clock):
    ids = fill(st, A, 5)
    old(clock)
    run(st)
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    st.forget(A, [ids[3]])
    before = entries(st, A)
    with pytest.raises(InvalidEntryError, match="no longer all retired"):
        st.restore(A, summary["id"])
    assert entries(st, A) == before


def test_restore_refuses_a_summary_that_was_replaced(st, clock):
    fill(st, A, 5)
    old(clock)
    run(st)
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    st.supersede(A, summary["id"], "a newer summary", trust="model")
    with pytest.raises(InvalidEntryError, match="replaced"):
        st.restore(A, summary["id"])


def test_restore_gives_a_wrong_scope_the_same_error_as_an_unknown_id(st, clock):
    fill(st, ALICE, 5)
    old(clock)
    run(st)
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    with pytest.raises(NotFoundError) as other:
        st.restore(BOB, summary["id"])
    with pytest.raises(NotFoundError) as unknown:
        st.restore(BOB, "0" * 32)
    with pytest.raises(NotFoundError) as other_tenant:
        st.restore(G, summary["id"])
    assert str(other.value) == str(unknown.value) == str(other_tenant.value) == "no such entry"
    assert len(entries(st, A)) == 6                                   # nothing was restored
    assert st.restore(A, summary["id"]) == 5                          # a tenant-wide scope can restore a narrower one's


def test_restore_checks_its_argument(st):
    for bad in (None, 5, "", "nope"):
        with pytest.raises((InvalidEntryError, NotFoundError)):
            st.restore(A, bad)


# ---------------------------------------------------------------- audit holds ids and counts, never text
def test_audit_names_the_summary_and_the_counts_and_never_holds_text(clock, tmp_path):
    import json
    from ragleap_security import AuditLog
    log = AuditLog(str(tmp_path / "audit.jsonl"))
    s = SQLiteStore(clock=clock, audit=log)
    for i in range(5):
        s.add(A, "SOURCE-MARKER-%d " % i + "x" * 12, kind="episode", trust="model")
    old(clock)
    s.consolidate(A, Spy("SUMMARY-MARKER gist"), dry_run=False)
    summary = next(x for x in s.export(A) if x["kind"] == "summary")
    s.restore(A, summary["id"])
    raw = open(tmp_path / "audit.jsonl").read()
    assert "SOURCE-MARKER" not in raw and "SUMMARY-MARKER" not in raw
    events = [json.loads(line) for line in raw.splitlines()]
    cons = next(e for e in events if e["event"] == "memory.consolidate")
    rest = next(e for e in events if e["event"] == "memory.restore")
    assert set(cons["data"]) == {"summary", "sources", "mode", "tokens_in", "tokens_out"}
    assert (cons["data"]["summary"], cons["data"]["sources"], cons["data"]["mode"]) == (summary["id"], 5, "retire")
    assert cons["data"]["tokens_in"] == 50 and cons["data"]["tokens_out"] == 7 and cons["scope"] == "tenant=acme"
    assert rest["data"] == {"summary": summary["id"], "sources": 5}
    assert log.verify().ok
    s.close()


# ---------------------------------------------------------------- export and import keep the links
def test_export_and_import_keep_the_links_and_cap_the_trust(clock, tmp_path):
    s = SQLiteStore(clock=clock)
    fill(s, A, 5, trust="owner")
    old(clock)
    s.consolidate(A, Spy("gist"), dry_run=False)
    path = str(tmp_path / "m.jsonl")
    assert s.export_file(A, path) == 6
    t = SQLiteStore(clock=clock)
    res = t.import_file(A, path)
    assert res.imported == 6 and res.dropped_links == 0
    e = t.export(A)
    summary = next(x for x in e if x["kind"] == "summary")
    sources = [x for x in e if x["kind"] == "episode"]
    assert len(sources) == 5 and all(x["superseded_by"] == summary["id"] for x in sources)
    assert sorted(summary["derived_from"]) == sorted(x["id"] for x in sources)
    assert summary["source"] == "consolidation" and summary["trust"] == "untrusted"   # the import caps trust
    assert t.restore(A, summary["id"]) == 5
    s.close()
    t.close()


# ---------------------------------------------------------------- ShardedStore
@pytest.fixture
def sharded(clock, tmp_path):
    s = ShardedStore(tmp_path / "shards", clock=clock, consolidate_quota_tokens=100)
    yield s
    s.close()


def test_a_sharded_store_consolidates_inside_the_shard_of_the_scope_and_never_touches_another_tenant(sharded, clock):
    fill(sharded, A, 5, start=0)
    fill(sharded, G, 5, start=500)
    old(clock)
    spy = Spy()
    r = sharded.consolidate(A, spy, dry_run=False)
    assert r.written == 1 and len(spy.calls) == 1 and all(t.startswith("e00") for t in spy.calls[0])
    assert len([x for x in sharded.export(G) if x["kind"] == "summary"]) == 0 and len(sharded.export(G)) == 5
    assert sharded.usage(A)["consolidated_tokens"] == 50 and sharded.usage(G)["consolidated_tokens"] == 0
    summary = next(x for x in sharded.export(A) if x["kind"] == "summary")
    with pytest.raises(NotFoundError):
        sharded.restore(G, summary["id"])
    assert sharded.restore(A, summary["id"]) == 5


def test_a_sharded_store_dry_run_changes_nothing_and_the_cap_is_per_tenant(sharded, clock):
    fill(sharded, A, 15)
    fill(sharded, G, 5)
    old(clock)
    dry = sharded.consolidate(A, max_group=5)
    assert dry.groups == 2 and dry.skipped == {"cap": 1} and dry.remaining == 5        # a dry run respects the cap too
    assert sharded.usage(A)["consolidate_calls"] == 0
    r = sharded.consolidate(A, Spy(), dry_run=False, max_group=5)
    assert r.written == 2 and r.skipped == {"cap": 1}                 # 100 tokens a day for acme
    assert sharded.consolidate(G, Spy(), dry_run=False).written == 1  # globex has its own cap


def test_a_sharded_store_refuses_bad_options_at_construction(tmp_path):
    with pytest.raises(InvalidEntryError):
        ShardedStore(tmp_path / "x", consolidate_quota_tokens=0)


# ---------------------------------------------------------------- fourth round (written before the mutation run)
def test_the_run_stops_at_the_first_group_that_does_not_fit_the_cap_and_later_small_groups_wait(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=60)
    fill(s, A, 10)                                    # two groups of 50 tokens
    old(clock, 1)
    for i in range(2):
        s.add(A, "ab", kind="episode", trust="model", importance=0.5)      # a tiny group of 2 x 1 token, the newest
    old(clock)
    spy = Spy()
    r = s.consolidate(A, spy, dry_run=False, max_group=5, min_group=2)
    assert r.written == 1 and r.skipped == {"cap": 1} and len(spy.calls) == 1      # the tiny group would have fitted, but the run stopped
    s.close()


def test_an_entry_moved_to_another_tenant_while_the_summarizer_runs_is_not_consumed(st, clock):
    ids = fill(st, A, 5)
    old(clock)

    def tamper(texts):
        st._db.execute("UPDATE memories SET tenant = 'globex' WHERE id = ?", [ids[2]])
        return "short"
    r = st.consolidate(A, tamper, dry_run=False)
    assert r.skipped == {"changed": 1} and r.written == 0
    assert not [x for x in st.export(G) if x["kind"] == "summary"] and not [x for x in st.export(A) if x["kind"] == "summary"]


def test_an_entry_edited_in_the_file_while_the_summarizer_runs_is_not_consumed(st, clock):
    ids = fill(st, A, 5)
    old(clock)

    def tamper(texts):
        st._db.execute("UPDATE memories SET text = 'edited behind our back' WHERE id = ?", [ids[1]])
        return "short"
    r = st.consolidate(A, tamper, dry_run=False)
    assert r.skipped == {"changed": 1} and r.written == 0 and r.consumed == 0
    assert all(x["superseded_by"] is None for x in st.export(A))


def test_the_summarizer_is_called_once_per_group_with_exactly_the_group_texts(st, clock):
    ids = fill(st, A, 10)
    old(clock)
    spy = Spy()
    st.consolidate(A, spy, dry_run=False, max_group=5)
    assert spy.calls == [[txt(i) for i in range(5)], [txt(i) for i in range(5, 10)]]


# ---------------------------------------------------------------- fifth round (survivors of the first mutation run)
def test_the_group_with_the_oldest_entries_comes_first_even_across_scopes(st, clock):
    fill(st, ALICE, 5, start=0)
    clock.advance(days=3)
    fill(st, BOB, 5, start=100)
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy, dry_run=False, max_groups=1)
    assert r.groups == 1 and spy.calls[0][0].startswith("e000") and r.remaining == 5
    spy2 = Spy()
    st.consolidate(A, spy2, dry_run=False, max_groups=1)
    assert spy2.calls[0][0].startswith("e100")


def test_max_groups_also_limits_the_groups_cut_by_the_token_limit_inside_one_scope(st, clock):
    fill(st, A, 10)                                   # 10 tokens each; 20 tokens per group means 2 entries per group
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy, dry_run=False, min_group=2, max_group=5, max_group_tokens=20, max_groups=2)
    assert r.groups == 2 and len(spy.calls) == 2 and r.consumed == 4 and r.remaining == 6


def test_a_short_chunk_closed_by_the_token_limit_is_left_alone(st, clock):
    for i, size in enumerate((30, 30, 75, 30, 30, 30)):                  # 10, 10, 25, 10, 10, 10 tokens
        st.add(A, txt(i, size), kind="episode", trust="model")
    old(clock)
    spy = Spy()
    r = st.consolidate(A, spy, dry_run=False, min_group=3, max_group=10, max_group_tokens=30)
    assert [[t[:4] for t in c] for c in spy.calls] == [["e003", "e004", "e005"]] and r.consumed == 3 and r.remaining == 3
    assert r.skipped == {}


def test_an_entry_of_exactly_max_group_tokens_is_not_called_too_big(st, clock):
    fill(st, A, 5)
    st.add(A, txt(9, 90), kind="episode", trust="model")              # 30 tokens
    old(clock)
    r = st.consolidate(A, min_group=3, max_group_tokens=30)
    assert r.skipped == {} and r.groups == 1
    r = st.consolidate(A, min_group=3, max_group_tokens=29)
    assert r.skipped == {"entry_too_big": 1}


def test_the_cap_room_of_a_dry_run_takes_the_tokens_already_used_today(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=60)
    fill(s, A, 10)
    old(clock)
    assert s.consolidate(A, Spy(), dry_run=False, max_group=5, max_groups=1).written == 1      # 50 of 60 used
    dry = s.consolidate(A, max_group=5)
    assert dry.groups == 0 and dry.skipped == {"cap": 1}
    s.close()


def test_the_result_counts_calls_tokens_and_the_saving(st, clock):
    fill(st, A, 10)
    old(clock)
    r, spy = run(st, spy=Spy("the gist"), max_group=5)                # each group: 50 tokens in, 3 tokens out
    assert (r.groups, r.written, r.consumed, r.calls, r.tokens_sent, r.tokens_saved, r.remaining, r.dry_run) == (2, 2, 10, 2, 100, 94, 0, False)
    assert len(spy.calls) == 2


def test_the_result_is_frozen_and_the_error_is_a_store_error(st, clock):
    import dataclasses
    from ragleap_memory import MemoryStoreError
    r = st.consolidate(A)
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.written = 5
    assert issubclass(SummarizerError, MemoryStoreError)


def test_the_summarizer_gets_a_copy_so_clearing_it_cannot_hide_a_change(st, clock):
    ids = fill(st, A, 5)
    old(clock)

    def clear_then_edit(texts):
        texts.clear()
        st._db.execute("UPDATE memories SET text = 'edited behind our back' WHERE id = ?", [ids[1]])
        return "short"
    r = st.consolidate(A, clear_then_edit, dry_run=False)
    assert r.skipped == {"changed": 1} and r.written == 0


def test_the_audit_names_the_delete_mode(clock, tmp_path):
    import json
    from ragleap_security import AuditLog
    log = AuditLog(str(tmp_path / "audit.jsonl"))
    s = SQLiteStore(clock=clock, audit=log)
    fill(s, A, 5)
    old(clock)
    s.consolidate(A, Spy("gist"), dry_run=False, sources="delete")
    events = [json.loads(line) for line in open(tmp_path / "audit.jsonl").read().splitlines()]
    assert next(e for e in events if e["event"] == "memory.consolidate")["data"]["mode"] == "delete"
    s.close()


def test_restore_refuses_an_entry_that_only_has_the_consolidation_source(st):
    fake = st.add(A, "a fact that claims the source", kind="fact", source="consolidation", trust="owner")
    with pytest.raises(InvalidEntryError, match="not a consolidation summary"):
        st.restore(A, fake.id)


def test_restore_refuses_a_summary_with_no_sources_at_all(st):
    empty = st.add(A, "a summary without sources", kind="summary", source="consolidation", trust="model")
    with pytest.raises(InvalidEntryError, match="no longer all retired"):
        st.restore(A, empty.id)
    assert empty.id in entries(st, A)


def test_restore_refuses_when_a_source_was_retired_by_something_else(st, clock):
    ids = fill(st, A, 5)
    old(clock)
    run(st)
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    st._db.execute("UPDATE memories SET superseded_by = ? WHERE id = ?", ["f" * 32, ids[2]])
    before = entries(st, A)
    with pytest.raises(InvalidEntryError, match="no longer all retired"):
        st.restore(A, summary["id"])
    assert entries(st, A) == before


def test_restore_leaves_ordinary_superseded_entries_alone(st, clock):
    first = st.add(A, "old fact", kind="fact", trust="owner")
    newer = st.supersede(A, first.id, "newer fact", trust="owner")
    fill(st, A, 5)
    old(clock)
    run(st)
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    st.restore(A, summary["id"])
    e = entries(st, A)
    assert e[first.id]["superseded_by"] == newer.id and newer.id in e


# ---------------------------------------------------------------- sixth round: entries with an expiry date are never consolidated
def test_an_entry_with_an_expiry_date_is_never_consolidated_so_a_summary_cannot_outlive_it(st, clock):
    for i in range(5):
        st.add(A, txt(i), kind="episode", trust="model", expires_at=clock.now + timedelta(days=90))
    fill(st, A, 4, start=50)                          # four entries without an expiry: too few for a group
    old(clock)                                        # 40 days later: the five entries still have 50 days to live
    r, spy = run(st)
    assert r.groups == 0 and spy.calls == [] and r.remaining == 4
    assert not [x for x in st.export(A) if x["kind"] == "summary"]
    fill(st, A, 1, start=60)
    old(clock)
    r, spy = run(st)
    assert r.groups == 1 and r.consumed == 5 and all(t[:3] in ("e05", "e06") for t in spy.calls[0])
    assert all(x["superseded_by"] is None for x in st.export(A) if x["expires_at"] is not None)


# ---------------------------------------------------------------- sixth round, continued: documented limits
def test_forgetting_a_source_does_not_remove_its_content_from_the_summary(st, clock):
    ids = fill(st, A, 5)
    old(clock)
    run(st, spy=Spy("gist with e002 inside"))
    st.forget(A, [ids[2]])
    summary = next(x for x in st.export(A) if x["kind"] == "summary")
    assert "e002" in summary["text"]                   # documented: forget does not reach the summary
    st.forget(A, [summary["id"]])
    assert not [x for x in st.export(A) if x["kind"] == "summary"]


def test_a_group_that_keeps_failing_the_size_rule_uses_the_cap_again_and_keeps_newer_groups_waiting(clock):
    s = SQLiteStore(clock=clock, consolidate_quota_tokens=100)
    fill(s, A, 5, start=0)
    clock.advance(days=1)
    fill(s, A, 5, start=10)
    old(clock)
    too_long = Spy("s" * 200)                           # never small enough: always not_smaller
    for _ in range(2):
        r = s.consolidate(A, too_long, dry_run=False, max_group=5, max_groups=1)
        assert r.skipped == {"not_smaller": 1} and r.written == 0
    assert [c[0][:4] for c in too_long.calls] == ["e000", "e000"]    # the oldest group is tried again, the newer one never
    assert s.usage(A)["consolidated_tokens"] == 100                  # and the two tries used the whole daily cap
    s.close()
