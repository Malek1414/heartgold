# Making heartgold work on ANY repo, any language — research notes

Context assumed throughout: heartgold today (`heartgold/lang.py`) picks a language by marker files / extension
count (`detect()`), hardcodes a `test_cmd` per language, and **never installs dependencies or verifies the
unmodified repo actually runs** before starting work — `Run.gate()` checks `orig["ok"]` per candidate but there is
no upfront "does this repo even work" gate in `Run.__init__`/`detect()`. Speed mode requires a pre-existing
`bench.py`/`bench.mjs`/etc. (`lang.bench_files`) or it can't run at all. The goal text must already name the
function to optimize ("as fast as possible" + a name) — there is no profiler-driven hotspot discovery. The probe
program that stands in for "the public API" (`make_probe_program()` in `core.py`) is written by an LLM reading
source files, with zero static grounding. `lang.py`'s `parse_results()` is a hand-maintained table of ~10 regex
families (`_COUNTS`) that can silently report `0 passed, 0 failed` as a trusted "pass" on an unrecognized test
runner. `detect()` also silently falls back to `LANGS["python"]` when no language matches at all (`if not pool:
return LANGS["python"]`), which will fail obscurely on e.g. a Bazel/Haskell/Zig/Elixir/Kotlin-Gradle repo. These
are the gaps the brief asks to close.

---

## 1. Automatic environment setup / build+test detection agents

### ExecutionAgent — "You Name It, I Run It" (Bouzenia & Pradel, Univ. Stuttgart, ISSTA 2025)
Source: https://arxiv.org/abs/2412.10133 (arXiv 2412.10133, Dec 2024). Repo: https://github.com/sola-st/ExecutionAgent.

Mechanism: a ReAct-style LLM agent (terminal, read_file, write_file, task_done tools) autonomously builds and runs
the test suite of an arbitrary project inside Docker. Its core trick is **meta-prompting**: instead of a
hand-written, hard-coded setup guideline per language/ecosystem, it first asks the LLM itself to *generate* an
up-to-date, technology-specific setup guideline (training data is stale relative to current tool versions), scrapes
CI files and the web for additional hints, then follows that guideline with a nested feedback loop (outer: 3
install attempts with "lessons learned" carried forward; inner: ≤40 agent-issued shell commands).

Verification: two layers. (1) Before the agent may call `task_done`, a separate "control center" checks that three
artifacts exist — a Dockerfile, an install script, and a file with parsed pass/fail/skip counts — and force-feeds
the gap back as a new instruction if any is missing, rather than trusting the agent's self-report. (2) Offline, the
produced pass/fail/skip counts are compared against a **hand-collected ground truth** scraped from the project's
own CI logs, reporting a mean relative deviation of only **7.5%** — i.e. "did the right number of tests actually
run," not just "did the command exit 0."

Measured: 33/50 real projects across 14 languages fully set up and test-executed correctly, a **6.6x** improvement
over the best baseline (manually-engineered or single-language LLM scripts, or SWE-agent repurposed for the task),
at **$0.16** and **74 minutes** per project on average.

Concrete change: add a new `setup()` phase to `Run` in `heartgold/core.py`, run once per invocation, before
`detect()`'s result is trusted. It should: run `self.lang.test_cmd` once as-is; on failure or on a suspicious
`(0, 0)` result from `parse_results()`, feed the LLM the exact stderr/stdout plus the repo's README/CONTRIBUTING,
ask for ONE shell command to fix it (install deps, switch interpreter version, run a build step), apply it, retry —
capped at ~3-5 iterations and a small budget slice (e.g. `self.slice(0.05)`). Record the **baseline passed/failed
count on the unmodified repo** before any candidate work starts; abort the whole run with a clear message if it
still doesn't reach a minimum pass threshold, instead of silently reporting every candidate as `orig["ok"]=False`.
Expected effect: turns heartgold from "works if your shell already has the toolchain and the repo already installs
cleanly" into "works on most real repos out of the box" — the single highest-leverage gap per the brief. Cost:
~$0.15–0.50 and 1–5 minutes added per run, near-zero on repos that already work (one `test_cmd` call, no LLM
invocation needed if it passes immediately).

Confidence: **high**.

### Repo2Run (ByteDance, NeurIPS 2025 spotlight)
Source: https://arxiv.org/html/2502.13681 ("Repo2Run: An LLM-based Agent for Reliable Docker Environment
Configuration" / "Automated Building Executable Environment for Code Repository at Scale"). Code:
https://github.com/bytedance/Repo2Run.

Mechanism: an LLM agent builds a Docker image for an arbitrary Python repo using **atomic configuration
synthesis** with a **dual-environment architecture** — an *internal* environment (the Docker container, where
build/test actions happen) and an *external* environment (a terminal where actions forbidden inside a container,
like swapping the base image, happen) — plus a **rollback mechanism**: every atomic action (e.g. one `pip
install`) is tried, and on a non-zero exit code the harness atomically restores the last known-good state (`docker
commit` before each risky command) rather than letting the agent keep building on top of a broken step, exactly
like a database transaction. Once tests run successfully inside the container, the sequence of commands that
*actually worked* (not the whole noisy exploration trajectory) is replayed into a clean Dockerfile.

Verification: formalized as a state-verification function ε(R, S_f) that is literally "tests can be invoked by
pytest" (Dockerfile Generation Success Rate, 100% — rollback means it always converges to *something* buildable)
vs. "tests actually execute" (Environment Build/Configuration Success Rate, the real bar).

