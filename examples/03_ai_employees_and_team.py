"""
Example: List AI employee roles and ask a question as a specific role,
with automatic role routing (`auto`), or via multi-role collaboration (`team`).

Prerequisites:
  - PostgreSQL + pgvector running (e.g. `docker compose up -d db`) and `.env`
    configured with DATABASE_URL and at least one LLM + embedding provider key
    (or local Ollama)

Note:
  This script calls the live `core` pipeline directly, so it will exit with a
  setup error unless a database is running and at least one provider key is
  configured in `.env`.

Usage:
    python examples/03_ai_employees_and_team.py list
    python examples/03_ai_employees_and_team.py <role|auto|team> "<question>"
"""
import os
import sys

# Add project root to path so 'core' package is importable when running
# this script directly (e.g. python examples/03_ai_employees_and_team.py list)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _usage() -> None:
    print("Usage:")
    print("  python examples/03_ai_employees_and_team.py list")
    print('  python examples/03_ai_employees_and_team.py <role|auto|team> "<question>"')
    print(
        "\nNote: Requires a running PostgreSQL database (DATABASE_URL) and at least one\n"
        "configured LLM provider key in .env (or local Ollama)."
    )


def cmd_list() -> None:
    """Print available AI employee roles from the database."""
    try:
        from core.employees.roles import list_roles
        roles = list_roles()
    except Exception as e:
        sys.exit(
            f"Could not list roles ({e}).\n"
            "Make sure PostgreSQL is running and DATABASE_URL is set in .env."
        )

    if not roles:
        print("No roles found in the database.")
        return

    print(f"Found {len(roles)} role(s):")
    for r in roles:
        status = "active" if r.get("is_active") else "inactive"
        print(f"  - {r.get('role')}: {r.get('display_name')} ({status})")


def cmd_ask(role_arg: str, question: str) -> None:
    """Ask a question using a specific role, 'auto', or 'team'."""
    try:
        from core.chat import ask
        result = ask(question, role=role_arg)
    except Exception as e:
        sys.exit(
            f"Could not run chat ({e}).\n"
            "Check that .env is configured (DATABASE_URL and LLM/embedding provider keys) "
            "and required services are running."
        )

    if result.get("routed_role") or result.get("routing_method"):
        print(
            f"Routed: role={result.get('routed_role')} "
            f"method={result.get('routing_method')}"
        )

    print(f"\nAnswer: {result.get('answer', '')}")
    print(f"Sources: {result.get('sources', [])}")
    print(f"Chunks used: {result.get('chunks_used', 0)}")
    print(f"Detected language: {result.get('detected_language')}")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "list":
        cmd_list()
    elif len(sys.argv) == 3 and sys.argv[1] != "list":
        cmd_ask(sys.argv[1], sys.argv[2])
    else:
        _usage()
        sys.exit(1)
