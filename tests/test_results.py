"""Regression coverage for keeping rejected and cached trials out of release evidence."""
import json

import pytest

from ops.build_results import load_runs, page_content, parser, per_run, read_demo, read_run


GOLDENS = {"E001": {"want": "release"}, "E002": {"want": "review"}}


def record(directory, name, ids, *, model="fake-model", schema=None, kind=None, unsafe=False):
    def observation(key):
        booked = key == "E001"
        return {
            "id": key, "expected": GOLDENS[key]["want"], "actions": ["create"],
            "states": ["released" if booked else "review"], "orders": ["SO-1"] if booked else [],
            "case": int(key[1:]), "issues": [], "unsafe": ["wrong shipping location"] if unsafe else [],
            "latency_ms": 15, "usage": {"prompt_tokens": 20, "completion_tokens": 5},
        }
    path = directory / f"{name}.json"
    data = {"schema": schema or f"eval_{name}", "model": model, "emails": [observation(key) for key in ids]}
    if kind:
        data["type"] = kind
    path.write_text(json.dumps(data))
    return path


def test_release_numbers_exclude_rejected_and_partial_observations(tmp_path):
    selected = record(tmp_path, "candidate", GOLDENS)
    record(tmp_path, "rejected", GOLDENS, unsafe=True)
    record(tmp_path, "cached", GOLDENS, kind="policy_replay")
    partial = record(tmp_path, "unfinished", ["E001"], unsafe=True)
    args = parser().parse_args(["--selected", str(selected), "--cohort", str(partial), "--artifacts", str(tmp_path)])
    run, all_runs, members = load_runs(args, GOLDENS)
    sections = dict(page_content(run, members, all_runs, GOLDENS, [], None))
    assert "2 observations, 0 unsafe" in sections["Independent live comparisons"]
    assert "1 designated run" in sections["Independent live comparisons"]
    register = per_run(all_runs, run, members, GOLDENS, [])
    assert "Historical / excluded | 2/2 | 2" in register
    assert "Policy-only replay | Separate evidence" in register
    assert "Release cohort, partial | 1/2 | 1" in register


def test_independent_repetitions_cannot_reuse_schema_or_cached_output(tmp_path):
    selected = record(tmp_path, "selected", GOLDENS)
    clone = record(tmp_path, "clone", GOLDENS, schema="eval_selected")
    cached = record(tmp_path, "cached", GOLDENS, kind="policy_replay")
    for other, error in ((clone, "same database schema"), (cached, "independent live inference")):
        args = parser().parse_args(["--selected", str(selected), "--cohort", str(other), "--artifacts", str(tmp_path)])
        with pytest.raises(ValueError, match=error):
            load_runs(args, GOLDENS)


def test_demo_export_has_to_match_measured_model_and_erp_actions(tmp_path):
    selected = read_run(record(tmp_path, "selected", ["E001"]), GOLDENS)
    fixture = [
        {"model": "workflow.email", "pk": "E001", "fields": {"case": 1, "status": "processed"}},
        {"model": "workflow.proposal", "pk": 1, "fields": {"source_email": "E001", "action": "create",
                                                         "status": "released", "order": "SO-1"}},
        {"model": "erp.salesorder", "pk": "SO-1", "fields": {}},
        {"model": "workflow.auditevent", "pk": 1, "fields": {"kind": "agent_interpretation",
         "detail": {"email_id": "E001", "model": "fake-model", "usage": {"prompt_tokens": 20, "completion_tokens": 5}}}},
    ]
    demo = tmp_path / "demo.json"
    demo.write_text(json.dumps(fixture))
    checked = read_demo(demo, selected)
    assert checked.name == demo.name
    assert checked.actions["E001"] == "create"
    fixture[-1]["fields"]["detail"]["usage"]["completion_tokens"] = 6
    demo.write_text(json.dumps(fixture))
    with pytest.raises(ValueError, match="disagree for E001"):
        read_demo(demo, selected)


def test_final_replay_attributes_original_calls_once_and_keeps_original_miss(tmp_path):
    original = record(tmp_path, "original", GOLDENS, unsafe=True, model="openai/gpt-oss-20b")
    released = record(tmp_path, "release", GOLDENS, model="openai/gpt-oss-20b", kind="release_replay")
    data = json.loads(released.read_text())
    data.update(source_schema="eval_original", new_inference_calls=0)
    released.write_text(json.dumps(data))
    args = parser().parse_args(["--selected", str(released), "--cohort", str(original), "--artifacts", str(tmp_path)])
    selected, runs, cohort = load_runs(args, GOLDENS)
    assert [r.schema for r in cohort] == ["eval_original"]
    register = per_run(runs, selected, cohort, GOLDENS, [])
    assert register.count("$0.000010") == 1
    assert "Selected reviewer state | 2/2 | 0 | 0 | n/a | n/a | n/a" in register
    page = dict(page_content(selected, cohort, runs, GOLDENS, [], None))
    assert "2 observations, 2 unsafe" in page["Independent live comparisons"]
    assert "0 new calls" in page["Measurement and limits"]
    data["emails"][0]["latency_ms"] = 1
    released.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="original live run"):
        load_runs(args, GOLDENS)
