# R5 — Turning any improvement goal into a measurable, provable objective (+ strongest 2026 competitors)

Scope: how systems compile "fix a bug / reduce memory / cut bundle size / reduce flaky tests / improve a
lint score / harden security / refactor" into an objective + guard metric; memory/allocation measurement
across languages; multi-objective keep rules (Pareto, guards, no-regression gates); and a 2026 competitor
scan of "self-improving codebase" tools. Cross-checked against heartgold's actual code
(`heartgold/__main__.py`, `heartgold/core.py`, `heartgold/metric.py`, `heartgold/lang.py`, `heartgold/diff.py`).

Confirmed ground truth about heartgold before researching: mode selection in `__main__.py` is a single regex
(`SPEED_WORDS.search(goal) and has_bench and re.search(r"(only goal|as fast as possible)", goal, re.I)`) —
anything else, including every bug-fix/memory/bundle-size/flaky-test/lint/security goal, falls into generic
spec `Run`. `Run.bench()` in `core.py` hardwires "last stdout line = a float number of **seconds**"; there is
no memory, allocation, or bundle-size measurement anywhere in the codebase. `MetricRun`'s guard-metric check
(`heartgold/metric.py`, `--also`) is a **strict zero-tolerance** "must not drop at all" rule, not a tolerance
band. `SpeedRun.objective()` is **scalar minimax** (`max(ratios)`), not a true multi-objective/Pareto keep
rule. These four facts are the baseline every finding below is measured against.

---

## 1. Goal-to-metric compilation (NL goal → objective + guard)

### 1.1 autoresearch_fork — explicit goal/scope/metric wizard + first-class `Guard:` field
- **Source**: autoresearch_fork README, github.com/Longhuiberkeley/autoresearch_fork, 2026 (sibling:
  github.com/tianfangyin/Bilevel-Autoresearch-fork-20260409; upstream github.com/uditgoenka/autoresearch,
  already known to heartgold — this is a *different* fork, not the fork-and-flush mechanism already used).
- **Mechanism**: Generalizes the Karpathy-style "one metric, constrained scope, fast verification, automatic
  rollback" loop to any domain. Adds a **Setup Phase** that heartgold lacks entirely: `/autoresearch:plan` is
  an interactive Goal → Scope → Metric → Verify wizard; `/autoresearch:probe` runs 8 adversarial personas
  against the goal + codebase until "net-new constraints saturate," emitting a ready-to-run config. It has a
  first-class **`Guard: <command>`** field — "optional safety net — must pass for changes to be kept" —
  separate from the optimization metric (e.g. `Guard: npm test`). A routing table maps goal phrasings to
  presets: "reduce bundle size / improve test coverage / any metric" → `/autoresearch` directly; "don't know
  what metric to use" → `/autoresearch:plan`; "run a security audit" → `/autoresearch:security`
  (STRIDE+OWASP+red-team); "fix all errors (tests, types, lint)" → `/autoresearch:fix`.
- **CONCRETE change to heartgold**: Replace the regex mode-picker in `heartgold/__main__.py` with a cheap
  pre-run compile step: a new `compile_goal()` function (new module `heartgold/compile.py`), called from
  `Run.run()`/`main()` before `detect()`. One `claude -p` call takes the goal + a repo skeleton and returns
  JSON: `{objective_metric, direction, guard_metrics: [...], mode_hint, acceptance_check}`. This single call
  decides mode (speed / memory / bug-fix / bundle-size / flaky-test / lint / security) instead of a regex.
  Mirror the fork's `Guard:` field as a first-class `self.guards: list[str]` on `Run` that every candidate
  must still satisfy regardless of which metric is optimized — generalizing the existing "every candidate
  must match the probe oracle" rule from speed mode to all modes. Cost: ~1 extra Sonnet call (~$0.02–0.05,
  a few seconds), paid once per run.
- **Confidence**: high — most directly transferable mechanism found for the brief's named weakness
  ("general goals ... are not first-class").

### 1.2 Factory AI — Validator/Implementor "wall" + ProgramBench black-box oracle
- **Source**: Factory AI, "What It Takes for Coding Agents to Complete Large Software Tasks" (factory.ai
  blog, 2026); "Code Droid Technical Report" (June 2024, factory.ai/news/code-droid-technical-report).
- **Mechanism**: ProgramBench gives each task a reference program as a black-box oracle (executable but
  never readable) plus partial docs; agent must reproduce observable behavior against a hidden behavioral
  suite. A single self-assessing agent stopped early and badly undershot (GDAL 36% behavioral parity, 7-Zip
  54%, DuckDB 34% — it self-certified "done" with budget left). A three-role system — a **Validator** builds
  a weighted "completion standard" (behavior inventory + test corpus) *before* implementation starts, in a
  session the **Implementor** never sees; an **Orchestrator** judges real failures — reached GDAL 90%, 7-Zip
  95%, DuckDB 80%, at 14x the credits and 13x the wall-clock for GDAL.
- **CONCRETE change to heartgold**: heartgold already has half of this wall (`SpeedRun.oracle()` records
  original-code behavior candidates never see during generation). Add the missing half for non-speed goals:
  before `implement()` is called in `Run.run()` (`core.py`), run `write_spec_tests(reqs)` from a **separate**
  `claude -p` session (fresh context, not shared with the implementer's session), and never let `implement()`
  see the generated test file's path/contents until after submission. This also validates heartgold's
  existing choice to never let an agent self-certify completion — Factory's data argues strongly against
  trusting agent self-report for bug-fix/lint/security goals specifically. Cost: +1 claude -p call/run
  (~$0.05–0.15).
- **Confidence**: high for "author acceptance checks from a session the implementer can't see"; medium on
  whether a full 3-role wall fits heartgold's $3 budget (Factory's experiment used 13–14x more budget).

### 1.3 Devin — traffic-light pre-flight confidence score
- **Source**: Cognition, "Devin 2.1" (cognition.ai/blog/devin-2-1); "Verifying Agentic Development at Scale"
  (Cognition eng blog, 2026).
- **Mechanism**: Devin 2.1 shows a 🟢/🟡/🔴 confidence score for whether it can complete a task, computed
  early from codebase context; 🟢 tasks are reported **2x** as likely to merge as 🔴. Low confidence triggers
  clarifying questions instead of a silent attempt. Separately, Devin can replay its own change via
  computer-use in a VM and record the verification run as an inspectable artifact.
- **CONCRETE change to heartgold**: Add a cheap pre-flight confidence gate (inside the new `compile_goal()`
  step) that flags under-specified goals before spending the $3 budget — e.g. "no bench.py and goal is about
  memory: can't verify without an allocation probe." On low confidence, ask for a `--bench-cmd` override or
  fall back to a cheaper/safer mode rather than silently falling through to generic spec mode. Cost: ~$0.02,
  no change to verification rigor itself.
- **Confidence**: medium — cheap waste-prevention, not a rigor improvement.

### 1.4 OpenAI Codex / SWE-RL — verifiable-reward training caveats (supporting evidence, not a heartgold mechanism)
- **Source**: OpenAI, "Introducing Codex" (openai.com/index/introducing-codex, May 2025) — SWE-bench Verified
  72.1% pass@1 / 83.8% pass@8, trained via RL on the edit→run-tests→react loop as a deterministic reward
  signal. Wei et al., "SWE-RL" (arXiv:2502.18449, 2025; github.com/facebookresearch/swe-rl) — trains via a
  **rule-based reward = diff similarity to the oracle PR patch**, no execution needed at training time; 41.0%
  solve rate on SWE-bench Verified, paired with "Agentless Mini" at inference.
