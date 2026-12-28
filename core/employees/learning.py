"""Write path: every learn_from_* entry point + auto_learn_from_all, ported from skill_context.py."""
import logging

from core.action_result import result_for_storage
from core.employees import memory, profile
from core.employees._db import get_connection

logger = logging.getLogger(__name__)


def record_role_memory_outcome(memory_ids, success: bool, weight: float = 0.05):
    """
    Closes the loop on outcome-weighted memory: call once the real
    outcome of a role-generated response is known (conversation
    resolved well / owner approved an autonomous action / vs. the
    opposite). Reinforces or decays the specific memory entries that
    were retrieved to produce that response, via chat.ask()'s
    returned role_memory_ids -- so future retrieval for this role
    naturally favors what has actually worked.

    This does not change any model weights and is not learning in
    the training sense -- it is an adaptive importance signal on top
    of the existing retrieval system.
    """
    if not memory_ids:
        return 0
    delta = weight if success else -weight
    return memory.reinforce_memories(memory_ids, delta)


def learn_from_owner_instruction(instruction_text: str):
    if not instruction_text or len(instruction_text.strip()) < 10:
        return
    memory.write_learned_skill(
        text="OWNER INSTRUCTION (always follow this): " + instruction_text.strip(),
        tags=["owner_instruction", "core", "business"], importance=1.0,
        source="owner", permanent=True,
    )
    auto_learn_from_all()


def learn_from_conversation(channel, user_message, ai_reply, resolved=True, score=0.7):
    if not resolved or score < 0.5:
        return
    text = (f"[{channel.upper()} INTERACTION — score {score:.1f}]\n"
            f"Customer said: {user_message[:300]}\nAI replied: {ai_reply[:300]}")
    memory.write_learned_skill(text=text, tags=["learned_pattern", "interaction", channel, "comms"],
                                importance=min(score, 0.85), source="conversation")


def learn_from_owner_approval(action_type, action_detail, outcome, approved: bool = True):
    """
    Records the owner's real approve/reject decision on a proposed
    autonomous action as a learned skill. Rejections are recorded
    distinctly (not mislabeled as approvals) - this is the raw
    material a future auto-improvement loop over autonomy_log
    rejections would read from (Issue #258 / pending item #6),
    and on its own already lets retrieval surface "the owner
    rejected this kind of action before" as context for a role
    considering a similar action again.
    """
    outcome = result_for_storage(action_type, outcome)
    if action_type == "preview_change":
        # The first line is the path; never learn the proposed replacement text.
        action_detail = result_for_storage(action_type, action_detail)
    if approved:
        text = f"OWNER APPROVED ACTION [{action_type}]: {action_detail[:300]}\nOutcome: {outcome[:200]}"
        tags = ["learned_pattern", "approval", "owner_approved", action_type]
    else:
        text = f"OWNER REJECTED ACTION [{action_type}]: {action_detail[:300]}\nReason/outcome: {outcome[:200]}"
        tags = ["learned_pattern", "approval", "owner_rejected", action_type]
    memory.write_learned_skill(text=text, tags=tags, importance=0.95, source="owner_approval", permanent=True)


def learn_from_integration_action(integration_name, action, result):
    text = f"INTEGRATION ACTION: {integration_name} — {action[:150]}\nResult: {result[:200]}"
    memory.write_learned_skill(text=text, tags=["integration", "operations", "process", "capability"],
                                importance=0.75, source="integration")


def auto_learn_from_all():
    try:
        prof = profile.get_profile()
        parts = []
        if prof.get("description"):
            parts.append("BUSINESS DESCRIPTION (owner-defined):\n" + prof["description"])
        if prof.get("products_services"):
            parts.append("PRODUCTS / SERVICES:\n" + prof["products_services"])
        if prof.get("target_customers"):
            parts.append("TARGET CUSTOMERS:\n" + prof["target_customers"])
        if prof.get("working_hours"):
            parts.append("WORKING HOURS: " + prof["working_hours"])
        if prof.get("location"):
            parts.append("LOCATION: " + prof["location"])
        if prof.get("tone_preference"):
            parts.append("COMMUNICATION TONE: " + prof["tone_preference"])
        if prof.get("primary_language"):
            parts.append("PRIMARY LANGUAGE: " + prof["primary_language"])
        if prof.get("owner_instructions"):
            parts.append("OWNER INSTRUCTIONS (always obey these):\n" + prof["owner_instructions"])

        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT text FROM chunks ORDER BY created_at DESC LIMIT 15")
            chunk_texts = [row[0][:200] for row in cur.fetchall() if row[0]]
            if chunk_texts:
                parts.append("FROM UPLOADED DOCUMENTS:\n" + "\n---\n".join(chunk_texts[:8]))
            try:
                cur.execute("SELECT name FROM data_sources WHERE is_active = true")
                names = [row[0] for row in cur.fetchall()]
                if names:
                    parts.append("ACTIVE INTEGRATIONS: " + ", ".join(names))
            except Exception as e:
                logger.debug(f"data_sources read error (non-fatal): {e}")
            cur.close()
        finally:
            conn.close()

        recent = memory.tag_search(["learned_pattern", "approval", "lead", "mail", "voice"], top_k=10)
        recent = [r for r in recent if r.get("importance", 0) >= 0.75]
        if recent:
            learned_texts = [r.get("summary") or r["text_content"][:150] for r in recent]
            parts.append("RECENTLY LEARNED:\n" + "\n".join(learned_texts))

        if not parts:
            return
        learned_text = "\n\n".join(parts)
        profile.save_auto_learned(learned_text)
        memory.write_learned_skill(text=learned_text[:2000], tags=["business", "identity", "auto_learned", "core"],
                                    importance=0.95, source="auto_learn", permanent=True, force_update=True)
    except Exception as e:
        logger.error(f"auto_learn_from_all error: {e}")
