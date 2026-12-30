"""What the sealed registry of declared tools says about approval. The gate uses the answer only to get STRICTER: it can turn
full mode into "ask the owner", never the other way. For a built-in tool, any trouble answering means "ask",
and nothing can be proposed until the rules can be read (core/approval_context.py). An action type
that is not a built-in tool has no declaration, and the gate's other rules decide it as before."""
import logging
from functools import lru_cache

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _registry():
    from core.connector_host import builtin_declarations
    from core.connector_host.registry import DeclarationRegistry
    registry = DeclarationRegistry()
    builtin_declarations.register_builtins(registry)
    registry.seal()
    return registry


def declaration_of(action_type: str):
    """The declaration of this built-in tool, or None for an action type that is no tool."""
    from core.connector_host.builtin_declarations import ID_PREFIX
    from core.connector_host.policy import BUILTIN_EFFECT
    return _registry().get(ID_PREFIX + action_type) if action_type in BUILTIN_EFFECT else None


def asks_owner(action_type: str) -> bool:
    try:
        from core.connector_host.policy import OwnerPolicy, resolve_policy
        declared = declaration_of(action_type)
        if declared is None:
            return False
        # grants and the allow lists are the gate's own checks; here only "does the declaration ask for approval"
        policy = resolve_policy(declared.to_dict(), action_type,
                                OwnerPolicy(mode="full", granted_operations=frozenset({action_type})),
                                declaration_hash=declared.hash)
        return not policy.allowed or policy.approval != "per_mode"
    except Exception as e:
        logger.error("The declared rules of %s could not be read (%s): asking the owner", action_type, type(e).__name__)
        return True


def rules_hash(action_type: str) -> str:
    """The hash of the declared rules of this one tool, "" for an action type that is no tool. Raises if unreadable."""
    declared = declaration_of(action_type)
    return "" if declared is None else declared.hash


@lru_cache(maxsize=1)
def ruleset_digest() -> str:
    """One hash over the declared rules of all built-in tools, computed once per process (they change only with the code).
    Raises if unreadable."""
    import hashlib
    from core.connector_host import policy
    lines = ["%s=%s" % (name, rules_hash(name)) for name in sorted(policy.BUILTIN_EFFECT)]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
