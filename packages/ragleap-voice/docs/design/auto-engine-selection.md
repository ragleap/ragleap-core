# Automatic engine selection: the rules as they are (2026-12-08)

Status: records what the code does and why; no behaviour changes with this note. Read from api.py, synth.py, registry.py and test_auto_routing.py on 2026-12-08.

## The rules today
- engine="auto" asks the registry for the built-in engines of the right kind that declare the language (Registry.auto_candidates), ordered by name, and takes the first. Third-party engines are never candidates; they run only when the caller names them.
- Verification is checked after the pick, in _resolve_models. If the picked engine's model is not verified, the call is refused with ModelNotVerifiedError and the hint to pass allow_unverified=True. With allow_unverified=True it runs, and the result's notes say that an unverified model was used.
- There is no fall-through: when the first pick is refused, no other engine is tried. This is pinned on purpose by test_auto_uses_the_first_by_name_and_refuses_it_when_unverified_without_trying_another. A silent fall-through would change which model answers without the result saying so.
- Recognition with no language given picks the first engine by name that can detect the language. It does not use auto_candidates.
- There is no routing table. registry.py says ranking by a table comes in a later change.

## What is registered by default
Two engines: whisper (speech to text, 31 declared languages) and parler (text to speech, six declared languages: hi, ta, te, ml, kn, en). The model of parler is not verified, so automatic synthesis refuses unless allow_unverified=True; this is intended. Other engines in the package (zonos3 and the sherpa engine) are not exported and must not be registered by default: with automatic selection by name, an unverified engine could be picked for a language and then refused.

## Guards in the tests (test_default_registry.py)
- The default registry holds exactly whisper and parler.
- No default engine is third-party.
- No engine with zonos or sherpa in its name is registered by default.
- No language is declared by two default engines of the same kind. This is the point at which ordering by name would decide silently which model answers. When a second engine for the same kind and language is meant to be registered, this test fails, and a routing design (below) has to come first.

## When a routing design is needed
When two default engines of one kind declare the same language. Open questions for that design: the order (a table, a measured result, or the caller's preference); whether a refusal of the first pick may ever fall through to the second, and how the result would say which one answered; how a verified engine is preferred over an unverified one without hiding that choice; how the language-free path chooses.

## Not decided
Whether the tie-break by name stays once a table exists. Whether the refusal message should name the other eligible engines.

Read again on 2026-12-20 (engine.py capabilities of each engine file, test_default_registry.py): the guard against registering the sherpa and zonos3 engines by default is a name check ("zonos" or "sherpa" in the engine name). The sherpa engine declares hi, ta, te, ml and kn for speech to text, and the Whisper engine declares none of them, so if the sherpa engine were registered under another name it would pass the other guards (the language-clash test would not fire) and automatic recognition for those languages would pick it and then refuse it for lack of verification unless allow_unverified=True. That is a refusal, not a silent use of an unverified model, but it changes what engine=auto does for those languages. A guard that does not depend on the name (for example one that lists the expected default engines by their module) would close it; it is not added here because parler is registered by default with an unverified model on purpose, so a rule about unverified models in the default registry needs a decision first.
