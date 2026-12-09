"""The message-feed adapter refuses everything with FeedError: the number and count checks that it shares with the CSV adapter, the arguments of parse_feed,
the time given to advance(), and the reading of a file. FeedError is a CsvError, so a caller that catches CsvError keeps working. The CSV adapter and the shared
helpers are not changed. Standard library only; the only files are temporary ones."""
import json
import os
import tempfile

from ragleap_physical.adapters import csv_replay, message_feed

MARK = "MARKERtext"  # text of the input that must never come back in an error
VALID_FEED = "\n".join(json.dumps({"topic": "sensors/a", "time_s": k + 0.5, "payload": 0.1 * (k + 1)}) for k in range(2))


def topic(**over):
    args = {"topic": "sensors/a", "sensor_id": "a_id", "unit": "m", "minimum": -1.0, "maximum": 1.0, "scale": 1.0}
    args.update(over)
    return message_feed.Topic(**args)


def feed_spec():
    return message_feed.FeedSpec((topic(),))


def run_of(char, count):
    return char * count


def refusal(call, error=None):
    """Run call() and return the exception; fail if nothing was raised or if its type is not exactly FeedError (or `error`)."""
    error = error or message_feed.FeedError
    try:
        call()
    except BaseException as exc:  # noqa: BLE001
        assert type(exc) is error, "expected %s, got %s: %s" % (error.__name__, type(exc).__name__, str(exc)[:80])
        return exc
    raise AssertionError("the input was accepted")


def assert_plain(exc, message):
    """The message is fixed text, carries nothing of the input, and the error is not chained to another one."""
    assert str(exc) == message and exc.args == (message,)
    assert exc.__cause__ is None and exc.__suppress_context__ is True


def test_topic_numbers_that_are_not_usable_are_refused_with_feederror():
    cases = [("minimum", "x", "minimum must be a number"), ("minimum", True, "minimum must be a number"), ("maximum", None, "maximum must be a number"),
             ("scale", "1", "scale must be a number"), ("minimum", 10 ** 400, "minimum is too large"), ("maximum", float("nan"), "maximum must be finite"),
             ("scale", float("inf"), "scale must be finite"), ("minimum", MARK, "minimum must be a number")]
    for field, value, message in cases:
        assert_plain(refusal(lambda: topic(**{field: value})), message)


def test_a_declared_words_number_that_is_not_usable_is_refused_with_feederror():
    for value, message in (("x", "a word's number must be a number"), (True, "a word's number must be a number"), (float("nan"), "a word's number must be finite"),
                           (10 ** 400, "a word's number is too large")):
        assert_plain(refusal(lambda: topic(minimum=0.0, maximum=100.0, words={"on": value})), message)


def test_the_arguments_of_parse_feed_are_refused_with_feederror():
    cases = [("max_bytes", 0, "max_bytes must be an integer from 1 to 5000000"), ("max_bytes", True, "max_bytes must be an integer from 1 to 5000000"),
             ("max_bytes", "9", "max_bytes must be an integer from 1 to 5000000"), ("max_bytes", 5_000_001, "max_bytes must be an integer from 1 to 5000000"),
             ("max_messages", 0, "max_messages must be an integer from 1 to 100000"), ("max_messages", 1.5, "max_messages must be an integer from 1 to 100000"),
             ("max_messages", 100_001, "max_messages must be an integer from 1 to 100000")]
    for name, value, message in cases:
        assert_plain(refusal(lambda: message_feed.parse_feed(VALID_FEED, feed_spec(), **{name: value})), message)


def test_the_time_given_to_advance_is_refused_with_feederror_and_the_other_checks_keep_their_error():
    adapter = message_feed.FakeMessageFeedAdapter(VALID_FEED, feed_spec())
    for value, message in (("x", "to_sim_time_s must be a number"), (True, "to_sim_time_s must be a number"), (float("nan"), "to_sim_time_s must be finite")):
        assert_plain(refusal(lambda: adapter.advance(value, 1)), message)
    refusal(lambda: adapter.advance(1.0, -1), ValueError)  # not part of this change: the adapter's own protocol checks raise a plain ValueError


def test_reading_a_file_is_refused_with_feederror():
    assert_plain(refusal(lambda: message_feed.read_feed_file(5)), "the path must be a string or a path object")
    with tempfile.TemporaryDirectory() as folder:
        refusal(lambda: message_feed.read_feed_file(os.path.join(folder, "missing.jsonl")))
        refusal(lambda: message_feed.read_feed_file(folder))
        path = os.path.join(folder, "feed.jsonl")
        with open(path, "wb") as handle:
            handle.write(VALID_FEED.encode("utf-8"))
        assert "larger than 1 bytes" in str(refusal(lambda: message_feed.read_feed_file(path, 1)))
        assert message_feed.read_feed_file(path) == VALID_FEED.encode("utf-8")


def test_bad_data_is_refused_with_feederror_and_never_with_the_base_class():
    for data in ("", "not json", b"\xff\xfe", "\ud800", 5, None, run_of("x", 5000)):
        refusal(lambda: message_feed.parse_feed(data, feed_spec()))


def test_callers_that_catch_csverror_or_valueerror_still_catch_every_refusal():
    calls = [lambda: topic(minimum="x"), lambda: message_feed.parse_feed(VALID_FEED, feed_spec(), max_bytes=0), lambda: message_feed.read_feed_file(5)]
    for call in calls:
        exc = refusal(call)
        assert isinstance(exc, csv_replay.CsvError) and isinstance(exc, ValueError)


def test_the_shared_helpers_and_the_csv_adapter_still_raise_csverror_itself():
    refusal(lambda: csv_replay._number("x", "a"), csv_replay.CsvError)
    refusal(lambda: csv_replay._count(0, "a", 5), csv_replay.CsvError)
    refusal(lambda: csv_replay.parse_csv("t,a\n0,1\n", None, max_bytes=0), csv_replay.CsvError)
    refusal(lambda: csv_replay.read_csv_file(5), csv_replay.CsvError)


def test_valid_input_is_still_accepted():
    assert dict(topic(minimum=0.0, maximum=100.0, words={"on": 1.0}).words) == {"on": 1.0}  # dict() so that the test does not depend on how words are stored
    assert message_feed.parse_feed(VALID_FEED, feed_spec()) is not None
    assert isinstance(message_feed.FakeMessageFeedAdapter(VALID_FEED, feed_spec()).advance(1.0, 5), bool)