Measured: on 420 real Python repos crawled fresh from GitHub (requiring a `test`/`tests` dir), **86.0%**
Environment-Configuration-Success-Rate, 63.9 points above the best baseline ("LLM reads README, writes a
Dockerfile": 47.6%/22.1%) and 77% relative improvement over SWE-agent repurposed as a general-purpose agent for the
task (26.9%/9.0%).

Concrete change: borrow the **rollback discipline** directly into the setup-and-fix retry loop above (not a
separate Docker system — heartgold runs in git worktrees on the host, not fresh containers): before each install
command the agent tries, snapshot the worktree (`git stash` / a throwaway commit, or copy the venv/`node_modules`/
`target` dir), and roll back automatically on a non-zero exit instead of letting a half-applied `pip install` or
`apt-get` leave the repo in an inconsistent state that makes the *next* retry fail for an unrelated reason. Cheap,
mechanical, and removes a documented failure mode. The dual-environment idea (never run a "change the base image"
action in the same sandboxed context as "run tests") is worth remembering if heartgold ever adds full
containerized candidate execution for untrusted repos, but is lower priority today.

Confidence: **high** for the rollback trick specifically (cheap, directly prevents a real failure mode); the full
Dockerfile-synthesis angle is lower priority since heartgold doesn't currently run in fresh containers.

### RepoLaunch / SWE-bench-Live (Microsoft Research, NeurIPS 2026)
Source: https://arxiv.org/abs/2603.05026 ("RepoLaunch: Automating Build and Management of Code Repositories across
Languages and Platforms"). Project: https://repolaunch.github.io. Used to build
https://github.com/microsoft/SWE-bench-Live and the SWE-bench-Live paper "SWE-bench Goes Live!"
(arXiv:2505.23419).

Mechanism: the most directly relevant prior art to heartgold's own 10-language `Lang` table. A three-stage
pipeline: a **Preparation Agent** scans the repo and picks a base OS image, handed a small set of *per-language*
(not per-project) seed build/test instructions (e.g. "for Java: pom.xml → Maven, build.gradle → Gradle") — an
ablation shows these seed instructions, not the base-image choice, are what move success rate, because "current
LMs lack sufficient knowledge of the diverse frameworks for a language." A **Setup Agent** (Bash tool + WebSearch
tool to resolve unfamiliar errors) then freely explores — install, compile, run, read errors, retry — rather than
emitting one Dockerfile in a single shot (the Repo2Run/SWE-rebench style, which the paper says breaks down outside
trivial `pip install .` ecosystems) — until a majority of discovered tests pass. Critically, a separate **Verify
Agent** (a different context, not the Setup Agent's own transcript) then re-inspects the actual command history and
test output to catch self-report hallucination: it only accepts the environment if the majority of tests pass
**and tests related to core/integration functionality specifically pass**, otherwise it bounces the repo back to
the Setup Agent for another retry up to a cap. A final **Organize Agent** distills the exploratory trajectory into
a *minimal* rebuild-command sequence and writes a bespoke, repo-specific parser function that maps that repo's
actual test-runner stdout into structured pass/fail/skip — generated once, reused thereafter, preferring to coax
the test command into JSON/XML output first to make this trivial.

Verification: build-success rate for the main benchmark; for a reproducibility check, applied to SWE-bench-Verified
instances at commits "farthest apart in time" to confirm it reproduces the known-correct pass/fail outcome despite
years of dependency drift. SWE-bench-Live itself separately validates each mined task via a **FAIL_TO_PASS**
transition check: the task's own tests must be red on the pre-fix commit and green on the post-fix commit, proving
the tests actually exercise the bug rather than being vacuously true.

Measured: **78% average build success** across 9 languages on both Windows and Linux (18 points above a prior
Python/Linux-only system), with a spot-check of 100 Verify-Agent-accepted instances finding only 2 false positives.
Cost ~$1.7/instance average, though "simple-looking" one-command repos (`make`, `go test -v`) cost only ~$0.15 —
yet about **one-third of those "simple" cases still hit a build or test error**, which is why the paper deliberately
avoids special-casing them with fixed rules.

Concrete change: two distinct, actionable ideas. (1) **Restructure `lang.py`'s `Lang` dataclass** to carry a short
`setup_hint: str` per language — "what dependency installation / build usually looks like in this ecosystem" (e.g.
for Rust: "Cargo.lock implies `cargo build`; missing system libs surface as linker errors naming the library") —
and feed it, plus the actual `test_cmd` failure text, to the setup-loop LLM from finding #1 instead of a generic
"fix this error" prompt; this generalizes past heartgold's fully-hardcoded commands *and* past one-shot
Dockerfile-authoring, onto the proven "seeded + free exploration" pattern. While restructuring `lang.py`, also fix
the existing silent-fallback bug in `detect()` (`if not pool: return LANGS["python"]`, which currently treats *any*
unrecognized language — Bazel-only, Haskell/cabal, Zig, Elixir, Kotlin/Gradle-only — as Python and fails obscurely):
replace it with "detect the dominant extension regardless of `LANGS` membership, hand the setup-loop LLM a generic
'propose test/bench commands for this ecosystem' prompt instead of defaulting to Python." (2) Replace `parse_results()`'s
fixed regex table with a one-time, repo-specific generated parser (see SWE-rebench V2 below for the more rigorous
version of this same idea) the same way RepoLaunch's Organize Agent does — have the coding agent write/confirm a
small parser against one real run of `self.test_cmd`'s output, cached in `.heartgold/`. (3) Directly useful for
heartgold's **spec mode**: adopt SWE-bench-Live's FAIL_TO_PASS discipline when heartgold writes its own spec tests
before any candidate exists — confirm each new spec test actually fails on the *original*, unfixed code (and would
pass on a correct fix) before accepting it, catching spec tests that are vacuously true and therefore prove
nothing. This is a close cousin of heartgold's existing verbatim-quote gate for requirements, applied to the
generated *tests* instead of the generated *requirements text*.

Confidence: **high** for the `setup_hint`/fallback-bug fix and the FAIL_TO_PASS spec-test check (both cheap,
surgical, map onto named/inspectable gaps); **medium** for wholesale per-repo parser generation, since it overlaps
with the cheaper structured-output approach below.

### SetupAgent — "Automated Benchmark Generation for Repository-Level Coding Tasks" (ETH Zurich SRI, 2025)
Source: https://arxiv.org/abs/2503.07701 (used to build SWA-Bench/SWEE-Bench).

Mechanism: three phases. **Extraction**: an LLM reads README/CONTRIBUTING/CI config/referenced webpages and
proposes install+test commands, resolving the Python version and dependency constraints with *historical*
accuracy (excludes package versions released after the target issue's date, enforced via `uv`) to avoid "future"
incompatibilities. **Iterative improvement**: runs the commands in a clean Docker container; on any non-zero exit
or test error, feeds the relevant error-log slice (not the full transcript) to an LLM to diagnose and patch,
repeating up to a **fixed 4-iteration cap** — chosen empirically as the point where correctness gains plateau.
**Validation**: an LLM first judges whether the run "looks" successful, but the real acceptance rule is numeric —
the test framework is reconfigured for test-level granularity (e.g. pytest `-rA`), a predefined per-framework
parser counts results, and **the setup is only accepted if ≥95% of extracted tests pass**.

Measured: of 2,377 candidate repos with a valid PR, setup succeeded on only **514 (~21.6%)** — real evidence of how
hard general-purpose setup still is — but the pipeline itself is reported **60x faster per repo** than the
concurrent, more exploratory ExecutionAgent.

Concrete change: adopt the two numeric disciplines directly in finding #1's setup loop: (a) a **hard pass-rate
threshold** (e.g. ≥90–95% of the repo's own tests, not literally 100%, to tolerate known-flaky/skipped tests) as
the accept/reject gate, replacing any free-form "looks okay" LLM judgment; (b) when a setup attempt fails, show the
LLM only the **tail of the error output** (last 1–2k chars), matching heartgold's existing truncation style
elsewhere (`out[-3000:]` patterns already used in `Run.tests`), to keep each repair round cheap.

Confidence: **high** — a concrete, cheap number and a cheap truncation habit, not a new mechanism to build.

### Installamatic / "Beyond pip install" (same paper and system — coinse, Dec 2024)
Source: https://arxiv.org/abs/2412.06294 ("Beyond pip install: Evaluating LLM Agents for the Automated Installation
of Python Projects," which introduces the agent **Installamatic**). Code: https://github.com/coinse/installamatic.

Mechanism: unlike Repo2Run/ExecutionAgent's trial-and-error-first approach, Installamatic is **documentation-driven**:
an LLM-guided search loop over four read-only tools — `get_directory_contents`, `get_file_contents` (extracts just
section headers of long README/.rst/.md files to save tokens), `inspect_header` (reads one chosen section in full),
and `check_presence` (explicitly added to stop the agent hallucinating a file path that doesn't exist) — first
gathers install-relevant docs, then writes and iteratively repairs a Dockerfile, with a **fresh** agent instance
(context deliberately dropped) handling each repair attempt given only the Dockerfile + build logs, capped at **2
repair attempts** (the empirical cost/benefit sweet spot). Across their 40-repo benchmark, only 2 doc filenames
dominate as install sources (`CONTRIBUTING` in 40% of repos, `README` in 35%) out of 18 distinct names seen, with
31 distinct install/test method combinations — direct evidence of how heterogeneous real-world setup documentation
is.

Verification: deliberately loose — "the test suite ran and at least one test passed" — explicitly chosen by the
authors as an imprecise but automatable proxy (trading false negatives from unrelated failures against false
positives from a trivially-passing test subset).

Measured: **55%** success (21/40 repos) in at least 1 of up to 10 tries.

Concrete change: two cheap, directly usable ideas regardless of whether heartgold builds a full trial-and-error
loop. (a) Add a **`check_presence`-style hallucination guard** (a tool that just returns true/false for "does this
path exist") to the setup-loop's tool surface — a one-line addition that prevents wasted retries against an assumed
file that doesn't exist. (b) Use Installamatic's doc-prevalence finding as a **search-order heuristic**: scan
`CONTRIBUTING.md` → `README.md` → `docs/` → CI YAML (`.github/workflows/*.yml`) → `Makefile`/`tox.ini`/`noxfile.py`
— in that priority order — before invoking any trial-and-error, as a cheap documentation pre-pass that extracts
explicit version pins or non-obvious steps ("requires libpq-dev", "needs Node 18+") undiscoverable from error
messages alone. (c) Their loose "≥1 test ran and passed" bar is a reasonable, near-free **minimum** gate to run
*before* paying for SetUpAgent's more expensive ≥95%-threshold check — reject immediately if literally nothing
ran.

Confidence: **medium** — the hallucination guard and doc-priority heuristic are high-value, low-cost additions;
the acceptance threshold itself is superseded by SetUpAgent's stricter number, and pure documentation-reading alone
is shown to underperform execution-feedback loops.

### SWE-smith's environment-construction pipeline (Princeton/SWE-bench team, NeurIPS 2025 D&B Spotlight)
Source: https://arxiv.org/abs/2504.21798. Docs: https://swesmith.com/guides/env_construction/. Repo:
https://github.com/SWE-bench/SWE-smith.

Mechanism: targets the top ~5,000 PyPI projects (≥1,000 stars, excluding existing SWE-bench repos). For each
candidate, SWE-agent driven by an LLM gets up to 100 steps to autonomously discover install+test commands (the
same closed "try, read error, retry" loop as the agents above, using a full coding-agent scaffold rather than a
bespoke tool set), accepted once it reaches **≥80% of the project's own tests passing** (a looser bar than
SetUpAgent's 95%, since SWE-smith tolerates some pre-existing flakiness — later stages inject *new* bugs against
this known-good baseline). The scaling insight that matters most: **one shared, reusable environment per
repository**, not one per task instance (SWE-bench's original, far more expensive design) — each validated
(repo, commit) becomes one Docker image reused for every synthetic task mined from it, cutting storage from an
estimated 50–150 TB down to 295 GB for 50,000+ tasks (~500x), because setup happens once and is amortized across
many downstream uses. Manual labor remaining after automation: ~7 min/repo to extract final install commands from
the trajectory, ~1 min/repo to wire a reusable test-output parser.

Verification: the ≥80% numeric pass-rate threshold from parsing the test runner's own output, same family as
SetUpAgent's but looser, justified by the downstream use case.

Concrete change: heartgold already has the right shape for this (one `Run` per invocation, many `Run.worktree()`
candidates per round) but should make the reuse *explicit and physical*, not just logical: once the setup-and-verify
step from finding #1 succeeds for the base repo, (a) cache the verified `test_cmd`/`bench_cmd`/install steps in
`.heartgold/setup.json` so later worktrees never re-derive or re-verify them, and (b) — the higher-value piece for
JS/Rust/Java repos with slow dependency installs — **reuse/hardlink the actual install artifacts** (`node_modules`,
`.venv`, `target/`, Maven's local repo) across every candidate worktree in a round instead of reinstalling them N
times, since a fresh `npm ci`/`cargo build`/`mvn -B -ntp -DskipTests package` per candidate is likely heartgold's
single largest avoidable wall-clock cost on non-Python repos today. Make sure the new setup-verification step from
finding #1 itself runs exactly **once per heartgold invocation**, not once per candidate, so its added cost isn't
paid N times per round.

Confidence: **medium-high** — the artifact-reuse-across-worktrees optimization is concrete, applies today even on
heartgold's existing 10 languages regardless of the "any repo" angle, and is a "don't regress this" requirement
once finding #1 exists.

### CompileAgent (ACL 2025)
Source: https://arxiv.org/abs/2505.04254 ("CompileAgent: Automated Real-World Repo-Level Compilation with
Tool-Integrated LLM-based Agent System").

Mechanism: the only agent here focused specifically on **getting C/C++ repos to compile** — exactly heartgold's
weakest adapter (`cpp` in `lang.py`, listed "not yet" run with real agents in the README). Two modules:
**CompileNavigator** — a Shell tool inside an isolated Docker/SSH container, a **File Navigator** running two
separate LLM "SearchAgents" in a discussion (rather than one agent guessing) to locate the file most likely to
contain build instructions, and an **Instruction Extractor** that also follows URLs referenced inside docs to fetch
external install pages — and **ErrorSolver**, which combines a Website/Google-Search tool (prioritized toward
GitHub/StackOverflow) with a **multi-agent discussion** (not a single agent) to decide how to resolve a specific
compile error, converging when a majority of proposed fixes overlap by repeated-term count. A `MasterAgent` flow
sequences: clone → `tree` for structure → FileNavigator → InstructionExtractor → run via Shell → on error, self-retry
then escalate to ErrorSolver. Verification is simply the Shell tool's exit code on the final compile command — a
binary pass/fail, no partial-credit parsing needed.

Measured: on CompileAgentBench (100 real, manually curated C/C++ repos), compilation success improved from a ~10%
rule-based baseline up to **96%** across 7 LLMs (32B–236B params), a **+10 to +71 percentage-point** improvement
over baselines, at **$0.22/project** average cost, saving up to 121.9 engineer-hours across the benchmark.

Concrete change: heartgold's `cpp` adapter has the single most fragile chained command of any language (`cmake -S
. -B build ... && cmake --build build -j ... && ctest ...`, where any step failing gives an opaque non-zero exit
with no diagnosis, and no fallback for non-CMake C/C++ repos using autotools/`configure`/bare Makefiles/Meson). Two
changes, both reusing the general setup-loop from finding #1 rather than CompileAgent's full multi-agent-discussion
machinery (overkill at heartgold's $3/run budget): (a) a **build-system discovery fallback** following CompileAgent's
exact heuristic order — `CMakeLists.txt` → `Makefile`/`configure` → `meson.build` → `BUILD`/`BUILD.bazel` → else ask
an LLM to read README/INSTALL and propose commands; (b) split the chained command into steps so a failure is
attributed to the *specific* failing step, hand just that step's compiler/linker error text (not the whole repo) to
a single-purpose "propose ONE fix" prompt, and retry only that step rather than the whole three-step chain.

Confidence: **high** — the numbers are large and the mechanism (classify error → targeted single fix → retry one
step) is simple to graft onto heartgold's existing `sh()`/`gate()` plumbing without restructuring `Lang`; narrower
payoff than the general setup-loop findings since it's specific to one of ten language adapters.

### EnvBench, SetupBench, ResearchEnvBench — how setup success is actually *measured* (important caveat)
Source: EnvBench — https://arxiv.org/abs/2503.14443 (JetBrains Research, ICLR 2025 DL4C). ResearchEnvBench/
SetupBench — https://arxiv.org/html/2603.06739 (2026).

Mechanism/finding: EnvBench is a 994-repo benchmark (329 Python, 665 JVM: Java/Kotlin), deliberately filtered to
*exclude* repos a deterministic script could already configure, so it isolates genuinely hard cases — and scores
success via a fully automatic, non-LLM, non-execution proxy: a **static missing-import check** for Python, a
**compiler invocation** for JVM, rather than running the full (slow, flaky, sometimes secret-dependent) test suite.
ResearchEnvBench explicitly critiques relying on static checks alone, proposing a "**Pyramid of Runtime
Verification**" (static dependency integrity → hardware/CUDA alignment → distributed-training readiness) after
finding agents frequently **self-report success while the environment does not actually run** — they term this gap
"capability hallucination." SetupBench (93–94 instances) isolates pure environment-*bootstrap* skill (package
install, dependency-conflict resolution, database init, background services) from a bare Linux sandbox and finds
"substantial inefficiencies in agent exploration strategies" even there. On ResearchEnvBench's hardest tier (44
modern deep-learning research repos with CUDA/distributed requirements), the best agent's true end-to-end
multi-GPU execution success was only **37.5%**, far below its self-reported success rate.

Measured (EnvBench, for calibration): even the best agentic approach tested configures only **6.69% of Python
repos** and **29.47% of JVM repos** correctly — a strong signal that "genuinely hard" repos remain mostly
unsolved by current agents, and heartgold should not expect silent success on them.

Concrete change: two actionable pieces. (1) A direct warning for whatever setup-verification gate heartgold adds
(finding #1): it must **not** accept "the LLM said it fixed it" or even "the install command exited 0" as success —
it must re-run `self.tests()` (which already parses real pass/fail counts via `parse_results()`) and require a
**minimum passing-test count** (`passed > 0`, or a configurable floor), since some runners exit 0 with 0 tests
collected (pytest finding nothing, `go test` on a package with no `_test.go` files) — a classic false positive
three independent papers in this space flag as the single most common failure mode. (2) A cheaper, orthogonal
signal worth adding as a **fast pre-flight gate before every candidate's full test run** (not just at initial
setup): a static-analysis/compile check (`python -m py_compile` over `self.py_modules`, `cargo check`, `go build`,
`mvn -q compile`) run immediately after each candidate's edit in `core.py`'s `implement()`/`gate()`, before paying
for a full `test_cmd` invocation — catches "this candidate doesn't even parse/compile" in milliseconds rather than
the full build+test cost, which matters most for the compiled-language adapters (Rust/Go/Java/C++/C#) where
`test_cmd` already does a full build anyway.

Confidence: **high** for (1) — cheap, directly backed by independent findings from three separate benchmark
papers. **Medium** for (2) — a real wall-clock optimization, but less structurally novel since heartgold already
effectively "compiles" via its existing test command.

### RAT (RunAnyThing) — closest sibling to heartgold's own ambition (2026)
Source: https://arxiv.org/html/2604.23190 ("RAT: RunAnyThing via Fully Automated Environment Configuration").

Mechanism: a language-agnostic multi-stage pipeline combining **ImageRetriever** (semantically picks an
appropriate base Docker image to minimize configuration overhead instead of always starting generic/blank),
multiple configuration modes for handling unseen/unusual repos, a specialized configuration toolset, and —
notably — **expertise accumulation**: it retains knowledge across sessions/repos so that solving one repo's quirk
(e.g. "this family of Rust crates needs `libssl-dev`") pays off on the next similar repo rather than being
rediscovered from scratch every time.

Verification: "Environment Setup Success Rate" — fraction of passing tests/build verifications in the constructed
environment, execution-based like Repo2Run's EBSR.

Measured: beats SWE-agent by 36.1 percentage points averaged across all evaluated languages; beats specialized
single-purpose agents including Installamatic and Repo2Run on their own territory; 63.2% ESSR on Python alone vs. a
much lower score for the purely static-analysis baseline `pipreqs` (confirming static dependency scanning alone
isn't competitive with execution-feedback agents for this task).

Concrete change: implement RAT's **expertise accumulation** cheaply — persist a small JSON file of
(error-signature → fix-command) pairs the setup loop has successfully applied, scoped per language/ecosystem
fingerprint (e.g. "poetry lock file present"), shared across runs on the user's machine (under `~/.heartgold/` or
similar) rather than per-repo, since the same missing-system-library fix recurs across unrelated repos on one
machine. Check this cache for a matching error signature before invoking the LLM for a fix.

Confidence: **medium-high** — the underlying agent architecture independently validates the ExecutionAgent-style
recommendation in finding #1; the specific accumulation cache is a nice-to-have that compounds the more heartgold
is used, needing no new infrastructure beyond a small file.

### SWE-rebench V2 — structured test output + a validated, LLM-synthesized parser (2026)
Source: https://arxiv.org/html/2602.23866v1 ("SWE-rebench V2: Language-Agnostic SWE Task Collection at Scale").

Mechanism: a pipeline producing 32,000+ executable tasks across **20 languages** and 3,600+ repos (plus 120k+
lighter install-recipe-only tasks). Its directly relevant piece is **Setup Synthesis**: a single interactive setup
agent (mini-SWE-agent scaffold) runs once per repo (not per task) on the repo's latest mined commit in a closed
debugging loop ("inspect codebase → attempt install → read build/test errors → refine script"), with success
defined as "running the project's test suite without infrastructure or dependency failures" — closer to
Installamatic's loose "ran at all" bar than SetUpAgent's 95% threshold. Two details matter most for heartgold: (1)
for compiled languages, the agent is explicitly prompted to insert an **explicit rebuild/recompile step** before
the test run after a patch is applied, since stale build artifacts silently invalidate test results (a real risk
for heartgold's own C/C++ adapter in particular); (2) rather than relying on a small fixed set of regex parsers
(exactly heartgold's own `_COUNTS` approach), the **same LLM synthesizes a repo-specific log parser** from a batch
of successful raw test-output logs, mapping output into a normalized `{pass, fail, error, test id}` schema — and
critically, **validates that generated parser against held-out logs from the same repo before trusting it**,
regenerating up to 5 times if it fails to reproduce known-good results. Structured, machine-readable reports
(JUnit XML, etc.) are preferred/enforced wherever the test runner supports them, specifically because JVM test
output ordering is non-deterministic and stdout-regex parsing is unreliable there.

Verification: a two-tier approach — agent-level ("ran clean, no infra/dependency errors," a behavioral signal from
the closed loop) and parser-level (the generated parser is itself a *validated artifact*, checked against multiple
known-good logs, not an assumed-correct regex).

Concrete change: `lang.py`'s `parse_results()` is exactly the brittle piece this generalizes away from — a
hand-maintained list of ~10 regex families that will silently misparse (report 0/0, or miscount) on any test
runner/format heartgold's authors didn't anticipate (custom pytest plugins with non-standard summary lines,
unusual CI wrappers, Gradle instead of Maven for Java, TAP output, `pytest-json-report`, `gotestsum`, etc.). Two
changes, in order of cost: (1) **prefer structured output where the language already supports it** — request
`pytest --junit-xml`, `go test -json`, `cargo test --format json`/`cargo-nextest`, Maven Surefire's XML (already
emitted by default) — and parse *that* instead of stdout regexes; strictly more robust than today's approach, no
LLM needed, a quick low-risk win on its own, independent of anything else in this document. (2) As a **fallback**
only when `parse_results()`'s fixed patterns return 0/0 but the exit code suggests something ran, have a `claude()`
call look at a sample of the raw output and synthesize/confirm a one-off parsing rule, mirroring SWE-rebench V2's
"generate-and-validate-against-known-good-logs" loop, but only once per repo (not per task, since heartgold already
amortizes this the way SWE-smith's reuse principle suggests).

Confidence: **high** for the structured-output-parsing half — cheap, general, no new agentic machinery, just
better flags passed to test runners heartgold already invokes. **Medium** for the LLM-parser-synthesis fallback —
useful, but adds another agentic step to an already ~5x-token system, so it should trigger only on genuine parse
failure, not by default.

---

## 2. Auto-generating a benchmark/workload when the repo has none

### Codeflash — deep dive (docs.codeflash.ai, github.com/codeflash-ai/codeflash)
Sources: https://docs.codeflash.ai/codeflash-concepts/how-codeflash-works,
https://docs.codeflash.ai/optimizing-with-codeflash/trace-and-optimize,
https://docs.codeflash.ai/codeflash-concepts/benchmarking,
https://www.codeflash.ai/blog-posts/how-a-13-7x-speedup-landed-in-vllm---and-what-it-teaches-us-about-writing-fast-python.

**Function discovery (what to even consider optimizing) — no human-named target required.** `codeflash --all`
"iterates through all the functions in your codebase and optimizes them one by one"; `codeflash optimize
<file>::<func>` is only for the narrower single-function mode. Code analysis for finding functions uses **libcst +
jedi** for Python and **tree-sitter** for JS/TS/Java — AST-based, not regex or LLM guessing — and it maps which
existing unit tests call which function by parsing test bodies for pytest/unittest/Jest/Vitest/JUnit/TestNG. It
optimizes "a group of functions — an entry point plus everything it directly calls," favoring self-contained
functions with minimal side effects (no network/external I/O), i.e. it has an implicit notion of "is this
safe/meaningful to microbenchmark in isolation."

**Workload/benchmark generation without an existing benchmark — the brief's core question.** This is the
**Tracer** (`codeflash optimize <command>` / the `Tracer` context manager). It runs the **target workflow or the
repo's own test suite once**, recording the real inputs every function received (capped at `max_function_count=100`
calls per function by default, with a `--timeout`), and generates a **"Replay Test"** per function — a
pytest/Jest/JUnit test case built from genuinely-observed inputs. These Replay Tests serve two purposes at once:
(a) correctness regression oracle ("new code must return the same thing on real recorded inputs") and (b) **the
performance benchmark itself** (timing the function on those same real-world inputs) — Codeflash derives its
benchmark workload directly from tracing real usage of the repo's own test suite, exactly when the repo has no
`bench.py`. Docs explicitly recommend tracing the test suite first ("if your project has a good number of unit
tests, tracing them achieves higher quality results"). `codeflash --all` also discovers tests that *directly* call
a function via static analysis, but needs the Tracer specifically to catch *indirect* calls (A calls B calls
target) — the exact generalization from "tests that literally name the function" to "tests that exercise it at
all" that heartgold needs for languages beyond Python.

**Regression test generation when no test exists at all:** two complementary, non-LLM-guessing techniques — (1)
LLM-generated tests covering "typical usage, edge cases, and large-scale inputs," and (2) **concolic testing with
an SMT solver** (Python/pytest only today) that symbolically explores execution paths to maximize coverage and
synthesize inputs reaching specific branches, a much stronger input-generation technique than LLM guessing alone.

**Correctness bar:** return values must match exactly, in-place argument mutation must match exactly, raised
exception *types* must match — essentially heartgold's own identical-output probe oracle, independently converged
on, with one addition heartgold's protocol currently lacks: checking argument mutation, not just return
value/error type. Plus a minimum code-coverage check on the optimized code as an extra (non-hard-gate) confidence
signal.

**Noise-robust speed verdict:** "best of N runs" (their framing: noise only ever adds time, never subtracts, so
the minimum observed time is the best unbiased estimate of true speed) — heartgold's `Run.bench()` already
independently does min-of-3, confirming heartgold's existing approach is sound. Codeflash additionally **requires
at least a 10% improvement** before accepting a change as "faster," specifically to eliminate most runtime
measurement variability even on noisy CI/VMs — worth checking against heartgold's own margins (its simpler
`optimize_once` code path uses a flatter 3% margin) for consistency.

**CI integration:** a GitHub App; `codeflash --all` opens one PR per successfully optimized function with the
speedup percentage, an explanation, and the generated test content for human review. Reported case studies: a
13.7x speedup landed in vLLM, 25% faster object detection at Roboflow.

Concrete change (the single most directly transferable mechanism in this whole research pass): add a
`make_bench_program()` sibling to `make_probe_program()` in `heartgold/core.py`. Instead of requiring
`lang.bench_files` to already exist (currently the hard blocker for speed mode on any repo without a hand-written
benchmark — the stated #1 heartgold weakness), reuse the **probe_cases.json inputs heartgold already generates**
for the identical-output oracle as the default timing workload: write a program that runs the same public-API call
sequence the probe already uses, timing it (best-of-3/N, matching `Run.bench()`'s existing methodology) instead of
only recording outputs — no new input-generation step needed, since heartgold already has 150–400 probe cases per
run; `lang.py`'s `bench_slot()` plumbing for *where* such a program goes already exists and is currently unused as
a fallback source. A stronger version, Python-first: before falling back to LLM-generated probe cases, trace the
repo's *own* existing test suite (à la Codeflash's Tracer) to seed both the probe cases and the bench inputs with
real call patterns — a `sys.settrace`/`cProfile`-based wrapper around `pytest`, cheap and needing no LLM call;
other languages need per-language tracing hooks, so start with Python. Also adopt Codeflash's **min-of-N +
meaningful-margin** discipline everywhere heartgold declares a "faster" verdict, checking that the simpler
`optimize_once` code path (currently a flat 3% margin) is as conservative as `SpeedRun`'s main loop, especially on
noisy CI machines.

Confidence: **high** — a direct fix for a documented, named weakness; the mechanism is proven in production, and
heartgold already has ~90% of the needed plumbing in `make_probe_program()`/`lang.bench_slot()`.

### Record/replay workload generation from production traffic — Keploy and the traffic-replay family (Speedscape, GoReplay)
Source: https://keploy.io (docs, 2026) and the broader traffic-replay tooling family.

Mechanism: generalizes "trace real usage → generate regression tests + replay workload" from function-level
(Codeflash) to service-level. `keploy record` runs the app under eBPF/proxy instrumentation, capturing every
inbound API call plus every outbound dependency call (DB queries, downstream HTTP) as a **test case + mock**;
`keploy test` replays recorded calls against the app with dependencies mocked from the recording — the same
"observed real inputs become both the correctness fixture and the performance workload" pattern as Codeflash's
Tracer, but at whole-service granularity and language-agnostic, since it intercepts at the network/syscall layer
rather than needing per-language AST tooling.

Concrete change: secondary/aspirational for heartgold today. For repos whose "public API" is a long-running
service (a server entry point, not a library function — currently entirely outside heartgold's probe model), a
short-lived "start the service, replay a handful of its own example/integration-test requests, time them" step
could substitute for `bench.py` the way the Tracer does for pure functions. Not worth building now (heartgold
targets function-level speed goals exclusively per its README), but worth keeping in mind if heartgold's goal scope
widens to "make this endpoint faster," since its probe/bench protocol has no current notion of a running service.

Confidence: **low** for heartgold specifically right now (out of current scope), but good corroboration that
trace-then-replay is the dominant pattern industry-wide, not a Codeflash-specific trick.

---

## 3. Profile-driven hotspot selection (so the goal need not name a function)

heartgold has **zero** profiler integration today; speed mode requires the goal text to literally name a function
(e.g. "Make `lcs_length` as fast as possible"), and `SpeedRun.focus_code()`'s existing `cProfile` pass only
decides which *files* to paste as prompt context on an already-existing `bench_cmd`, never which *function* to
target when none is named. All six tools below answer "what's slow" with no human needed to look at a flamegraph
image.

| Tool | Mechanism | Overhead | Output | Headless invocation |
|---|---|---|---|---|
| **py-spy** (github.com/benfred/py-spy) | Out-of-process sampling: a separate Rust process reads the target CPython process's memory directly — no `sys.settrace`, no code changes, no restart. Linux needs `ptrace` permission (`CAP_SYS_PTRACE`/relaxed `yama.ptrace_scope`); macOS needs root or the process launched by py-spy itself. | Very low, documented safe in production | SVG flamegraph, Speedscope JSON, or `--format raw` folded-stack text (`funcA;funcB;funcC <count>` per line) | `py-spy record --format raw -o out.txt -- python script.py`; `py-spy dump --pid <pid>` for a one-shot snapshot |
| **perf** (Linux `perf_events`) + FlameGraph scripts / cargo-flamegraph | In-kernel event sampling (`perf record -F 99 -g`) capturing native call stacks; `perf script \| stackcollapse-perf.pl` folds identical stacks into `frame;frame;frame count` lines — no SVG rendering step needed to get the ranking. `cargo flamegraph` wraps the whole `perf record → script → collapse → svg` pipeline for Rust in one command (needs `[profile.release] debug = true` for symbol names; `--skip-after <fn>` trims runtime noise). | Low at ~99 Hz, higher with `--call-graph dwarf` | perf.data → folded-stack text → SVG | `perf record -F 99 -a -g -- <cmd>; perf script \| stackcollapse-perf.pl` — fully scriptable; `cargo flamegraph --root -o /dev/null` for Rust |
| **pprof** (Go `runtime/pprof`) | In-process sampling via signal interrupts (`pprof.StartCPUProfile`) or an HTTP endpoint scrape; `go tool pprof -top` is a non-interactive CLI flag (no interactive shell needed) | Low, standard to leave enabled even in production | `.pprof` protobuf — a de facto cross-language exchange format (also emitted/consumed by non-Go profilers via converters) | `go test -cpuprofile=cpu.out -bench=.` then `go tool pprof -top cpu.out` prints a flat/cum-sorted, percentage-annotated table, directly `awk`-parseable |
| **async-profiler** (JVM: Java/Kotlin) | Uses HotSpot's `AsyncGetCallTrace` API (safepoint-bias-free, unlike classic JVMTI samplers) for Java frames plus `perf_events` for native/kernel frames | Low, designed for production use | `-o collapsed` (the same semicolon-folded-stack format as py-spy/perf) or `-o jfr` (convertible via the bundled `jfrconv` to collapsed/pprof) | `asprof -d 30 -o collapsed -f out.collapsed -e cpu <pid>` — attach to a running JVM by PID, purely CLI |
| **0x** (Node.js) | Wraps V8's own tick-sampling isolate profiler, folds identical stacks; considers a function "hot" when it's disproportionately at the **top of stack**, not just anywhere in it | Low-moderate | Interactive HTML flamegraph by default; `--collect-only` emits just the raw folded data | `0x --collect-only -- node --test` |
| **cargo-flamegraph** | See perf row above — a thin Rust wrapper with no separate Perl/`stackcollapse` pipeline needed | Same as underlying `perf`/dtrace | Self-contained SVG, intermediate `.folded` text available | `cargo flamegraph --bin mybin -- <args>` |

**Cross-language common ground:** the "folded stack" text format (`frame;frame;...;frame <count>`) is the de facto
lingua franca across py-spy (`-f raw`), perf (via `stackcollapse-perf.pl`/`inferno-collapse-perf`), async-profiler
(`-o collapsed`), and 0x's internal stage — all either exactly this format or one well-known collapse step away
from it. Go's `pprof -top` text table is the one outlier format. This means heartgold needs at most **two** small
parsers (folded-stack, and pprof's `-top` columns) to get automatic hotspot ranking across all 10 language
adapters, not ten bespoke integrations — self time = how often a function is the top frame, cumulative = how often
it appears anywhere in a sampled stack.

Concrete change: add two new fields to the `Lang` dataclass in `heartgold/lang.py`: `profile_cmd: str` (how to run
a headless profile against the bench/probe workload — e.g. Python: `py-spy record --format raw -o {out} -- {python}
{target}`; Rust: `cargo flamegraph --release --output {out}.svg -- {target}`; Go: `go test -cpuprofile` or an
`net/http/pprof` scrape; Java: `asprof -d 20 -o collapsed -f {out}.collapsed {pid}` attached to a short-lived JVM
run of the bench; JS/TS: `0x --collect-only -- node {target}`) and a shared `profile_parse` helper normalizing each
tool's raw/collapsed/pprof output into one canonical `(function_name, self_time_fraction)` ranked list (~2 parsers
total, as above, not 10). Wire this into a new pre-step right after `detect()` in `core.py`: if the goal doesn't
already name a specific function (cheap heuristic: no identifier from `self.py_modules`'s AST appears verbatim in
`self.goal`), run the bench/probe workload once under the appropriate profiler, take the top 1-3 functions by
self-time, and splice their names into the goal text handed to the research/implement prompts ("Make `X` and `Y` as
fast as possible — found to consume 71% of runtime by profiling"). This directly removes the "general goals ... are
not first-class" limitation for the performance case specifically, with no human needing to read a profile first.

Confidence: **high** for Python/Rust/Go (mature, scriptable, well-documented, no external service needed beyond a
CLI already common in CI images); **medium** for Java/Node — async-profiler needs installing separately (not
bundled with the JDK) and attaching to a Maven-launched test JVM has more moving parts, and both need the bench
workload to run long enough to collect enough samples, less guaranteed for a quick synthetic bench than a real
server workload; needs `perf` installed with relaxed `kernel.perf_event_paranoid` for the C/C++/Rust path, so
degrade gracefully (fall back to asking for a named function) when unavailable, matching heartgold's existing
"optional tool, degrade gracefully" pattern for `searchify`/`gh`.

---

## 4. Detecting the "public API" to probe, per language

heartgold's current approach (`make_probe_program()` in `core.py`) is 100% LLM-driven: it hands the agent source
file paths and asks it to write a program "that calls the public API," with no static check that what it wrote
matches the language's real visibility rules, and no fallback if the agent's guess is wrong (e.g. mistaking an
internal helper for public, silently narrowing or skewing what the probe oracle covers).

### R2E — "Turning any GitHub Repository into a Programming Agent Environment" (Jain et al., UC Berkeley, ICML 2024)
Source: PMLR 235 (ICML 2024 proceedings).

Mechanism: R2E's "function curation" step is the most directly relevant primary source found for "what counts as a
probe-worthy public function." It statically extracts every function/method from a repo via program analysis, then
**filters** to keep only ones that (a) have a docstring (a natural-language signal the function was meant to be
used/understood, not an internal implementation detail), (b) pass keyword filters excluding GPU/cloud-coupled
functions that would fail to run in a sandboxed probe, and (c) have sufficient **connectivity**, computed via
**dependency slicing** (the set of functions called and globals touched, directly and indirectly, from a given
function) — discarding functions that don't call anything else in the repo (trivial/leaf functions, often getters).
It also independently converges on heartgold's own core idea: "equivalence tests, not output prediction" — using
the original function itself as the oracle rather than trying to predict/specify expected outputs, exactly like
heartgold's identical-output probe oracle.

Concrete change: when `make_probe_program()` asks an agent to "call the public API," first run a cheap static
pre-pass per language (see below) producing a candidate symbol list filtered R2E's way: has a docstring/doc-comment,
is actually exported/public by the language's own visibility rules, and has non-trivial connectivity (calls ≥1
other function in the repo, or is called by ≥1 existing test) — then hand *that* verified list to the probe-writing
prompt instead of letting the agent discover "the public API" purely by reading files. The same connectivity
ranking can double as a tie-breaker for target-function selection in §3 when a profiler isn't available or doesn't
apply (e.g. "make the parser faster" with no existing test exercising it yet).

Confidence: **high** for the filtering *logic* itself (cheap, language-agnostic once a raw symbol list exists); the
extraction step still needs one of the per-language tools below.

### Per-language static public-API extraction
| Language | Mechanism | Source |
|---|---|---|
| **Python** | No enforced visibility; convention-based. `__all__` is the only declarative signal (controls `from module import *`); otherwise "no leading underscore = public." `griffe` (used by mkdocstrings) statically parses a package's AST to compute its public surface, recommending `__all__` + underscore-prefix together since `__all__` only applies at module level, not inside classes — `jedi`/`libcst` (the exact libraries Codeflash itself uses, per §2) make a basic version a ~20-line pass with no dependency beyond stdlib `ast`. | mkdocstrings.github.io/griffe/guide/users/recommendations/public-apis |
| **Go** | Purely syntactic, no ambiguity: an identifier (function, type, var, const, field, method) is exported iff its first letter is uppercase — enforced by the compiler itself, trivially detectable via `go/doc`/`go/packages` (`golang.org/x/tools/go/packages`) or even just `go doc -all ./...` output parsing; ships with the Go toolchain heartgold's adapter already requires. | learn.programmingline.com/learn/go/go-exported-unexported |
| **Rust** | `pub` visibility keyword (refined by `pub(crate)`/`pub(super)`). `cargo public-api` consumes **rustdoc JSON** (`cargo +nightly rustdoc -Z unstable-options --output-format json`) and lists exactly the `pub` item set rustdoc considers part of the crate's documented API, reusing the compiler's own resolved visibility rather than re-implementing the rules; a stable-toolchain CLI wrapper (`cargo +stable install cargo-public-api`) avoids heartgold needing to shell to nightly itself for simple cases. | github.com/cargo-public-api/cargo-public-api |
| **JS/TypeScript** | `package.json`'s `main`/`exports`/`types` fields name the literal entry points. For typed projects, Microsoft's **API Extractor** type-checks the package and rolls up every exported symbol from the generated `.d.ts` files into one canonical `.api.md` report with `@public`/`@beta`/`@internal` tags — heavier to set up (needs a build step) but most precise; a cheaper fallback is tree-sitter (which Codeflash itself uses for this exact purpose) over the entry file's named exports. | mironsoft.de/en/blog/typescript-api-extractor-for-libraries |
| **Java** | `public` modifier on class members (refined by package-private/protected/private), readable via `javap -public` on compiled `.class` files or the same bytecode-reading approach `japicmp`/`revapi` use for API-compatibility diffing — no reflection, no classpath needed; heartgold's adapter already runs `mvn compile`, so `.class` files exist for free. | github.com/lvc/japi-compliance-checker, revapi.org |
| **General / agentic target selection** | Pynguin (academic Python unit-test generation) selects callables directly "from the module under test" — the same "public, non-dunder, non-underscore, reachable from the module" heuristic as above — then composes calls to them, using mutation testing against the *original* module as ground truth, conceptually identical to heartgold's own identical-output probe oracle. | pynguin.readthedocs.io/latest/dev/overview.html |

Concrete change: implement the Python and Go versions first (cheapest — stdlib-only, no extra toolchain), wire them
into `make_probe_program()`'s prompt as "here is the verified, R2E-filtered list of public symbols in this repo:
[...]. Prefer these; if you believe the real public API differs, explain why before deviating" — turning today's
unconstrained LLM guess into a call with a checkable prior (heartgold could even log when the agent's probe calls
something outside the extracted list, as a debugging signal for bad probes). Leave Rust/JS/Java on the roadmap
since they need either nightly Rust or a TypeScript/compile build step heartgold doesn't currently invoke anywhere;
degrade gracefully to the current pure-LLM approach when the static tool isn't available (`cargo public-api` needs
nightly rustdoc, which CI sandboxes may lack).

Confidence: **high** for Python/Go/Rust (mechanical, well-defined, stdlib or one well-known tool); **medium** for
JS/TS and Java (entry-point detection is less uniform across project layouts — monorepos, multiple entry points,
barrel files — so static extraction will sometimes still need an LLM fallback, but even a partial list is strictly
better than today's zero-grounding approach). Overall this is a robustness/generalization improvement for repos
*harder* than heartgold's current toy fixtures, not a fix for an observed failure — heartgold's README reports
clean probe runs across its tested languages today.

---

## Ranked top 5 changes for heartgold

1. **Upfront setup-verify gate with an install-and-fix retry loop**, gated by a hard minimum-passing-test-count
   threshold, not exit code or LLM self-report (ExecutionAgent + RepoLaunch's Setup/Verify-agent split + SetUpAgent's
   ≥95% threshold + EnvBench/ResearchEnvBench's "capability hallucination" warning, §1). Add a `setup()` phase to
   `Run` in `core.py`, run once per invocation before `detect()`'s result is trusted: run `test_cmd` once, on
   failure/suspicious-`(0,0)` propose and apply one fix command from the error tail (capped ~3-5 tries, with a
   Repo2Run-style rollback of each failed attempt), require a minimum passing-test count before any candidate work
   starts, and reuse (not re-derive) the result across every worktree in the run (SWE-smith's amortization
   principle) — including, ideally, physically reusing install artifacts (`node_modules`/`.venv`/`target`) across
   candidate worktrees. This closes the single biggest gap between heartgold's claims and "works on any repo."
   **High confidence**, cost ~$0.15–0.50 and near-zero on repos that already work.

2. **Synthesize a benchmark from existing probe cases / traced tests when no `bench.py` exists** (Codeflash's
   Tracer/Replay-Test mechanism, §2). Add `make_bench_program()` next to `make_probe_program()`, reusing the
   already-generated probe cases (or, for Python, traced real test-suite calls) as the timing workload. Directly
   removes the documented "speed mode needs a bench file" weakness. **High confidence**, near-zero added cost,
   reuses ~90% of existing plumbing.

3. **Replace the brittle `parse_results()` regex table with structured test-runner output**, falling back to a
   validated, LLM-synthesized, per-repo parser only when that's unavailable (SWE-rebench V2 + RepoLaunch's Organize
   Agent, §1). Prefer `pytest --junit-xml`, `go test -json`, `cargo-nextest`, Maven Surefire's already-emitted XML,
   etc. over stdout regexes — a cheap, general, no-LLM-needed fix for a real, present-day silent-misparse risk on
   any test runner heartgold's ten hardcoded `_COUNTS` patterns don't anticipate. **High confidence**, near-zero
   cost.

4. **Profiler-driven hotspot discovery so speed-mode goals don't need to name a function** (§3). New
   `Lang.profile_cmd` + two shared parsers (folded-stack, pprof `-top`) covering py-spy/perf/cargo-flamegraph/
   pprof/async-profiler/0x, run once before `SpeedRun` when the goal doesn't already name an identifier; splice the
   top hot function(s) into the goal text. Extends heartgold past its "general goals are not first-class"
   limitation for the performance case specifically. **High confidence** for Python/Rust/Go, **medium** for
   Java/Node.

5. **Static public-API extraction per language, filtered by R2E's docstring+connectivity rule, as a prior for
   `make_probe_program()`** (§4). Cheap AST/regex-based extraction (Python `__all__`/underscore convention, Go
   capitalization, Rust `cargo public-api`) fed to the probe-writing prompt as ground truth instead of an
   unconstrained guess, with JS/TS and Java left on the roadmap (heavier toolchains needed). Improves probe
   coverage/consistency and gives a free sanity check against probes that call internal helpers. **Medium
   confidence** — a generalization improvement for harder-than-today's-fixtures repos, not a fix for an observed
   failure, but essentially free to add.

**Honorable mentions not in the top 5 but cheap and worth doing alongside it:** CompileAgent-style error-classify
→ single-fix → retry-one-step for heartgold's weakest (`cpp`) adapter specifically (§1); a FAIL_TO_PASS check
(SWE-bench-Live) on heartgold's own generated spec-mode tests, confirming each fails on the original code before
being trusted (§1); RAT's cross-run "expertise accumulation" cache of (error-signature → fix-command) pairs (§1); a
fast pre-flight compile/import check (`cargo check`/`go build`/`py_compile`) before every candidate's full test run,
to fail fast and cheap (§1, EnvBench).
