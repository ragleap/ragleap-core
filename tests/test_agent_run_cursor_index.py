"""Keep the agent-run page ordering backed by an idempotent composite index."""

from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_agent_run_cursor_index_matches_descending_page_order():
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")

    assert (
        "CREATE INDEX IF NOT EXISTS agent_runs_created_id_idx "
        "ON agent_runs (created_at DESC, id DESC);"
    ) in schema
