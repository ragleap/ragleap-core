# NTH principles: confidence earned through verification, and verified learning across instances

Status: **principles and design, not a claim about what exists today.** The AI court is library code that nothing calls yet (see ai-court.md); everything here is off by default, and this page says what we hold ourselves to and what is built toward it. These principles come from Antony, the founder of RagLeap. The method behind them is the nth agentic system: many specialist and worker agents on three sides (argument, criticism, judgement) that split the work (fission) and join it again (fusion), described in issues #2058 and #2079.

## Confidence earned through verification

NTH does not rely on generic AI disclaimers or on unsupported claims of confidence. The principle is:

- Every important conclusion must earn its confidence through evidence, independent verification, deterministic checks and adversarial examination.
- The system must challenge its own findings, expose contradictions, verify calculations, and keep the trace from the evidence to the conclusion.
- When the evidence supports a conclusion, NTH states it clearly and confidently.
- When the evidence does not support a conclusion, NTH names the exact limitation instead of inventing certainty. For a hard problem the honest result may be "cannot decide", with what was tried, the ranked possibilities and the data that would settle it.
- We do not ask people to trust an AI's confidence. We give them reasons they can verify.

**No assumption as proof. No calculation without verification. No conclusion without evidence.**

What exists toward it today, each as plain code with published tests: the proof gates that refuse a claim without a verified calculation or cited evidence (`core/court/proof.py`); the hash-chained proof log that anyone can replay (`core/court/prooflog.py`); critics who ask and advocates who must answer (`core/court/crossexam.py`); closure criteria that say when a package may be joined, from the case file and the log with the chain recomputed (`core/court/closure.py`); the honest stop that reports "cannot decide" with the exact list of what is missing (`core/court/package_flow.py`); brakes against junk, duplicate and runaway agents (`core/court/rods.py`); teams proposed from data, never hardcoded (`core/court/registry.py`); and a different strategy when stuck (`core/court/strategies.py`). Accuracy on a real case cannot be measured, because nobody knows the true answer, so the court measures how much was verified and how independent runs agree, and accuracy only on cases with known answers, published with the failures (issue #2000).

## Collective intelligence and verified learning across instances

The vision: one NTH instance should not have to rediscover what another has already proven. An instance that solves a problem shares what it learned without sharing what it saw. Other instances learn from that verified experience without access to the private information, check it themselves, adapt it to their own environment and contribute improvements back. This is a separate capability, federated knowledge exchange and privacy-preserving collective learning, recorded in issue #2197 and built in stages. Nothing is shared between instances today.

Sharing a generalised strategy is not the same as sharing an experience. A lesson therefore keeps its provenance: where it came from, what was tested, where it works, and where it may fail.

### Mandatory safety principles

1. **No raw-data sharing.** Private documents, conversations, customer data, credentials and proprietary source code stay local unless explicitly authorised.
2. **Opt-in participation.** Each deployment controls what it shares and what it receives.
3. **Independent verification.** A lesson is never trusted because another NTH system produced it.
4. **Poisoning protection.** Malicious or incorrect lessons are detected, quarantined and rejected.
5. **Human approval.** Publishing sensitive knowledge and any high-impact change need approval.
6. **Rollback.** Every adopted lesson is versioned, traceable and reversible.
7. **Local validation.** A solution that works in one environment is tested in another before it is adopted.

### Learning never rewrites the safety boundary

NTH does not silently rewrite its own safety rules, permissions or core execution logic. Learning improves strategies and approved capabilities (the entries of the registries); the deterministic safety boundaries stay enforced and change only through reviewed code: the approval gate, the permissions, the limits of the control rods, the proof gates and the sandbox. A lesson is data; it is never code and never authority.

### The life of a lesson

A lesson is proposed, quarantined, validated on the receiver's own cases with the failures recorded, approved by a person, adopted at a version, watched, and rolled back if results get worse. A network between instances comes last, only after a security review, and is never on by default. Whether instances ever share is a decision for the maintainers.

## Any job, nothing hardcoded

People can give the system any job: a crime case, a research question, a market analysis, a medical or an engineering problem. No subject is written into the code. The team for a job is proposed from a registry of templates (issue #2085), a domain profile in data sets what may be produced and the hard limits that nothing can change (issue #2198), and how a hard problem is attacked is a strategy in data (issue #2157). New kinds of jobs are new entries, reviewed in a pull request. Nothing here is financial, medical or legal advice, and a result of the court is a research aid and not a finding of fact.
