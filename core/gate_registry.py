"""What the sealed registry of declared tools says about approval. The gate uses the answer only to get STRICTER: it can turn
full mode into "ask the owner", never the other way. For a built-in tool, any trouble answering means "ask". An action type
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


def asks_owner(action_type: str) -> bool:
    try:
        from core.connector_host.builtin_declarations import ID_PREFIX
        from core.connector_host.policy import BUILTIN_EFFECT, OwnerPolicy, resolve_policy
        if action_type not in BUILTIN_EFFECT:
            return False
        declared = _registry().get(ID_PREFIX + action_type)
        # grants and the allow lists are the gate's own checks; here only "does the declaration ask for approval"
        policy = resolve_policy(declared.to_dict(), action_type,
                                OwnerPolicy(mode="full", granted_operations=frozenset({action_type})),
                                declaration_hash=declared.hash)
        return not policy.allowed or policy.approval != "per_mode"
    except Exception as e:
        logger.error("The declared rules of %s could not be read (%s): asking the owner", action_type, type(e).__name__)
        return True
