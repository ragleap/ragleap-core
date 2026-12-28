"""ragleap_agents - a small, provider-neutral agent loop over ragleap_tools Tool objects.

You supply the model as a plain callable llm(prompt: str) -> str and a list of
ragleap_tools.Tool objects; the library runs the act-observe loop, enforces
step limits and an approval gate, and lets a paused run be resumed later.
It has no database and no provider code. See agent.py for the safety model.
Skills (Agent Skills, SKILL.md folders) are optional: see ragleap_agents.skills.
"""

from ragleap_agents.agent import (
    HARD_MAX_STEPS,
    TRUSTED,
    Agent,
    AgentChangedError,
    DelegateTool,
    Policy,
    ResumeError,
    RunResult,
    ToolPolicy,
    parse_plan,
    validate_arguments,
)
from ragleap_agents.providers import ProviderError, openai_compatible
from ragleap_agents.skills import SkillCatalog, SkillError, load_skills, sign_skills
from ragleap_agents.delegate import MAX_DEPTH_CEILING, Budget, delegate_policy, make_delegate_tool
from ragleap_agents.state import AtomicStateStore, InMemoryStateStore, SQLiteStateStore, StateStore

__version__ = "0.8.2"

__all__ = [
    "Agent",
    "AgentChangedError",
    "HARD_MAX_STEPS",
    "AtomicStateStore",
    "Budget",
    "DelegateTool",
    "MAX_DEPTH_CEILING",
    "delegate_policy",
    "load_skills",
    "make_delegate_tool",
    "InMemoryStateStore",
    "SQLiteStateStore",
    "Policy",
    "ProviderError",
    "ResumeError",
    "RunResult",
    "SkillCatalog",
    "SkillError",
    "StateStore",
    "TRUSTED",
    "ToolPolicy",
    "openai_compatible",
    "parse_plan",
    "sign_skills",
    "validate_arguments",
    "__version__",
]