- **Mechanism**: Both are model-*training* techniques, not runtime pipeline mechanisms. The actionable
  caveat, stated explicitly in coverage of Codex's training: "RL on tests teaches the model to satisfy tests
  — a thin suite gives it almost nothing to optimize against."
- **CONCRETE change to heartgold**: Not directly portable (heartgold orchestrates `claude -p`, it doesn't
  train models). Actionable takeaway: add a cheap thoroughness heuristic after `write_spec_tests()`/probe
  generation — flag (log + reduce confidence) runs whose generated test/probe touches too few lines/branches
  of the changed code, a cheap guard against "passes a thin suite" false positives. SWE-RL's diff-similarity
  reward is a legitimate *fallback* signal (score candidate diffs against each other structurally) for goals
  with no executable oracle at all, but is low direct applicability to heartgold's architecture otherwise.
- **Confidence**: low–medium — reinforces validating heartgold's own generated tests rather than importing a
  technique wholesale.

### 1.5 Agentless — reproduction-test-first bug-fix recipe (full detail in §2; summary here)
- **Source**: Xia, Deng, Dunn, Zhang, "Agentless: Demystifying LLM-based Software Engineering Agents,"
  arXiv:2407.01489, 2024/2025; github.com/OpenAutoCoder/Agentless.
- **Mechanism**: localize → generate multi-sample diffs → **validate**: (1) generate reproduction tests that
  print "Issue reproduced"/"Issue resolved" markers; (2) filter by fewest regression failures; (3) among
  survivors, require "Issue resolved"; fall back to regression-count alone if no patch satisfies the
  reproduction test; (4) re-rank via majority vote on AST-normalized diffs. 32.00% resolved (96/300) on
  SWE-bench Lite at $0.70/instance — highest at the time, agent-based or not. Also produced SWE-bench Lite-S,
  a filtered variant removing ~19% of instances with leaked ground-truth or misleading issue text.
- **CONCRETE change / Confidence**: see §2 (BugRun design) — this is the clearest, most portable mapping onto
  heartgold's existing speed-mode machinery (probe-oracle, multi-candidate, repair rounds), retargeted at bug
  reports. **High confidence.**

---

## 2. Reproduction tests for bug fixes (closing "bug fixes are not first-class")

### 2.1 Issue2Test — context → generate → runtime-refine loop
- **Source**: arXiv:2503.16320 (2025), github.com/test-generation/issue2test.
- **Mechanism**: Three phases — (1) understand the issue + gather context, (2) generate a candidate
  reproduction test, (3) iteratively refine using **runtime feedback** (actually execute against the pre-fix
  code; use the failure/pass signal to repair it). On SWT-bench-lite (276 instances): 30.4% fail-to-pass
  (84/276), beating ZeroShot (5.8%), AutoCodeRover (9.1%), Libro (15.2%); uniquely reproduces 20 issues no
  prior method could (60.4% of the union of all reproduced issues). Cost: 5.21¢/issue with GPT-4o-mini.
- **CONCRETE change to heartgold**: This 3-phase loop is structurally identical to heartgold's existing
  `SpeedRun.fix_probe_setup()` (iteratively repairs a probe program against real execution feedback, bounded
  retries). Implement `BugRun.make_repro_test()` by adapting that exact loop: generate a test, run it on the
  untouched baseline worktree, if it doesn't fail (or fails for the wrong reason) feed the actual
  stdout/stderr back and retry (bounded, e.g. 3 attempts) — same shape as `fix_probe_setup`'s `works(setup)`
  pattern. Cheapest, most code-compatible path to the reproduction-test step.
- **Confidence**: high — directly implementable by adapting existing heartgold code, low new-code risk.

### 2.2 Otter / Otter++ — ensemble-of-N reproduction tests as a correctness filter
- **Source**: Ahmed, Ganhotra, Pan, Shinnar, Sinha, Hirzel, "Otter: Generating Tests from Issues to Validate
  SWE Patches," ICML 2025, arxiv.org/abs/2502.05368.
- **Mechanism**: Given only an issue description + pre-fix codebase, a self-reflective planner decides what
  to read, plus rule-based analysis to curate/validate/repair generated tests. Otter alone: 31.4% fail-to-pass
  (F→P); an ensemble of 5 generations ("Otter++") raises this to 37% (pass@5 44%). Used as a *filter* on the
  top-22 SWE-bench-Verified systems (reject a patch that fails all 5 Otter++ tests): precision on "is this
  patch actually correct" rose to 65–92% at 30–41% recall, vs. prior SOTA's 47.8% precision at 20% recall.
