"""Dashboard-editable settings: a dashboard value wins, else the environment (.env), else the default.

Secrets (API keys) are encrypted at rest with Fernet (ADDON_ENCRYPTION_KEY) and are write-only
through the API: callers only ever learn whether a secret is set. Only whitelisted names can be stored.
"""
import logging
import os
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)



def get_connection():
    # Own helper (no core.employees import): core.embedding imports this module, and the
    # employees package imports core.embedding, so importing it here would be circular.
    from core import db
    return db.connect(os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core"))


CACHE_SECONDS = 5.0
MAX_VALUE_LENGTH = 512
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_lock = threading.Lock()
_cache = {}          # tenant -> {"at": when, "rows": that tenant's rows}; one entry per tenant, never shared between tenants


# Usage caps (core/budget.py). In multi-tenant mode only the operator may change them for a tenant, so a tenant cannot raise its own cap.
BUDGET_SETTINGS = (
    "BUDGET_DAILY_TOKENS", "BUDGET_MONTHLY_TOKENS", "BUDGET_ROLE_DAILY_TOKENS", "BUDGET_ROLE_MONTHLY_TOKENS",
    "BUDGET_ROLE_DAILY_OVERRIDES", "BUDGET_ROLE_MONTHLY_OVERRIDES")
BUDGET_MAX_TOKENS = 10 ** 12
# Feature switches that may differ per tenant (product features only). The safety-relevant switches (code, shell, files, agent loop,
# sub-agents) stay one setting for the whole install. Like the caps, only the operator changes them for a tenant.
FLAG_SETTINGS = (
    "OFFICE_FILES_ENABLED", "SPELLCHECK_ENABLED", "REPORT_TEMPLATES_ENABLED", "RESEARCH_ENABLED", "SALES_ANALYSIS_ENABLED", "SCHEDULED_SALES_REPORTS_ENABLED",
    "AD_DRAFTS_ENABLED", "MEMORY_ADMIN_ENABLED", "CHANNEL_DOCUMENTS_ENABLED")
OPERATOR_ONLY = BUDGET_SETTINGS + FLAG_SETTINGS
OPERATOR_ONLY_MESSAGE = "Only the operator can change usage caps and feature switches."


def flag(name: str, truthy=("true",)) -> bool:
    """A feature switch. Flag off (single tenant): the environment only, no database access, as before.
    Multi-tenant mode: the tenant's own value if the operator set one, else the environment (the operator's default)."""
    from core import tenant
    raw = get(name, "") if tenant.enabled() else os.environ.get(name, "")
    return (raw or "").strip().lower() in truthy


def operator_only_names(names) -> List[str]:
    """The names a tenant's own people may not change: the caps and feature switches, when a tenant other than the default one is acting."""
    from core import tenant
    if not tenant.enabled() or tenant.current_tenant() == tenant.DEFAULT_TENANT:
        return []
    return sorted(n for n in names if n in OPERATOR_ONLY)


def _valid_cap(name: str, value: str) -> bool:
    if name.endswith("_TOKENS"):
        return value.isdigit() and int(value) <= BUDGET_MAX_TOKENS
    for item in (p for p in value.split(",") if p.strip()):
        role, _, number = item.partition("=")          # no "=": the number is empty and fails below
        if not (role.strip() and number.strip().isdigit() and int(number.strip()) <= BUDGET_MAX_TOKENS):
            return False
    return True


def _spec() -> Dict[str, bool]:
    """Settable names -> is_secret. Built lazily from the real provider tables."""
    from core.embedding import OPENAI_COMPATIBLE
    from core.generation import PROVIDER_BASE_URLS
    spec = {name: False for name in (
        "LLM_PROVIDER", "LLM_FALLBACK_PROVIDERS", "GEMINI_CHAT_MODEL", "GEMINI_EMBEDDING_MODEL",
        "EMBEDDING_PROVIDER", "EMBEDDING_DIMENSIONS", "ANTHROPIC_MODEL")}
    from core import tenant
    if tenant.enabled():                       # single-tenant installs keep the caps in the environment only
        for name in OPERATOR_ONLY:
            spec[name] = False
    spec["GEMINI_API_KEY"] = True
    spec["ANTHROPIC_API_KEY"] = True
    for p in PROVIDER_BASE_URLS:
        up = p.upper()
        spec[up + "_API_KEY"] = True
        spec[up + "_MODEL"] = False
        spec[up + "_BASE_URL"] = False
    for p in OPENAI_COMPATIBLE:
        up = p.upper()
        spec[up + "_API_KEY"] = True
        spec[up + "_BASE_URL"] = False
        spec[up + "_EMBEDDING_MODEL"] = False
    return spec


def llm_providers() -> List[str]:
    from core.generation import PROVIDER_BASE_URLS
    return ["gemini", "anthropic"] + list(PROVIDER_BASE_URLS)


def embedding_providers() -> List[str]:
    from core.embedding import OPENAI_COMPATIBLE
    return ["gemini"] + list(OPENAI_COMPATIBLE)


def invalidate() -> None:
    with _lock:
        _cache.clear()


def _tenant_key():
    """Multi-tenant mode: the tenant whose settings are meant (each tenant has its own values, secrets included). Flag off: None."""
    from core import tenant
    return tenant.current_tenant() if tenant.enabled() else None


def _rows() -> Dict[str, Tuple[str, bool]]:
    now = time.monotonic()
    who = _tenant_key()
    with _lock:
        hit = _cache.get(who)
        if hit is not None and now - hit["at"] < CACHE_SECONDS:
            return hit["rows"]
    rows: Dict[str, Tuple[str, bool]] = {}
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            if who is None:
                cur.execute("SELECT key, value, is_secret FROM app_settings")
            else:
                # Row-level security does this too when it is applied; the filter stays, because these rows hold API keys.
                cur.execute("SELECT key, value, is_secret FROM app_settings WHERE tenant_id = %s", (who,))
            rows = {k: (v, bool(s)) for k, v, s in cur.fetchall()}
            cur.close()
        finally:
            conn.close()
    except Exception as e:  # table missing or database down: fall back to the environment
        logger.debug("Dashboard settings unavailable: %s", type(e).__name__)
    with _lock:
        _cache[who] = {"rows": rows, "at": now}
    return rows


def _fernet():
    raw = os.environ.get("ADDON_ENCRYPTION_KEY", "").strip()
    if not raw:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(raw.encode())
    except Exception:
        return None


def _env_hidden(name: str) -> bool:
    """True when this tenant must not use the environment's value of this secret (MULTI_TENANT_NO_ENV_SECRETS, see core/tenant.py).
    The default tenant is the operator's and always may. Not secret settings (models, URLs, caps, switches) are still inherited."""
    from core import tenant
    if not (tenant.enabled() and tenant.no_env_secrets()) or tenant.current_tenant() == tenant.DEFAULT_TENANT:
        return False
    return bool(_spec().get(name))


def get(name: str, default: str = "") -> str:
    row = _rows().get(name)
    if row is not None:
        stored, secret = row
        if not secret:
            return stored
        f = _fernet()
        if f is not None:
            try:
                return f.decrypt(stored.encode()).decode()
            except Exception:
                logger.warning("A stored secret could not be decrypted (ADDON_ENCRYPTION_KEY changed?)")
    if _env_hidden(name):
        return default
    env_value = os.environ.get(name)
    return env_value if env_value is not None else default


def source(name: str) -> str:
    if name in _rows():
        return "dashboard"
    if _env_hidden(name):
        return "default"
    return "env" if os.environ.get(name, "").strip() else "default"


def _validate(name: str, raw) -> str:
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise ValueError("Setting values must be text or numbers.")
    value = str(raw).strip()
    if len(value) > MAX_VALUE_LENGTH or _CONTROL_CHARS.search(value):
        raise ValueError("Invalid value: too long or contains control characters.")
    if name in ("LLM_PROVIDER", "EMBEDDING_PROVIDER"):
        value = value.lower()
        allowed = llm_providers() if name == "LLM_PROVIDER" else embedding_providers()
        if value not in allowed:
            raise ValueError("Unknown provider for " + name + ".")
    elif name == "LLM_FALLBACK_PROVIDERS":
        parts = [p.strip().lower() for p in value.split(",") if p.strip()]
        if any(p not in llm_providers() for p in parts):
            raise ValueError("Unknown provider in LLM_FALLBACK_PROVIDERS.")
        value = ",".join(parts)
    elif name == "EMBEDDING_DIMENSIONS":
        if not value.isdigit() or not 1 <= int(value) <= 16000:
            raise ValueError("EMBEDDING_DIMENSIONS must be a whole number from 1 to 16000.")
    elif name in FLAG_SETTINGS:
        value = value.lower()
        if value not in ("true", "false"):
            raise ValueError(name + " must be true or false.")
    elif name in BUDGET_SETTINGS:
        if not _valid_cap(name, value):
            raise ValueError(name + (" must be a whole number of tokens, 0 for no cap." if name.endswith("_TOKENS")
                                     else " must look like support=50000,sales=0."))
    elif name.endswith("_BASE_URL"):
        if not re.match(r"^https?://\S+$", value):
            raise ValueError(name + " must start with http:// or https://")
        authority = value.split("//", 1)[1].split("/", 1)[0]
        if "@" in authority:
            raise ValueError(name + " must not contain a username or password.")
    return value


def set_many(updates: Dict[str, Optional[object]], operator: bool = False) -> List[str]:
    """Validate everything first, then write atomically. None or blank removes the dashboard value.
    `operator=True` is only for the operator's route that sets a tenant's caps."""
    spec = _spec()
    if not operator and operator_only_names(updates):
        raise ValueError(OPERATOR_ONLY_MESSAGE)
    clean: Dict[str, Optional[str]] = {}
    for name, raw in updates.items():
        if name not in spec:
            raise ValueError("Unknown setting.")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            clean[name] = None
        else:
            clean[name] = _validate(name, raw)
    f = None
    if any(spec[n] and v is not None for n, v in clean.items()):
        f = _fernet()
        if f is None:
            raise ValueError("ADDON_ENCRYPTION_KEY is not set, so secrets cannot be stored.")
    who = _tenant_key()
    conn = get_connection()
    try:
        cur = conn.cursor()
        for name, value in clean.items():
            if value is None:
                if who is None:
                    cur.execute("DELETE FROM app_settings WHERE key = %s", (name,))
                else:
                    cur.execute("DELETE FROM app_settings WHERE key = %s AND tenant_id = %s", (name, who))
            else:
                secret = spec[name]
                stored = f.encrypt(value.encode()).decode() if secret else value
                cur.execute(
                    "INSERT INTO app_settings (key, value, is_secret, updated_at) VALUES (%s, %s, %s, now()) "
                    "ON CONFLICT (tenant_id, key) DO UPDATE SET value = EXCLUDED.value, "
                    "is_secret = EXCLUDED.is_secret, updated_at = now()",
                    (name, stored, secret))
        conn.commit()
        cur.close()
    finally:
        conn.close()
    invalidate()
    return sorted(clean)


def describe() -> List[Dict]:
    """Every settable name with its source. Secret values are never included."""
    spec = _spec()
    out = []
    for name in sorted(spec):
        current = get(name)
        item = {"name": name, "secret": spec[name], "is_set": bool(current), "source": source(name)}
        if not spec[name]:
            item["value"] = current
        out.append(item)
    return out


def invalid_names(updates: Dict[str, Optional[object]]) -> List[str]:
    """Names that would be rejected. Returns names only, never exception text."""
    spec = _spec()
    bad: List[str] = []
    for name, raw in updates.items():
        if name not in spec:
            bad.append(str(name)[:64])
            continue
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        try:
            _validate(name, raw)
        except ValueError:
            bad.append(name)
    return bad


def needs_encryption(updates: Dict[str, Optional[object]]) -> bool:
    spec = _spec()
    return any(spec.get(n) and v is not None and not (isinstance(v, str) and not v.strip())
               for n, v in updates.items())


def encryption_ready() -> bool:
    return _fernet() is not None
