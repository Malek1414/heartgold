# Copyright 2026 Malek Hassan (https://github.com/Malek1414/heartgold)
# SPDX-License-Identifier: Apache-2.0
"""Checks that did not run are never reported as passed, and a speed run without a working timing stops before it
spends anything on attempts. No agent calls: a scripted agent stands in for claude."""
import json, subprocess

import pytest

import heartgold.core as C
from heartgold.core import Run, SpeedRun
from heartgold.metric import MetricRun


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    subprocess.run("git init -q && git add -A && git -c user.email=t@t -c user.name=t commit -qm init", cwd=repo, shell=True)
    return repo


def events(repo):
    return [json.loads(x) for x in (repo / ".heartgold" / "ledger.jsonl").read_text().splitlines()]


def test_given_test_command_runs_without_recognised_test_files(tmp_path):
    repo = make_repo(tmp_path)
    run = Run(repo, "goal", test_cmd="echo ran >> .heartgold/ran; exit 1")
    run.detect()
    assert run.orig_tests == []
    g = run.gate(repo)
    assert not g["orig"]["ok"] and (repo / ".heartgold" / "ran").exists()


def test_metric_mode_runs_the_given_test_command(tmp_path):
    repo = make_repo(tmp_path)
    run = MetricRun(repo, "goal", "echo '{\"m\": 1}'", "echo '{\"m\": 1}'", "m", test_cmd="exit 1")
    run.detect()
    assert not run.measure(repo)["tests"]


def test_no_tests_is_said_out_loud(tmp_path):
    repo = make_repo(tmp_path)
    run = Run(repo, "goal")
    run.detect()
    assert run.gate(repo)["orig"]["ok"]  # nothing to fail, so a run is still possible...
    assert any(e["event"] == "no_tests" for e in events(repo))
    assert run.tests_label(True) == "none (no tests ran)"  # ...but it is never called a pass
    run = Run(repo, "goal", test_cmd="true")
    run.detect()
    assert (run.tests_label(True), run.tests_label(False)) == ("pass", "FAIL")


def bench_writer(calls, *versions):
    """A scripted benchmark writer: each call writes the next version."""
    def agent(prompt, cwd, *a, **kw):
        calls.append(prompt)
        repo_state = next(p for p in prompt.split() if p.endswith("bench_auto.py`") or p.endswith("bench_auto.py"))
        with open(repo_state.strip("`"), "w") as f:
            f.write(versions[len(calls) - 1])
        return ""
    return agent


def test_broken_generated_benchmark_is_repaired_once(tmp_path, monkeypatch):
    repo, calls = make_repo(tmp_path), []
    monkeypatch.setattr(C, "claude", bench_writer(calls, "raise KeyError('choice')\n", "print(0.5)\n"))
    run = SpeedRun(repo, "goal")
    run.detect()
    assert len(calls) == 2 and "KeyError: 'choice'" in calls[1]
    assert run.bench_cmd and run.bench(repo) == 0.5


@pytest.mark.parametrize("bench_cmd", [None, "exit 1"])
def test_speed_run_stops_without_a_timing(tmp_path, monkeypatch, bench_cmd):
    repo, calls = make_repo(tmp_path), []
    monkeypatch.setattr(C, "claude", bench_writer(calls, *["raise KeyError('choice')\n"] * 2))
    monkeypatch.setattr(SpeedRun, "oracle", lambda self: pytest.fail("spent money without a timing"))
    run = SpeedRun(repo, "goal", bench_cmd=bench_cmd)
    assert run.run() is False
    assert events(repo)[-1]["event"] == "speed.stopped"
    assert "NOT merged" in (repo / ".heartgold" / "report.md").read_text()
