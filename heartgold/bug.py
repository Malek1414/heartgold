# Copyright 2026 Malek Hassan (https://github.com/Malek1414/heartgold)
# SPDX-License-Identifier: Apache-2.0
"""Bug mode: reproduce first, then fix, and keep a fix only if it turns the reproduction green.

Reproduction-test-first is what the strongest issue-fixing systems do (Agentless, Otter, Issue2Test): a test that
fails on the current code for the reason the report gives turns "fix the bug" into a checkable goal. A test that
already passes on the current code reproduces nothing, and a test that does not compile proves nothing, so a
reproduction counts only if it runs and FAILS on the original code (fail-to-pass); the repo's own tests must keep
passing (pass-to-pass). The rest of the pipeline is spec mode: several candidates, differential testing, a judge.
"""
from __future__ import annotations

import shutil

from .agent import claude
from .core import Run


class BugRun(Run):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.must_pass_spec = True

    def define_done(self):
        wt = self.worktree("repro")
        feedback, ok = "", False
        for attempt in range(2):
            claude(
                f"Bug report:\n{self.goal}\n\nRead the code, find where this bug comes from, and write reproduction tests "
                f"with {self.lang.framework} ({self.lang.naming('spec')}). Each test calls the public API the way a "
                "user would and asserts the CORRECT behaviour the report asks for, so it FAILS on the current code "
                "with an assertion failure (not a compile or import error). Cover the reported case plus 2-4 close "
                "variants of it (other inputs that hit the same root cause), and nothing unrelated. Do NOT fix the bug "
                "and do not change any other file" + (" except the build file that registers the tests"
                if self.lang.name in ("cpp", "swift") else "") + f". Check with: {self.lang.run_kind('spec')}" + feedback,
                wt, self.model, self.slice(0.08))
            r = self.tests(wt, cmd=self.lang.run_kind("spec")) if (wt / self.spec_test).exists() else None
            ok = bool(r and r["failed"] > 0)
            self.log("bug.repro", attempt=attempt, written=r is not None, passed=r and r["passed"], failed=r and r["failed"])
            if ok:
                break
            feedback = ("\n\nYour previous tests did not reproduce the bug: " +
                        ("no test file was written." if r is None else
                         f"{r['passed']} passed and {r['failed']} failed on the CURRENT code. Output:\n{r['tail'][-1500:]}") +
                        "\nRewrite them so they run and fail on the current code because of this bug.")
        if ok:
            shutil.copy(wt / self.spec_test, self.state / "spec_tests")
        else:
            self.must_pass_spec = False  # no reproduction: fall back to the repo's own tests as the only gate
        self.drop_worktree(wt)
        return [{"id": "BUG", "text": self.goal, "verified": ok}]
