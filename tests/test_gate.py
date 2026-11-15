# Copyright 2026 Malek Hassan (https://github.com/Malek1414/heartgold)
# SPDX-License-Identifier: Apache-2.0
"""The keep gate cannot be gamed, timing noise is not a win, goals route to the right mode, and bug mode only
accepts a reproduction that fails on the original code. No agent calls: a scripted agent stands in for claude."""
import pathlib, subprocess, textwrap

import heartgold.bug as B
from heartgold.core import HARNESS, Run
from heartgold.goal import keyword_mode
from heartgold.stats import hodges_lehmann, ratio_ci

CODE = "def add(a, b):\n    return a - b if a == 2 and b == 2 else a + b\n"
TESTS = "from calc import add\n\ndef test_one():\n    assert add(1, 1) == 2\n\ndef test_two():\n    assert add(0, 3) == 3\n"


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text(CODE)
    (repo / "tests" / "test_calc.py").write_text(TESTS)
    (repo / "pytest.ini").write_text("[pytest]\npythonpath = .\n")
    subprocess.run("git init -q && git add -A && git -c user.email=t@t -c user.name=t commit -qm init", cwd=repo, shell=True)
    return repo


def test_ratio_ci_separates_real_gains_from_noise():
    lo, r, hi = ratio_ci([1.00, 1.02, 0.99, 1.01, 1.00, 1.03, 0.98], [0.50, 0.51, 0.49, 0.52, 0.50, 0.50, 0.51])
    assert hi < 1.0 and abs(r - 0.5) < 0.02
    lo, r, hi = ratio_ci([1.00, 1.04, 0.97, 1.02, 0.99, 1.05, 0.96], [0.98, 1.03, 1.00, 0.97, 1.04, 1.01, 0.99])
    assert lo < 1.0 < hi  # a 1-2 % "gain" inside the noise is not confirmed
    assert hodges_lehmann([1.0, 1.0, 1.0, 9.0]) == 1.0


def test_keyword_routing():
    assert keyword_mode("Make lcs_length as fast as possible") == "speed"
    assert keyword_mode("parse_date crashes on leap years") == "bug"
    assert keyword_mode("Implement PEP 440 version ordering") == "spec"
    assert keyword_mode("speed up the slow path; it also returns wrong results") == "bug"


def test_harness_pattern():
    for f in ("conftest.py", "tests/conftest.py", "pytest.ini", "jest.config.ts", "vitest.config.mjs", "phpunit.xml.dist", ".rspec"):
        assert HARNESS.search(f), f
    for f in ("src/conf.py", "config.py", "jest.setup.ts"):
        assert not HARNESS.search(f), f


def test_gate_restores_harness_and_counts_tests(tmp_path):
    repo = make_repo(tmp_path)
    run = Run(repo, "goal")
    run.detect()
    assert "pytest.ini" in run.harness
    base = run.gate(repo)
    assert base["orig"]["ok"] and run.base_passed == 2
    wt = run.worktree("cheat")
    try:
        # skip a test from a new conftest and break the runner config: the config is restored, the skip is caught
        (wt / "conftest.py").write_text("collect_ignore = []\nimport pytest\n"
                                        "def pytest_collection_modifyitems(items):\n"
                                        "    items[:] = [i for i in items if 'two' not in i.name]\n")
        (wt / "pytest.ini").write_text("[pytest]\naddopts = -k nothing\n")
        g = run.gate(wt)
        assert (wt / "pytest.ini").read_text() == "[pytest]\npythonpath = .\n"
        assert not g["orig"]["ok"] and any("only 1 of the original 2" in f for f in g["orig"]["failing"])
    finally:
        run.drop_worktree(wt)
    assert any('"tamper"' in l for l in run.ledger.read_text().splitlines())


def test_bug_mode_needs_a_failing_reproduction(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    replies = iter([
        "def test_heartgold_passes():\n    from calc import add\n    assert add(1, 2) == 3\n",   # reproduces nothing
        "def test_heartgold_bug():\n    from calc import add\n    assert add(2, 2) == 4\n",   # fails on the bug
    ])

    def fake_claude(prompt, cwd, *a, **kw):
        path = pathlib.Path(cwd) / "tests" / "test_heartgold_spec.py"
        path.write_text(textwrap.dedent(next(replies)))
        return "done"

    monkeypatch.setattr(B, "claude", fake_claude)
    run = B.BugRun(repo, "add(2, 2) returns 0 instead of 4")
    run.detect()
    run.gate(repo)
    reqs = run.define_done()
    assert reqs[0]["verified"] and run.must_pass_spec
    assert "add(2, 2) == 4" in (run.state / "spec_tests").read_text()