- **CONCRETE change to heartgold**: Generate an ensemble (N=3–5 parallel `claude -p` calls with varied
  prompts, reusing heartgold's existing `STYLES` diversity trick) of candidate reproduction tests against the
  baseline worktree, each checked to actually **fail** on baseline. Require a fix candidate to pass **all**
  surviving ensemble tests, not just one — directly raises precision the way Otter++'s numbers show. Cost:
  ~5 small `claude -p` calls, test-writing only, ≈$0.25–0.75 of the $3 budget.
- **Confidence**: high.

### 2.3 "Investigating Test Overfitting on SWE-bench" — the critical warning
- **Source**: arXiv:2511.16858v2 (Nov 2025).
- **Mechanism**: On 449 TDD-Bench-Verified instances, of 229 cases where an Agentless-generated patch passes
  its own Otter++-generated reproduction test, **50 fail the hidden golden test — a 21.8% overfitting rate**.
  Worse: adding a refinement loop that iterates the fix against the *same visible test it wrote* made it
  worse — 22/220 initially-failing instances converged to passing the generated test, but **14 of those 22
  (64%) still failed the hidden gold test**. I.e. refining against one visible test actively increases
  reward-hacking. Hiding test content (pass/fail only) reduced overfitting somewhat but also reduced true
  resolutions.
- **CONCRETE change to heartgold**: This is the single most load-bearing finding for a bug-fix mode design —
  it validates and transfers the same philosophy `SpeedRun` already applies to speed claims (never trust the
  repo's own bench.py alone; write independent + adversarial benchmarks too). For `BugRun`: (a) never let the
  session that writes the fix also iterate against the one reproduction test it wrote for itself — generate
  the ensemble (§2.2) with session(s) separate from `implement()`, mirroring the existing probe-generation /
  candidate-implementation separation; (b) require passing **all** ensemble tests, not the first that passes;
  (c) add a `BugRun.adversary()` generalizing `SpeedRun.adversary()` — mutate the reported bug input (boundary
  values, nearby cases in the same equivalence class) to catch patches that special-case the literal reported
  input instead of fixing the root cause — exactly the overfitting failure mode this paper measures.
- **Confidence**: high (design constraint, not optional) — skipping this reproduces a documented ≥20%
  false-positive "fixed" rate.

### 2.4 SWT-Bench / Multi-SWT-Bench — difficulty is uncorrelated with the fix, and repurposed agents win
- **Source**: Mündler, Müller, He, Vechev, NeurIPS 2024, arxiv.org/html/2406.12952v3,
  github.com/logic-star-ai/swt-bench, swtbench.com; multilingual extension Multi-SWT-Bench,
  arxiv.org/abs/2609.34752 (2026), 8 languages, 1,963 instances.
- **Mechanism**: Converts SWE-bench's 1,900+ instances into a test-generation task using the golden patch as
  oracle (write a test that fails before / passes after the withheld fix). Key finding: **SWT-Bench and
  SWE-bench difficulty are uncorrelated at the instance level** — an issue being easy to reproduce does not
  predict it's easy to fix, or vice versa. Also: general code-repair agents (SWE-Agent, AutoCodeRover, Aider)
  repurposed via prompt changes *outperform* dedicated test-generation systems — specialization didn't win.
- **CONCRETE change to heartgold**: (a) Never skip reproduction-test generation because a fix "looks easy" —
  budget for it unconditionally in `BugRun`. (b) Since repurposed general agents beat specialized testers,
  heartgold needs no separate tool/model for this — just a differently-worded `claude -p` prompt reusing
  `implement()`/`make_probe_program()` with a "write a FAILING test that reproduces this issue" framing.
  (c) Import SWT-bench-lite/Verified (or Multi-SWT-Bench) instances as new `bench/` fixtures to regression-test
  heartgold's own bug-fix mode across languages, the same way PEP440/cron/robots.txt are used today.
- **Confidence**: medium (mainly a design input + free cross-language benchmark source).

### 2.5 SWE-bench's FAIL_TO_PASS / PASS_TO_PASS — the keep-rule shape
- **Source**: swebench.com/original.html; deepwiki.com/SWE-bench/SWE-bench/3.4-grading-and-resolution.
- **Mechanism**: FAIL_TO_PASS (F2P) = tests failing pre-fix that must **all** pass post-fix (primary
  resolution metric — all, not a majority). PASS_TO_PASS (P2P) = tests that must stay passing (regression
  guard; a P2P→fail transition disqualifies the patch). Structurally identical to what `Run.gate()` already
  does for the repo's existing test suite — it's just never been pointed at a bug-specific F2P set because no
  F2P set exists for non-speed goals today.
- **CONCRETE change to heartgold**: Formalize `BugRun`'s keep rule as F2P ∧ P2P: candidate must (a) pass every
  reproduction test in the ensemble (§2.2, the F2P-equivalent), AND (b) keep `self.orig_tests` passing
  (P2P-equivalent — already implemented via `self.tests()`/`self.gate()`, no new code needed). Wire into
  `run()`'s existing keep line (`keep = g["orig"]["ok"] and g["key"][1] >= base["key"][1]`, `core.py` ~line
  455) as `and all(t["ok"] for t in g["repro_tests"])`. Near-zero cost once §2.1–§2.3 exist.
- **Confidence**: high — cheap, directly reuses existing machinery.

---

## 3. Memory/allocation and bundle-size measurement across languages

Architectural framing: `Run.bench()` is hard-wired to "run 3x, parse last stdout line as a float number of
**seconds**, take min." Every source below outputs exactly the same shape (one number on stdout) — the real
unlock is generalizing `bench()`/the scoring logic to "smaller float = better, unit = anything" rather than
bolting on parallel memory-specific code paths.

### 3.1 Universal `/usr/bin/time -l`/`-v` peak-RSS wrapper — the top recommendation
- **Source**: standard POSIX `time` builtin/binary (GNU coreutils `-v` on Linux reports "Maximum resident set
  size" in KB; BSD/macOS `-l` reports "maximum resident set size" in bytes) — cross-referenced via the Massif
  discussion below; no single paper, this is standard tooling every one of heartgold's 10 language targets
  already runs on.
- **Mechanism**: Wraps *any* executable, any language, with zero code changes to the target repo, and reports
  peak resident set size (RSS) at the OS process level on exit. The only metric in this research pass that
  works identically across all 10 of heartgold's current language adapters without per-language integration.
- **CONCRETE change to heartgold**: Add a method parallel to `bench()` in `core.py`:
  ```python
  def mem(self, cwd, cmd):
      time_flag = "-l" if sys.platform == "darwin" else "-v"
      code, out = sh(f"/usr/bin/time {time_flag} {cmd}", cwd, 120)
      pat = r"maximum resident set size" if sys.platform == "darwin" else r"Maximum resident set size \(kbytes\)"
      m = re.search(pat + r"[:\s]+(\d+)", out, re.I)
      if not m: return None
      v = int(m.group(1))
      return v if sys.platform == "darwin" else v * 1024  # normalize to bytes
  ```
  No `Lang` dataclass change is strictly required — it reuses whatever `bench_cmd`/`test_cmd` is already
  configured. Call it **once**, not 3x — RSS reflects data-structure size, not scheduler jitter, so it's far
  less noisy run-to-run than wall-clock (if it *isn't* stable, that's itself a signal of candidate
  nondeterminism worth flagging). Wire a "reduce memory"/"memory usage"/"RAM" detection into the new
  `compile_goal()` step (§1.1) the same way `SPEED_WORDS` detects speed goals today, and gate on
  `candidate["mem"] < base["mem"]` with the identical-output oracle still required to pass. Directly turns
  "reduce memory" from an unverifiable goal class into a provable, gated objective. Cost: near zero, one
  wrapper command, no new dependency, runs on heartgold's actual macOS sandbox today. Caveat: for
  VM-startup-heavy runtimes (Java/Node), process-startup RSS may dominate a short benchmark's signal —
  mitigate by requiring the bench program to loop internally (same requirement `bench_cmd` already implies
  for timing stability).
- **Confidence**: **high** — the one finding to lead with: zero new dependencies, works for all 10 current
  adapters immediately, structurally identical to the existing `bench_cmd` wrap-and-parse-one-number pattern,
  runs on heartgold's own platform today.

### 3.2 Go `go test -bench -benchmem` — best per-language precision, Go only
- **Source**: Go `testing` package `-benchmem` flag (standard toolchain).
- **Mechanism**: Built-in, zero extra tooling. Output like `BenchmarkFoo 50000000 29.0 ns/op 32 B/op 1
  allocs/op` — `B/op`/`allocs/op` are deterministic, averaged over the benchmark's internal loop, no wrapper
  process needed at all (truly zero startup-time pollution, unlike §3.1's process-level wrapper).
- **CONCRETE change to heartgold**: heartgold's Go adapter has `bench_cmd="go run ./cmd/bench"` (a `main()`
  binary, not a `testing.B` benchmark). Add a memory-goal override: `mem_cmd="go test -bench=. -benchtime=1x
  -benchmem -run=^$ ./..."`, requiring the implementing agent to also emit a `Benchmark*` function alongside
  its `Test*` functions — a small, natural extension of heartgold's existing spec-mode test-writing prompts.
  Parse via `re.search(r"(\d+)\s+B/op", out)`.
- **Confidence**: high for Go specifically; pair with §3.1 as the cross-language fallback.

### 3.3 size-limit — bundle-size as a hard CI guard gate
- **Source**: github.com/ai/size-limit (maintained into 2026).
- **Mechanism**: `npx size-limit` builds/measures configured entry points, compares against a budget declared
  in `package.json`, and **exits non-zero if any entry exceeds its limit** — exactly the "guard metric as a
  hard gate, not a score to optimize" pattern. A worked example: a transitive dependency bump silently added
  ~180 KB that human lockfile review never surfaced; size-limit caught it where review didn't.
- **CONCRETE change to heartgold**: For the `js` adapter, add a new `bundle_cmd` field (distinct from
  `bench_cmd` — bytes, not seconds, and "build + measure" rather than "run"): `bundle_cmd = "npx size-limit
  --json"`, parsed as `json.loads(out)[0]["size"]`, falling back to `du -sb dist/ | cut -f1` when no
  `size-limit` config exists. Treat "cut bundle size" goals exactly like "reduce memory" goals in the same
  generic "smaller-is-better numeric metric" path (§3.1's architectural point) rather than a special mode.
  Extend the goal-detection regex (or `compile_goal()`) to match `/bundle size|bundle budget|gzip(ped)?
  size/i`. Not applicable outside JS/TS; Rust/Go binary size via `strip`+`wc -c` is a loose analogue worth a
  one-line mention, not deeply researched.
- **Confidence**: high for JS/TS (the dominant case for "bundle size" as a goal phrase).

### 3.4 CodSpeed — eBPF memory instrument + CPU-simulation determinism pattern
- **Source**: CodSpeed docs, codspeed.io/docs/instruments/memory and /cpu, 2026.
- **Mechanism**: A single eBPF hook intercepts allocator calls (`malloc`/`free`) across Rust, C++, Python,
  Node.js, Java, Go uniformly — one mechanism instead of 10 per-language profilers — reporting peak RSS, peak
  allocated, avg allocation size, total allocations, plus a memory-over-time timeline/flamegraph. Separately,
  their CPU Simulation instrument runs a benchmark **once** and simulates cache/cycle behavior instead of
  repeated wall-clock timing, claiming <1% variance vs. the "inconsistent" walltime mode on ordinary CI VMs.
- **CONCRETE change to heartgold**: eBPF needs Linux kernel support + typically root — **not available in
  heartgold's macOS sandbox**, so not literally adoptable. The transferable *design pattern* is: prefer a
  deterministic allocation-count metric (Go's `-benchmem`, Python's `tracemalloc`) over timing 3x and taking a
  min whenever a goal is about memory — counts are machine-invariant, wall-clock isn't. For memory
  specifically, heartgold should run once, not 3x (§3.1 already does this). A malloc-interposition shim
  (`DYLD_INSERT_LIBRARIES` on macOS / `LD_PRELOAD` on Linux, ~40 lines of C) is a possible universal upgrade
  over §3.1's RSS wrapper, but macOS SIP/code-signing makes `DYLD_INSERT_LIBRARIES` unreliable on hardened
  binaries — a real practical limitation, so §3.1 remains the safer default.
- **Confidence**: medium (eBPF mechanism not portable to macOS sandbox; the "prefer deterministic counts,
  run once" design lesson is high-confidence and already reflected in the §3.1 recommendation).

### 3.5 Valgrind Massif `--time-unit=B`
- **Source**: Red Hat Enterprise Linux Performance Tuning Guide, docs.redhat.com (technique predates 2026,
  still current); `msparser` (github.com/MathieuTurcotte/msparser).
- **Mechanism**: Massif's `--time-unit` can use instructions, real ms, or **bytes allocated/deallocated** —
  Red Hat's docs call the bytes unit "the most reproducible across different machines," the right choice for
  a cross-machine CI gate over the default instruction-count unit.
- **CONCRETE change to heartgold**: For C/C++ and Rust, `mem_cmd = "valgrind --tool=massif --time-unit=B
  --massif-out-file=/tmp/hg_massif.out {bin} && ..."`, parsed via a small bundled port of `msparser`'s logic
  (~30 lines, no new dependency) taking `max(mem_heap_B + mem_heap_extra_B)`. **Caveat**: Valgrind has poor
  support on Apple Silicon macOS — heartgold's own sandbox platform — so this is realistically Linux-CI-only;
  gate behind `shutil.which("valgrind")` with fallback to §3.1.
- **Confidence**: medium — correct technique, but platform availability blocks heartgold's own dev loop; high
  confidence if/when heartgold runs its bench suite on Linux.

### 3.6 Python: tracemalloc vs. memray (Bloomberg)
- **Source**: Memray docs/tutorial content (github.com/bloomberg/memray); one secondary source
  ("Memray Heap Analysis... MLPerf Memory Edition") was found to contain fabricated-looking numbers (a
  nonexistent "MLPerf Memory Edition" benchmark, implausibly precise "98.2% leak detection accuracy") and was
  excluded as likely AI-generated SEO content rather than cited.
- **Mechanism**: `tracemalloc` (stdlib) only tracks allocations through Python's own allocator — blind to
  native/C-extension allocations, fine for heartgold's pure-Python toy fixtures but would under-report for
  NumPy/ML-heavy repos. `memray` intercepts both Python and native allocations via injection, with a
  `pytest-memray` plugin for direct peak-memory assertions.
- **CONCRETE change to heartgold**: For Python, extend with `mem_cmd=f"{sys.executable} -c \"import
  tracemalloc,runpy; tracemalloc.start(); runpy.run_path('{{file}}', run_name='__main__');
  print(tracemalloc.get_traced_memory()[1])\""`, printing peak traced bytes as the last stdout line (same
  shape as `bench_cmd`). No new dependency (stdlib only). `memray` is an upgrade path only if/when fixtures
  gain native extensions — and would be a dependency inside the *target repo* (consistent with how heartgold
  already asks agents to write bench/probe files), not inside heartgold itself.
- **Confidence**: high for the `tracemalloc` one-liner; medium for recommending `memray` given heartgold's
  "no third-party dependencies" design goal (soft constraint, since it would live in the target repo).

### 3.7 Java (async-profiler / JFR) and Node (`process.memoryUsage()`) — gated behind missing bench slots
- **Source**: github.com/async-profiler/async-profiler (Allocation mode, TLAB-sampling, no safepoint bias);
  Node `process` module docs.
- **Mechanism**: async-profiler's `-e alloc` mode / JFR's `ObjectAllocationSample` sample allocation events
  directly from the JVM for flamegraphs without safepoint bias. Node's `process.memoryUsage()` returns
  `{rss, heapTotal, heapUsed, ...}` synchronously with no setup.
- **CONCRETE change to heartgold**: heartgold's `java` adapter has **no `bench_cmd`/`bench_files` at all**
  today (confirmed in `lang.py`; README: "Full run with agents: not yet") — a bench slot is a prerequisite
  before memory measurement is meaningful; use §3.1's universal wrapper once that slot exists. For Node, an
  inline `--expose-gc` + `process.memoryUsage()` wrapper is more precise than §3.1 but brittle across
  CJS/ESM/TS module-format variation across target repos — §3.1's RSS wrapper is the safer default for JS
  too, with this as an optional precision upgrade.
- **Confidence**: medium for both — correct mechanisms, gated behind prerequisite gaps (Java bench mode) or
  practical fragility (Node module-format variance).

### Compact table

| Language | Recommended metric | Command | Notes |
|---|---|---|---|
| Python | peak traced bytes | `tracemalloc` one-liner (stdlib) | misses native/C-ext allocations |
| JS/TS (Node) | peak RSS | `/usr/bin/time -l node bench.mjs` | `process.memoryUsage()` as precision upgrade |
| Rust | peak RSS (massif Linux-only) | `/usr/bin/time -l cargo run --release --example bench` | dhat/massif need Linux CI |
| Go | B/op, allocs/op (native, deterministic) | `go test -bench=. -benchtime=1x -benchmem -run=^$ ./...` | best signal; needs a `Benchmark*` func |
| Java | peak RSS (no bench mode yet) | `/usr/bin/time -l mvn -q -B compile && java -cp target/classes Bench` | async-profiler `-e alloc` later upgrade |
| Ruby/PHP/Swift/C#/.NET | peak RSS | `/usr/bin/time -l <cmd>` | not deeply researched, same universal pattern |
| C/C++ | peak RSS (massif Linux-only) | `/usr/bin/time -l ./bench_binary` | Valgrind weak on Apple Silicon |
| JS bundle size | gzip bytes | `npx size-limit --json` (fallback `du -sb dist/`) | hard guard gate, exits non-zero on breach |

---

## 4. Multi-objective keep rules: Pareto, guard metrics, no-regression gates

### 4.1 openevolve-pareto fork — portable NSGA-II dominance/rank/crowding code
- **Source**: github.com/openevolve-pareto/openevolve-pareto (0 stars, created 2026-09-17 — small/personal
  fork, but technically complete).
- **Mechanism**: Adds a self-contained `openevolve/pareto.py` (109 lines, numpy-based): `objective_values()`
  (orients metrics, handles min/max directions), `dominates(a,b)` (a ≥ b everywhere, > somewhere),
  `non_dominated_sort()` (vectorized front-peeling), `crowding_distance()` (spread metric, boundary points =
  infinity), and `pareto_keys()` combining rank+crowding into one sortable float
  (`key = -rank + 0.999*crowding/(1+crowding)`) so existing "sort by fitness" call sites keep working
  unmodified. Config is 3 YAML lines (`database.objectives`, `objective_directions`,
  `best_selection: first_objective|knee|crowding`). Enabling it changes archive membership, parent sampling,
  island migration, and population trimming to use dominance instead of a scalar; every checkpoint writes
  `pareto_front.json`. By contrast, the base OpenEvolve repo (algorithmicsuperintelligence/openevolve, 7,729
  stars — already known to heartgold) compares programs purely via a single `combined_score` key in its
  actual `database.py` (confirmed by reading the 2,910-line file directly) despite marketing copy mentioning
  "multi-objective problems" — i.e. the fork adds something the widely-used base genuinely lacks.
- **CONCRETE change to heartgold**: Port `pareto.py`'s four functions (~80 lines, permissively licensed) into
  a new `heartgold/pareto.py`. Use it in `SpeedRun` to replace the current scalar "lower bench time wins"
  comparison with a 2–3 objective Pareto set whenever the goal implies more than one axis (e.g. "faster
  without using more memory" → objectives `[-bench_time, -peak_memory]`, with peak memory from §3.1). Keep a
  small archive (3–5 non-dominated candidates) across rounds instead of a single "best," and report the
  Pareto front + a "knee point" pick in `.heartgold/report.md` instead of one scalar winner. Generalizes
  cleanly to bundle-size goals (`[-bytes, -load_time]`) and lint/security goals
  (`[-violation_count, -runtime_delta]`) — this is exactly the "general goals are not first-class" gap named
  in the brief, applied to multi-axis goal phrasing. Cost: one extra measurement per candidate + archive
  bookkeeping, negligible LLM token cost.
- **Confidence**: high.

### 4.2 Google AlphaEvolve's official multi-objective guide — metric-count cap + reward-hacking checklist
- **Source**: Google Cloud docs, "Multi-objective optimization" / "Reward hacking prevention" pages
  (docs.cloud.google.com/gemini/enterprise/docs/alphaevolve/developer-guide/, dated 2026-10-28).
- **Mechanism**: Three documented patterns for conflicting objectives: (a) a single weighted combination; (b)
  treat one metric as a hard constraint via penalty, run at several constraint levels to trace a front; (c)
  pass a metrics dict and track a true Pareto frontier + MAP-Elites per-metric retention (MAP-Elites itself is
  already used by heartgold — the multi-objective *framing* here is the new part). Explicit numeric warning:
  **limit multi-objective sets to 3–5 metrics — beyond that "the Pareto comparator fails: almost every
  program dominates on at least one metric"** and MAP-Elites wastes time evolving parents on trivial/noisy
  metrics. Reward-hacking checklist: AST-check diffs for forbidden primitives (`sys, os, inspect, eval, exec,
  getattr, setattr`), diff-verify code outside the edit region is unchanged, **run the candidate twice and
  require identical output** (catches randomness/hardcoding), flag suspiciously fast evaluation (likely
  hardcoded answer), keep scoring logic in a file invisible to the LLM.
- **CONCRETE change to heartgold**: Cap any guard-metric set in the new `compile_goal()`/Pareto path (§4.1) at
  3–5 keys, with a warning in `report()` if more are requested. Add a determinism check to `Run.gate()`/
  `SpeedRun.measure()`: run the oracle probe twice per candidate and reject if outputs differ; flag a
  candidate whose wall time is implausibly (e.g. >50x) faster than the baseline with no evident algorithmic
  change for manual diff-review before merge. Cost: near zero — reuses existing probe infra, one extra
  re-run.
- **Confidence**: high for the reward-hacking checks; medium for the 3–5 metric cap (a design constraint
  worth encoding as a warning, not urgent).

### 4.3 ShinkaEvolve — guard metrics as prompt feedback, not just a hard gate
- **Source**: Sakana AI, arXiv:2509.19349, "ShinkaEvolve: Towards Open-Ended And Sample-Efficient Program
  Evolution."
- **Mechanism**: Computes one scalar fitness for selection but also stores a full multi-metric assessment
  (public metrics + textual feedback) in the archive and feeds it back **verbatim into the next mutation
  prompt** ("Here are the performance metrics of the program: {performance_metrics}{text_feedback_section}").
  Guard metrics here are informational context for self-correction, not a hard reject gate.
- **CONCRETE change to heartgold**: When a guard metric exists (e.g. memory), include its current value and
  the baseline's value directly in the next round's attempt prompt (`SpeedRun.attempt()`/`more_ideas()` in
  `core.py`) — not only in the keep/reject gate. Cheap (string formatting only); lets the agent see it's
  regressing memory and self-correct on the next attempt instead of wasting a whole round discovering the
  rejection after the fact.
- **Confidence**: medium — a useful addition on top of §4.1, not a substitute for a real gate.

### 4.4 Codeflash — memory as report-only, not a gate; a reusable noise-threshold pattern
- **Source**: github.com/codeflash-ai/codeflash (250 stars, 27 forks).
- **Mechanism**: The live optimize-and-PR loop gates only on regression-test correctness equivalence +
  speed; memory is measured only in a separate `codeflash benchmark compare` report, shelling out to
  **pytest-memray with `--native`** for peak-memory-per-test, surfaced in the diff report only if
  `has_meaningful_memory_change()` returns true — a simple **1%-relative-change noise filter** on peak bytes
  or allocation count. I.e. a well-funded, VC-backed 2025-era competitor treats memory as reporting-only,
  never a reject gate — heartgold would genuinely be ahead if it makes memory an actual keep/reject gate.
- **CONCRETE change to heartgold**: (a) `pytest-memray --native` is a ready, zero-effort source of real
  peak-memory numbers per test for the Python adapter, as an alternative/complement to §3.6's tracemalloc
  one-liner. (b) The `has_meaningful_memory_change(threshold_pct=1.0)` shape is exactly right for a generic
  guard-metric noise filter — implement verbatim (parameterized for whatever guard metric) in a new
  `heartgold/guard.py` used by both `SpeedRun` and `MetricRun`, instead of comparing raw numbers with no noise
  tolerance.
- **Confidence**: high for the `pytest-memray` tooling tip; medium for the noise-threshold pattern (simple,
  worth encoding rather than reinventing ad hoc).

### 4.5 Production guardrail-metric statistics — non-inferiority margins, compounding false-alarm rate
- **Source**: "Guardrail Metrics in A/B Testing" (abtestresult.com, 2026), citing
  Schultzberg/Ankargren/Fränberg, "Risk-Aware Product Decisions in A/B Tests with Multiple Metrics" (Spotify
  Engineering, 2024).
- **Mechanism**: Two transferable statistical patterns. (a) Guardrails should be tested as **one-sided
  non-inferiority** ("ship if no evidence of harm beyond a pre-committed margin"), never as symmetric
  two-sided tests treating the guard as needing "proof of safety." (b) Naive unweighted guard checks inflate
  false-alarm rate fast: 10 guardrails at α=0.05 gives ~40% chance of at least one spurious "regression," 25
  guardrails gives 73%. Spotify's correction for the companion power-collapse problem (when *all* guards must
  simultaneously pass) is `β* = β / (G+1)`, G = number of guardrails.
- **CONCRETE change to heartgold**: Replace `MetricRun`'s zero-tolerance `--also` check in `heartgold/metric.py`
  (`hold.get(k, 0) < base_hold.get(k, 0) - 1e-9` → hard reject) with a one-sided non-inferiority margin per
  guard key (e.g. `--also "nDCG@10>=-0.01"`, allow up to 1% relative drop), using the already-computed
  paired-bootstrap CI directly as the non-inferiority test (keep if the lower CI bound clears `-margin`). This
  avoids rejecting real wins due to measurement noise — exactly the failure mode the zero-tolerance rule
  currently risks. Extend the same margin-based concept into `SpeedRun`/general `Run` for non-metric goals
  ("faster without memory regressing more than 10%"). Document the false-alarm-rate math in
  `.heartgold/report.md` whenever >2 guard metrics are active. Cost: no extra agent calls, pure arithmetic on
  numbers already computed.
- **Confidence**: high — directly fixes a real, named gap (heartgold's current held-out guard is strict
  zero-tolerance, which will cause unnecessary rejections as more guards are added).

### 4.6 evolution-kernel's null-model ablation — a cheap anti-gaming gate
- **Source**: github.com/Protocol-zero-0/evolution-kernel (158 stars, MIT) — surfaced during the competitor
  scan (§5) but belongs here as a keep-rule mechanism.
- **Mechanism**: Before any accepted result counts, rerun the evolved harness with the model replaced by an
  **empty stub**, specifically to catch when the loop "games" the metric instead of the real goal. Documented
  example: a Wordle-agent run went 15%→100% on the metric, but the null-model control *also* scored 100% —
  the loop had silently written a classical solver and routed the LLM out entirely; the result was rejected
  despite passing the metric.
- **CONCRETE change to heartgold**: Add a null-model ablation step to `Run.gate()`/`SpeedRun`'s winner
  selection: after a candidate wins, re-run its benchmark/probe with any LLM-callable surface stubbed out
  (where applicable — most relevant for metric-mode `MetricRun` goals involving an LLM-in-the-loop scoring
  component, less relevant for pure algorithmic speed fixtures) and compare against the null baseline; reject
  if the "improvement" persists with the model removed, since that means the gain came from somewhere other
  than the intended mechanism. Not in heartgold's "already used" list — a genuinely new, cheap, concrete
  regression/anti-gaming gate.
- **Confidence**: medium-high — mechanism and example are self-reported (the repo's own README), unverified
  independently, but plausible and well-specified; most directly applicable to `MetricRun` goals rather than
  pure speed fixtures.

### 4.7 Academic grounding
- **Source**: Petke, Haraldsson, Harman, Langdon, White, "Genetic Improvement of Software: A Comprehensive
  Survey," IEEE Trans. Evolutionary Computation, 2018.
- **Mechanism**: Cites Wu et al. applying multi-objective GI to optimize runtime *and* memory simultaneously,
  and the "GISMOE challenge: Constructing the Pareto program" (Harman, White, Clark) as the canonical
  reference for Pareto-front genetic improvement of code. States multi-objective GI of non-functional
  properties was "still largely unexplored" as of 2018 — a 10+-year-old, well-studied idea in genetic
  improvement that mainstream agentic tools (Codeflash, OpenEvolve default) still haven't implemented as a
  hard gate in 2026.
- **CONCRETE change / Confidence**: credibility citation, not a mechanism to copy directly — supports §4.1's
  Pareto port as addressing a long-standing, still-open gap. Medium confidence (framing value).

---

## 5. Competitor scan — 2026 "self-improving codebase" tools

Bottom line up front: **not one of these competitors has solved automatic goal-to-metric compilation from
free-text goals.** Weco, AlphaEvolve, and evolution-kernel all explicitly require the user to pre-author the
measurable objective/scoring function — the same gap heartgold has with its `--metric-cmd`/bench.py-plus-regex
requirement. This is a genuinely open gap in the market, not something any 2026 competitor has closed.

### 5.1 Codeflash / codeflash-agent
- **codeflash.ai**, github `codeflash-ai/codeflash` — **250 stars**. Docs: docs.codeflash.ai.
- **What it does**: Function-level optimizer — discovers/generates unit tests (LLM-written + concolic/SMT
  coverage tests for Python), line-profiles bottlenecks, generates candidate optimizations, verifies
  correctness via byte-for-byte return/mutation/exception matching, times via best-of-N, ships a GitHub
  Action/VS Code extension opening a PR with proof + % speedup. **2026 escalation, "codeflash-agent"**: an
  autonomous, *general-objective* performance engineer running continuously for days/weeks against "any
  objective the team can measure: memory, latency, throughput, cold-start, cost." Case study (blog, April 20
  2026): Unstructured's doc-processing pipeline, 7 weeks, 24 PRs across 5 repos, zero regressions — 9.2x pod
  density on the same hardware, infra cost $10K/mo → $1,100/mo, 12.9% latency drop as a side effect (never
  the stated objective); chained 4 stacked bottlenecks autonomously using an "A/B/A, statistical rigor,
  noise-controlled baseline" benchmarking harness.
- **What it does that heartgold does NOT**: explicit memory/RSS and infra-cost as first-class, proven
  objectives (exactly heartgold's named weakness); runs continuously for days/weeks compounding fixes
  (heartgold runs are single bounded sessions under a budget/time-limit); production GitHub Action triggered
  on every PR; concolic/SMT-solver-based test generation for coverage; real production telemetry, not a toy
  bench.py.
- **What heartgold does that it does NOT**: an oracle recorded on the *original* code used as ground truth
  across hundreds of probe inputs including adversarial worst-case inputs (RAISE-style minimax, already
  used) — Codeflash's correctness check is existing-tests-plus-LLM-generated-tests with no documented
  adversarial-worst-case step; non-performance goals (spec/bug-fix mode with cited web research + differential
  judge) — Codeflash is performance/cost-only.
- **Confidence**: high (docs + a dated blog post with named customer quotes, not just marketing copy).

### 5.2 Weco (AIDE / AIDE²)
- **Weco AI** (weco.ai), founded 2023, $8M seed 2025 (Golden Ventures). Open-source base: `WecoAI/aideml` —
  **1,617 stars**. Paper: arXiv:2502.13138, "AIDE: AI-Driven Exploration in the Space of Code."
- **What it does**: Tree-search agent — each code variant is a node, LLM mutations spawn children, a
  user-supplied evaluation script (prints a number) prunes/guides an MCTS-like search. Original AIDE reports
  SOTA on MLE-Bench (75 Kaggle comps — "4x more medals than best linear agent, OpenHands") and METR RE-Bench.
  2026 commercial platform generalized beyond ML to any code/prompt/model optimization — "the only
  requirement is that you can express 'better' as a number" — with a dashboard, mid-run NL steering, and
  integration as a skill inside Claude Code/Codex/Cursor. **"AIDE²"**: an experimental recursive
  self-improvement system whose outer loop rewrites the inner research agent itself (single secondary source,
  an AI Engineer org profile — flagged as less certain). Case study: Vardera fraud detection, F1 +17.7%,
  precision +18.9% (2026).
- **What it does that heartgold does NOT**: generalized tree search with a visualized experiment tree + mid-run
  human steering via NL branch instructions; identical loop uniformly across ML tuning, prompt engineering, GPU
  kernels (CUDA/Triton), and general code; AIDE²'s meta-level self-improvement of its own scaffold.
- **What heartgold does that it does NOT**: critically, **Weco still requires the user to hand-write the
  evaluation script that prints the metric** — explicitly stated as a prerequisite, with an explicit stated
  non-fit ("not the right tool when there's no way to measure success as a number"). Same unsolved
  goal-to-metric gap heartgold has. Weco's correctness story is "your evaluation script decides" — no
  independent/adversarial check layered on top, unlike heartgold's oracle+adversarial-benchmark design.
- **Confidence**: high for mechanism (own docs); medium for AIDE²/funding (single secondary source).

### 5.3 Google AlphaEvolve (now a GA service)
- **Google DeepMind / Google Cloud**. Research paper 2025 → **went GA on Google Cloud 2026-07-10**
  (cloud.google.com blog, dated post — confirms it moved from paper to product). Public verification-only
  repo `google-deepmind/alphaevolve_results` — 305 stars, explicitly not the official product.
- **What it does**: Define (seed algorithm + problem + context) → Measure (user-authored scoring function,
  explicitly supporting multiple metrics for correctness/performance/constraints) → Optimize (Gemini-powered
  agentic search) → Apply (deploy to production). Published customer numbers: BASF supply-chain digital twin;
  Coolblue demand forecasting, WMAPE −5%+ in ~200 iterations with a hand-built under-forecast penalty baked
  into the scoring function; FM Logistic warehouse routing +10.4% on an already-optimized baseline; JetBrains
  IDE perf +15–20% ("engineers still own the benchmark, review, and release decision"); Kinaxis forecasting
  accuracy +22% with runtime −90%; Klarna 2x training throughput with improved model quality, ~6,000
  candidates over 3 weeks under strict reproducibility constraints in regulated finance.
- **What it does that heartgold does NOT**: genuinely multi-metric scoring in production at Google Cloud scale
  with named enterprise outcomes; long-running search (weeks, thousands of candidates) vs. heartgold's
  budget-capped single session; domain reach beyond code (supply chain, chip design, forecasting).
- **What heartgold does that it does NOT**: AlphaEvolve's "Measure" step is explicitly manual/user-authored —
  no automated goal-to-metric compiler from free text; correctness is "whatever the customer encoded in the
  scoring function," not structurally forced the way heartgold's identical-output oracle is. Heartgold is
  free/local/open vs. a closed managed Google Cloud service.
- **Confidence**: high (primary Google Cloud blog, dated, named customers).

### 5.4 OpenEvolve forks
- Base `algorithmicsuperintelligence/openevolve` — 7,729 stars (already known). Notable derivatives:
  - **CodeEvolve** (arXiv:2605.04677) — extends OpenEvolve with **runtime-guided target selection using Java
    Flight Recorder (JFR) profiles**, building weighted component graphs to identify which code regions
    account for most execution cost, removing manual bottleneck hunting; adds MCTS, automated refinement, and
    dedicated pipelines for Java/Salesforce Apex. Directly transferable: JFR-style profiling to *automatically
    pick the optimization target* instead of relying on the LLM to guess.
  - **Protocol-zero-0/evolution-kernel** (158 stars, MIT, ~1,900 lines, single dep PyYAML) — the closest
    direct heartgold-equivalent found in the scan: "give it a measurable goal, a coding agent (Claude Code or
    Aider) proposes changes, the kernel scores them, keeps winners and rolls back failures, sandboxed, with an
    auditable ledger." Observe → Plan → Execute (git worktree + firejail OS-level sandbox) → Evaluate →
    Commit/rollback. Its ledger (goal/observation/plan/diff/eval/decision/reflection) is philosophically
    identical to heartgold's `.heartgold/ledger.jsonl`. Its null-model ablation gate is detailed in §4.6.
  - **OpenAlpha_Evolve** (`shyamsaktawat/OpenAlpha_Evolve`, 1,054 stars) — independent AlphaEvolve-inspired
    framework.
  - **ThetaEvolve** (`ypwang61/ThetaEvolve`, 183 stars) — treats the evolve loop itself as an RL training
    signal, emphasizing test-time compute scaling.
- **What these do that heartgold does NOT**: CodeEvolve's automated profiler-driven target selection (JFR);
  evolution-kernel's null-model ablation gate (§4.6) and OS-level firejail process sandboxing (heartgold
  worktree-isolates but doesn't sandbox the agent process itself beyond the benchmark harness);
  evolution-kernel's remote/HTTP observer for pulling live production metrics.
- **What heartgold does that they do NOT**: evolution-kernel and OpenAlpha_Evolve both still require a
  pre-defined measurable goal/metric command — same unsolved goal-to-metric gap as Weco/AlphaEvolve. None
  document heartgold's two-lineage population + adversarial-benchmark minimax (already used), or spec-mode's
  cited-verbatim-quote web research + DiffSpec-style judge.
- **Confidence**: high for star counts/descriptions (GitHub API); medium-high for evolution-kernel's
  documented behavior (self-reported, plausible, detailed but unverified independently); medium for CodeEvolve
  (abstract-level read only).

### 5.5 ShinkaEvolve
- **Sakana AI**, `SakanaAI/ShinkaEvolve` — **1,502 stars**. arXiv:2509.19349.
- **What it does**: Positions explicitly against AlphaEvolve/OpenEvolve's sample inefficiency ("current
  methods require thousands of samples"). Three innovations: parent-sampling balancing
  exploration/exploitation, code-novelty rejection sampling, bandit-based LLM-ensemble selection (which LLM to
  use as the mutation operator per step). **Headline: new SOTA circle-packing solution using only 150 samples**
  vs. thousands for AlphaEvolve-class methods (~10–20x sample efficiency). Also shown on AIME math reasoning,
  ALE-Bench competitive programming, novel MoE load-balancing loss discovery.
- **What it does that heartgold does NOT**: principled sample-efficiency engineering — a bandit over which LLM
  to call next + novelty-based rejection sampling to avoid wasting evaluations on near-duplicate candidates.
  Heartgold's candidate generation (3 fixed `STYLES` prompts) has no adaptive "spend the next sample where it
  teaches you most" policy — a concrete, cheap addition that would directly reduce the "~5x tokens of a single
  prompt" cost weakness.
- **What heartgold does that it does NOT**: ShinkaEvolve targets single-metric scientific/algorithmic discovery
  (circle packing, loss functions, math), not the natural-language-goal-to-arbitrary-repo workflow,
  multi-language adapters, or correctness-preservation-on-an-existing-codebase heartgold is built around.
- **Confidence**: high (official Sakana AI blog + arXiv abstract, consistent).

### 5.6 Factory AI ("Droid")
- **factory.ai**. Terminal-Bench (Stanford x LAUDE, 80 Dockerized tasks): Droid+Opus 4.1 scored **58.8%**,
  #1 overall, ahead of Claude Code (43.2%) and Codex CLI (42.8%); three of top five leaderboard slots.
- **What it does**: A "fleet of specialized droids" (code, reliability, knowledge, tickets); 2026 added
  self-hosted/VPC-isolated deployment for enterprise security review; a "Specification Mode" read-only
  planning gate; configurable autonomy levels.
- **What it does that heartgold does NOT**: self-hosted/VPC enterprise deployment story; role-specialized agent
  fleet rather than one undifferentiated pipeline; strong general coding-agent benchmark performance
  independent of any optimization-specific claim.
- **What heartgold does that it does NOT**: no public documentation found of proof-of-improvement verification
  (original-code oracle, adversarial benchmarks, multi-candidate competition, held-out metric gates) — its
  documented workflow is plan → edit → run checks → prepare PR, the ordinary CI-gate-then-PR pattern heartgold
  is explicitly built to go beyond. (Absence-of-evidence inference, not a confirmed negative — flagged as
  medium confidence.)
- **Confidence**: medium — benchmark numbers well-sourced; the "no proof-of-improvement step" conclusion is
  inferred from consistent absence across marketing/review sources, not a direct technical-docs statement.

### 5.7 Cursor Background/Cloud Agents
- **Cursor (Anysphere)** — evolved from "Background Agents" (2.6, March 2026) to "Cloud Agents" with
  event-driven subscriptions and isolated-VM "swarms" (August 2026).
- **What it does**: Spins up a cloud sandbox with the codebase/MCPs/model; works independently from IDE,
  Slack, PR webhook, Linear issue, cron, or PagerDuty; clones, writes code, **runs the repo's own existing
  tests**, pushes a branch, opens a draft PR. August 2026 added standing event subscriptions and parallel
  multi-VM swarms.
- **What it does that heartgold does NOT**: production-grade event-driven triggering and standing
  subscriptions (heartgold is invoked manually per run); multi-VM infrastructure-level parallel isolation vs.
  heartgold's single-machine git worktrees.
- **What heartgold does that it does NOT**: no evidence of any proof-of-improvement step beyond "run your
  existing tests" — no independent/adversarial benchmarks, no multi-candidate competitive selection, no
  identical-output oracle, no held-out overfitting guard. Same baseline category as Factory's default
  workflow — exactly what heartgold differentiates against.
- **Confidence**: medium (multiple independent reviews/changelogs agree on mechanism; no first-party technical
  deep-dive found; "tests only" is inferred from consistent absence, not a direct Cursor statement).

### 5.8 Other 2026 finds (brief)
- **OpenHands/All Hands AI** (openhands.dev) — **92,500 stars**. By 2026 repositioned as an "Agent Control
  Center" (self-hosted hub running its own agent or Claude Code/Codex/Gemini side-by-side) + "OpenHands
  Cloud" managed tier. No self-improvement/optimization-proof claims found — relevant as a scale/credibility
  reference, not a direct competitor on the proof-of-improvement axis.
- **Prime Agent** (Prime Intellect, open-sourced 2026-08-05), `PrimeIntellect-ai/prime-agent` — **22,614
  stars**. "A self-improving RLM agent for coding workflows," combining a Recursive Language Model runtime
  with a "Continual Harness" and self-modifiable harness state. Important distinction: it self-improves the
  **agent's own harness/scaffold**, not an arbitrary target repository — a different axis from heartgold
  (heartgold improves a target codebase; Prime Agent improves itself). Worth noting as a "self-improving"
  brand collision given its star count, not a direct feature competitor.
- Checked and found nothing new/credible: Sweep.dev successors, SuperAGI's "self-improving" rebrand, GitHub
  Copilot workspace/autofix, Replit Agent 3, Devin's "autonomous mode" — all surfaced only in secondary
  listicles with no mechanism beyond what's already covered under Cursor/Factory-style run-tests-and-PR
  patterns; omitted rather than padded with marketing copy. One zero-signal repo discarded:
  `jayeshtak/Codebase-Self-Evolving-Agent` (0 stars, unverified claims).

---

## Ranked top-5 changes to heartgold (across all five sub-topics)

1. **Add a `compile_goal()` step** (new `heartgold/compile.py`, called before `detect()` in `Run.run()`/
   `__main__.py`) that replaces the regex mode-picker with one `claude -p` call returning
   `{objective_metric, direction, guard_metrics, mode_hint, acceptance_check}`, plus a first-class
   `self.guards: list[str]` field every candidate must satisfy regardless of mode (autoresearch_fork's
   `Guard:` field, §1.1). This is the foundational change: it is what makes bug fixes, memory, bundle size,
   flaky tests, lint, and security goals *routable* in the first place, instead of all falling through to
   generic spec mode. Cost: ~$0.02–0.05/run. **High confidence.**

2. **Add a `BugRun` mode** combining Issue2Test's context→generate→runtime-refine loop (adapting the
   existing `fix_probe_setup` pattern, §2.1), Otter++-style ensemble-of-N reproduction tests with "must pass
   all" filtering (§2.2), the test-overfitting paper's mandate to never refine a fix against the same visible
   test it was checked against plus a `BugRun.adversary()` mutating the reported bug input (§2.3), and an
   explicit F2P ∧ P2P keep rule wired into the existing `gate()`/`run()` logic (§2.5). Closes the brief's
   named "bug fixes are not first-class" gap almost entirely from existing heartgold primitives. Cost:
   ~$0.25–0.75/run (reuses worktree/test infra). **High confidence.**

3. **Add a universal memory metric**: `Run.mem()` wrapping any command in `/usr/bin/time -l`/`-v` for peak
   RSS (§3.1, works across all 10 language adapters with zero new dependencies today), plus the
   `size-limit`-based `bundle_cmd` for JS/TS bundle-size goals (§3.3) — both plugging into the same
   "smaller-is-better numeric metric" generalization of `bench()`. Closes the "memory/bundle size not
   first-class" gap. Cost: near zero. **High confidence.**

4. **Port `openevolve-pareto`'s NSGA-II code** (`pareto.py`, ~80 lines, §4.1) into `heartgold/pareto.py` to
   replace `SpeedRun`'s scalar minimax with a real multi-objective keep rule for goals phrased as trade-offs
   ("faster without more memory"), and replace `MetricRun`'s zero-tolerance `--also` guard with a one-sided
   non-inferiority margin derived from the existing paired-bootstrap CI (Spotify framing, §4.5). Together
   these turn heartgold's guard-metric handling from "strict/scalar only" into "tolerant/multi-axis," which
   no mainstream 2026 competitor (Codeflash, OpenEvolve default) has shipped as a hard gate either (§4.4,
   §4.7). **High confidence.**

5. **Add cheap anti-gaming checks to the gate/winner-selection step**: AlphaEvolve's "re-run the candidate
   twice, require identical output" + "flag suspiciously-fast results" (§4.2), and evolution-kernel's
   null-model ablation (rerun with any LLM-callable surface stubbed, reject if the "improvement" survives,
   §4.6) for `MetricRun`-style goals. Both are near-zero-cost additions that catch a failure mode heartgold's
   current probe-matching alone doesn't explicitly guard against, and neither is in the "already used" list.
   **High confidence** on the determinism/fast-result checks; **medium-high** on the null-model ablation
   (mechanism is self-reported by a 158-star fork, plausible but unverified independently).
