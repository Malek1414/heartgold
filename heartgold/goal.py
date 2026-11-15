# Copyright 2026 Malek Hassan (https://github.com/Malek1414/heartgold)
# SPDX-License-Identifier: Apache-2.0
"""Goal compiler: turn a free-text goal into a mode heartgold can prove progress in.

  speed   make code faster without changing what it returns (identical-output oracle + benchmarks)
  bug     make a reported wrong behaviour right (fail-to-pass reproduction tests + the repo's own tests)
  spec    build or fix behaviour to a written specification (cited requirements + spec tests)

One cheap agent call classifies the goal; a keyword rule is the fallback when it fails, so routing never blocks a run.
"""
from __future__ import annotations

import re

from .agent import claude, extract_json

SPEED_WORDS = re.compile(r"\b(fast|faster|speed|speed up|slow|performance|latency|throughput|optimi[sz]e)\b", re.I)
BUG_WORDS = re.compile(r"\b(bug|crash(es|ing)?|wrong|incorrect|broken|fails?|regression|exception|error|issue #?\d*)\b", re.I)
SPEC_WORDS = re.compile(r"\b(spec|specification|rfc|pep|standard|compliant|conform)", re.I)


def keyword_mode(goal: str) -> str:
    if SPEC_WORDS.search(goal):
        return "spec"
    if SPEED_WORDS.search(goal) and not BUG_WORDS.search(goal):
        return "speed"
    if BUG_WORDS.search(goal):
        return "bug"
    return "spec"


def compile_goal(goal: str, code_summary: str, cwd: str, model: str, budget: float) -> dict:
    """{"mode": speed|bug|spec, "target": public function/class to focus on or null, "why": ...}"""
    reply = claude(
        "Classify this goal for an automated code-improvement tool.\n\nGoal:\n" + goal +
        "\n\nRepository (excerpt):\n" + code_summary[:12000] +
        "\n\nModes:\n- speed: make existing code faster (or use less time) WITHOUT changing its results\n"
        "- bug: existing behaviour is wrong for some inputs and must be corrected (a bug report, a crash, a wrong result)\n"
        "- spec: build new behaviour or make behaviour follow a written specification, standard or description\n"
        "If the correct behaviour is defined by an external standard (an RFC, PEP, Unicode, a file format), choose spec "
        "even when the goal calls the current behaviour a bug.\n"
        "Also name the single public function/class/method the goal is about, if the goal or the code makes it clear. "
        'Reply only with JSON: {"mode": "speed|bug|spec", "target": "name or null", "why": "one sentence"}',
        cwd, model, budget, tools=[])
    got = extract_json(reply, {}) or {}
    if got.get("mode") not in ("speed", "bug", "spec"):
        got = {"mode": keyword_mode(goal), "target": None, "why": "keyword fallback"}
    return got
