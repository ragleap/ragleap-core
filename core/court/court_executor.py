"""Run the court itself on benchmark cases: an executor for experiments.run_experiment.

It takes the callbacks of roles.build (or any host callbacks of the same shape) and plays each case through run.run_case.
It writes a real case to the database, so use a test database. No network and no keys here.
"""
from core.court import abstention_report, counterevidence, ledger, run
from core.court.experiment_errors import QuestionTooLong

ROLES = ("think", "answer", "criticise", "defend", "relevance")


def make(callbacks, engine_check=True, comparison=None):
    """executor(case_input, config), or None when a callback is missing."""
    if not isinstance(callbacks, dict) or not all(callable(callbacks.get(name)) for name in ROLES) or type(engine_check) is not bool:
        return None

    if comparison is not None and (type(comparison) is not counterevidence.SyntheticComparison or not engine_check):
        return None

    def court(case_input, config):
        rules = case_input.get("rules_of_proof") or ""
        problem = case_input["question"]
        # Match the run loop's stripped-length bound, but do not truncate or
        # create a ledger case for a question that cannot enter the run.
        if isinstance(problem, str) and len(problem.strip()) > run.MAX_TEXT:
            raise QuestionTooLong("question_too_long")
        told = " Rule of proof: " + rules if rules else ""           # for the models only: the run takes a short problem

        def think(asked, evidence, feedback):
            return callbacks["think"](asked + told, evidence, feedback)
        made = ledger.create_case(case_input["title"], case_input["question"], rules, case_input.get("token_budget", 0), "benchmark")
        if not made["ok"]:
            raise RuntimeError("case not created")
        case_id = made["case"]["id"]
        for item in sorted(case_input["evidence"], key=lambda e: (len(e["ref"]), e["ref"])):
            added = ledger.add_evidence(case_id, item["content"], item["kind"], item["source"], item["reliability"], "benchmark")
            if not added["ok"] or added["ref"] != item["ref"]:       # the scorer compares refs, so they must be the case's own
                raise RuntimeError("evidence not added under its ref")
        last = {}

        def answer(question, evidence, reasons):
            got = callbacks["answer"](question + told, evidence, reasons)
            if question == problem and isinstance(got, dict):
                last.clear()
                last.update(got)
            return got

        out = run.run_case(case_id, problem, think, answer, criticise=callbacks["criticise"], defend=callbacks["defend"],
                           relevance=callbacks["relevance"], final=True, engine_check=engine_check, comparison=comparison)
        if not out["ok"]:
            raise RuntimeError("the run stopped")
        if comparison is not None:
            reply = {"verdict": out["verdict"], "answer": out["answer"]}
            if reply["verdict"] == "cannot decide":
                reply["trace"] = abstention_report.stop_trace(out)
            return reply
        value = last.get("value")
        if isinstance(value, str) and "{c" in value and isinstance(last.get("text"), str):
            value = run._work_out(dict(last))[0].get("value")        # the same sums the run did, never the model's own
        value = value.strip() if isinstance(value, str) else ""
        closed = out["state"] == "closed" and value != "" and value.lower() != "cannot decide" and "{c" not in value
        reply = {"verdict": "proven" if closed else "cannot decide", "answer": value if closed else None}
        if not closed:
            reply["trace"] = abstention_report.stop_trace(out)
        return reply

    return court
