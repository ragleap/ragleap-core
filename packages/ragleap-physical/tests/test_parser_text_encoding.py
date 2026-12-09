"""Text that holds a lone surrogate (what bytes decoded with errors="surrogateescape" look like) is refused by the CSV replay and the message-feed parsers with
their own error, and the error does not carry the text. Text whose UTF-8 form is above the byte cap is refused as too large. Standard library only; no file,
no network."""
import json

from ragleap_physical.adapters import csv_replay, message_feed

MARK = "MARKERtext"  # text of the input that must never come back in an error
PIECES = ["\ud800", "\udbff", "\udc00", "\udfff", "\ud800\udc00"]
VALID_CSV = "t,a,b,z\n0,0.1,1,9\n1,0.2,2,9\n"
VALID_FEED = "\n".join(json.dumps({"topic": "sensors/a", "time_s": k + 0.5, "payload": 0.1 * (k + 1)}) for k in range(2))


def csv_spec():
    m = csv_replay
    return m.CsvSpec("t", (m.Column("a", "a_id", "m", -1.0, 1.0), m.Column("b", "b_id", "s", 0.0, 100.0, 2.0)), ignore=("z",))


def feed_spec():
    m = message_feed
    return m.FeedSpec((m.Topic("sensors/a", "a_id", "m", -1.0, 1.0),))


def positions(valid):
    """The surrogate at the start, in the middle, at the end, and alone; the marker text is always part of the input."""
    mid = len(valid) // 2
    return [lambda p: p + MARK + valid, lambda p: valid[:mid] + p + MARK + valid[mid:], lambda p: valid + MARK + p, lambda p: MARK + p]


def refusal(call, error):
    """Run call() and return the exception; fail if nothing was raised or if it is not exactly `error`."""
    try:
        call()
    except BaseException as exc:  # noqa: BLE001
        assert type(exc) is error, "expected %s, got %s: %s" % (error.__name__, type(exc).__name__, str(exc)[:80])
        return exc
    raise AssertionError("the input was accepted")


def assert_carries_no_input(exc):
    assert str(exc) == "the data is not valid text"  # a fixed message: nothing of the input, not even the character or its position
    assert MARK not in str(exc)
    assert len(exc.args) == 1 and isinstance(exc.args[0], str) and MARK not in exc.args[0], "the arguments of the error hold more than its message"
    assert exc.__cause__ is None and exc.__suppress_context__ is True, "the error is chained to the one that holds the input"


def test_csv_text_with_a_lone_surrogate_is_refused_with_csverror_and_carries_no_input():
    for piece in PIECES:
        for make in positions(VALID_CSV):
            assert_carries_no_input(refusal(lambda: csv_replay.parse_csv(make(piece), csv_spec()), csv_replay.CsvError))


def test_feed_text_with_a_lone_surrogate_is_refused_with_feederror_and_carries_no_input():
    for piece in PIECES:
        for make in positions(VALID_FEED):
            assert_carries_no_input(refusal(lambda: message_feed.parse_feed(make(piece), feed_spec()), message_feed.FeedError))


def test_a_lone_surrogate_in_a_text_below_a_tiny_cap_is_refused_as_too_large_before_the_text_is_encoded():
    exc = refusal(lambda: csv_replay.parse_csv("\ud800" * 5, csv_spec(), max_bytes=4), csv_replay.CsvError)
    assert "larger than 4 bytes" in str(exc)
    exc = refusal(lambda: message_feed.parse_feed("\ud800" * 5, feed_spec(), max_bytes=4), message_feed.FeedError)
    assert "larger than 4 bytes" in str(exc)


def test_text_whose_utf8_form_is_above_the_cap_is_refused_as_too_large():
    padded = "\ufeff" + "x" * 8  # 9 characters, 11 bytes: below the cap by length, above it as bytes
    exc = refusal(lambda: csv_replay.parse_csv(padded, csv_spec(), max_bytes=10), csv_replay.CsvError)
    assert "larger than 10 bytes" in str(exc)
    exc = refusal(lambda: message_feed.parse_feed(padded, feed_spec(), max_bytes=10), message_feed.FeedError)
    assert "larger than 10 bytes" in str(exc)


def test_valid_text_and_valid_bytes_are_still_accepted_and_bad_bytes_are_still_refused():
    assert csv_replay.parse_csv(VALID_CSV, csv_spec()) is not None
    assert csv_replay.parse_csv(VALID_CSV.encode("utf-8"), csv_spec()) is not None
    assert message_feed.parse_feed(VALID_FEED, feed_spec()) is not None
    assert message_feed.parse_feed(VALID_FEED.encode("utf-8"), feed_spec()) is not None
    refusal(lambda: csv_replay.parse_csv(b"\xff\xfe", csv_spec()), csv_replay.CsvError)
    refusal(lambda: message_feed.parse_feed(b"\xff\xfe", feed_spec()), message_feed.FeedError)
