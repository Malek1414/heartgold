# R1 — Why LLM agents fail/succeed at performance optimization, and how to measure speed rigorously

**Grounding in heartgold's actual code** (`heartgold/core.py`, read before and during this research): `SpeedRun.detect()`
calls `focus_code()` **once**, before round 1 — it runs `cProfile` on the repo's `bench.py`, picks the top hot
files/functions by cumulative time, and builds `self.code` (hot functions + file list + hot-file source) that feeds
`ideas()`/`more_ideas()`. It is **never re-run** after a round. `attempt()`'s prompt to the coding agent gives only one
aggregate scalar — `"Current speed: {bench_cmd} = X.XXXXs"` — no per-function or per-input breakdown, and the repair
prompt (fast-but-wrong case) shows correctness mismatches but no timing data at all. Timing itself
(`bench_file()`/`bench_prog()`) runs the benchmark **3 times, wall-clock, keeps the min**, under a global lock
(`_MEASURE`) that already serializes all measurement (good — no noisy-neighbor bias from parallel candidates).
`ratios()` computes `candidate/baseline` per benchmark and `objective()` takes the **max** (minimax, RAISE-style) —
acceptance in `run()` requires `objective(new) < objective(best) * 0.97` and no benchmark regressing >5%, compared as
**bare point estimates**: no warmup/measurement separation, no statistical test, no confidence interval, no
CPU-affinity/frequency control. The baseline (`base_m`/`adv_base`) is measured once at the start of `run()` and reused
unchanged, as a stale reference, against every candidate across every later round. Metric mode already reports a
paired-bootstrap 95% CI on the held-out score delta ("the only number worth quoting," per the README) — **speed mode
has no equivalent statistical test anywhere.**

---

## A. Benchmarks measuring LLM code efficiency

### A1. SWE-fficiency — Can LMs Optimize Real-World Repositories on Real Workloads?
- **Source**: arXiv:2511.06090, 2025 (`swefficiency/swefficiency`).
- **Mechanism**: 498 repo-level perf tasks mined from real PRs (numpy, pandas, scipy, etc.), each with a slow
  workload + expert patch + **separate** correctness tests (unlike GSO/SWE-Perf, which mix them). Metric: speedup
  ratio relative to the expert's own patch. Frontier agents (GPT-5, Claude 4.5 Sonnet) average **under 0.15x of
  expert speedup**, and most correct patches are still slower than the expert's. Two named failure modes:
  **"convenience bias"** (agents add input-specific shortcuts — identity checks, memoized ad-hoc early exits —
  instead of the expert's systemic rewrite) and **satisficing** (the shortest trajectories occur exactly when the
  agent beats the expert; underperforming runs sit at 30-50 of a 100-action budget rather than digging further —
  agents stop at *any* improvement instead of checking whether the dominant hotspot actually moved). The benchmark's
  own ground-truth gate requires `mu_pre - mu_post > 2*sigma_post` and reruns correctness tests 10x to filter flaky
  tests before accepting a human PR as "significant" — a statistical-significance bar heartgold doesn't apply to its
  own accept/reject decision today.
- **CONCRETE change to heartgold**: In `run()`'s round loop, right after `winner` is accepted as the new `best`,
  re-run the same `cProfile` pass `focus_code()` already does (on the new best's code) and diff the resulting
  hot-function list against the **pre-round** profile. If the function/file that dominated before the round is still
  dominant after the "win" (e.g. still >50% of self time), prepend an explicit idea to `queue`:
  `f"{hot_func} is still {pct}% of runtime after this round; address it directly, not a narrower case of it"` — this
  operationalizes the paper's single biggest finding using a profiler heartgold already has, for the cost of one
  extra `cProfile` invocation (seconds) per accepted round.
- **Confidence**: high — targets the most load-bearing documented failure mode, cheap, reuses existing machinery.

### A2. ECCO — Can We Improve Model-Generated Code Efficiency Without Sacrificing Correctness?
- **Source**: arXiv:2407.14044 / EMNLP 2024 (`CodeEff/ECCO`).
- **Mechanism**: Reproducible Judge0-sandboxed comparison of refinement strategies: **self-refine** (NL
  self-critique), **exec-refine** (deterministic pass/fail + runtime/memory from actually running the code), and
  fine-tuning. **exec-refine wins on pass@1 by 3.4–38.8 points** over the other methods, because execution output is a
  far better correctness signal than NL self-critique (which conveys optimization strategy well but correctness
  poorly). More refinement iterations (1→4) keep raising speedup for every method while **monotonically degrading
  pass@1 for every method** — unconstrained iterative refinement drifts toward "fast but broken" without a hard gate.
- **CONCRETE change to heartgold**: `attempt()`'s prompt tells the agent to "measure with the benchmark, and iterate
  on it a few times" inside one `claude -p` call — closer to self-refine (free-associate) than exec-refine. Tighten
  the instruction to require the agent re-run heartgold's own probe/test command after *every* internal edit during
  that session and stop iterating the moment a local check fails, instead of iterating blind and only learning via
  heartgold's post-hoc oracle after the session ends. Prompt-only change in `attempt()`, no new code path.
- **Confidence**: medium — heartgold's post-hoc oracle/test gate already nets out any correctness drift from a bad
  iteration (rejected outright), so the gain is fewer wasted rounds, not new correctness guarantees.

### A3. EffiBench / EffiBench-X, and EffiLearner
- **Source**: arXiv:2402.02037, NeurIPS 2024 (`huangd1999/EffiBench`; successor EffiBench-X, NeurIPS 2025) and
  arXiv:2405.15189, NeurIPS 2024 (`huangd1999/EffiLearner`).
- **Mechanism**: On 1,000 LeetCode-style tasks with a human "best rating" canonical solution, even GPT-4-turbo
  averages **1.69x the execution time and 3.18x the memory** of canonical (worst case: **45.5x slower, 143x more
  memory**). Inefficiency is **highly shape-dependent**: only 1.3x slower on divide-and-conquer problems but
  3.4–3.6x slower / 400–500x more memory on DFS/BFS problems — a single aggregate number hides huge per-problem-class
  variance. EffiLearner shows feeding the model its own execution-time **and memory** profile (not just pass/fail) in
  an iterative loop closes much of this: StarCoder2-15B's time dropped **0.93s→0.12s (-87%)**, memory
  **22.0→2.0 Mb·s (-91%)** after profile-guided iteration.
- **CONCRETE change to heartgold**: Two changes to `_measure()`/`ratios()`/`attempt()`. (a) heartgold optimizes
  wall-clock only — a candidate that's faster but balloons memory currently wins silently. Add a
  `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss` read (or language-adapter equivalent) next to each
  `bench_file`/`bench_prog` timing call, surfaced in `ratios()`/`objective()` as a tie-break or soft constraint.
  ~5 lines, stdlib only. (b) In `attempt()`'s repair branch (the "fast but NOT equivalent" prompt), also show a
  per-function time/memory breakdown, not just the mismatch list, so the agent can see whether its fix slowed down a
  function it didn't mean to touch.
- **Confidence**: high for memory tracking (cheap, stdlib, closes a documented blind spot); medium for richer repair
  prompts (plausible per EffiLearner's numbers, unproven for heartgold without a trial).

### A4. PIE — Learning Performance-Improving Code Edits (Shypula et al.)
- **Source**: arXiv:2302.07867, ICLR 2024 (`pie4perf.com`, `LearningOpt/pie`).
- **Mechanism**: 77k human C++ perf-edit pairs from competitive programming. Methodological headline: commodity-
  hardware wall-clock timing is noisy enough to produce **"spurious improvements,"** so PIE built its evaluation
  around the **gem5 full-system simulator** for deterministic, hardware-independent CPU-cycle ground truth rather
  than trusting wall-clock at all. On modeling: retrieval + self-play fine-tuning with **best-of-8 generations**
  (sample many, verify, keep the fastest correct) reaches mean speedup **6.86x** (vs. 3.66x average human edit); best
  of many generations sets **9.64x**, edging out the best human submission (9.56x).
- **CONCRETE change to heartgold**: Not "adopt gem5" (wrong scope for a 10-language, arbitrary-repo tool). Two
  separable lessons: (i) PIE's willingness to build a whole simulator just to kill timing noise is strong independent
  validation that **measurement rigor is at least as high-leverage as agent cleverness** — i.e., prioritize the
  statistics fixes below (section C) over adding more optimization ideas to `ideas()`. (ii) The best-of-8 result
  suggests sampling more variants of the *same* idea can pay off as much as diversifying across ideas. In `run()`'s
  `batch` construction (currently pulls up to 2 distinct ideas off `queue` per round), add a mode where — when
  `queue` is short, or an idea's `expected_speedup` is high — one batch slot reruns the *same* idea with a fresh
  session instead of always diversifying, keeping the faster of the two verified-correct outputs.
- **Confidence**: low for (i) (indirect validation, not a new mechanism); low-medium for (ii) (cheap to try, but may
  waste budget at heartgold's typical low round counts if idea diversity is the real bottleneck).

### A5. Mercury — A Code Efficiency Benchmark for Code LLMs
- **Source**: arXiv:2402.07844, 2024 (`Elfsong/Mercury`).
- **Mechanism**: 1,889 LeetCode-style Python tasks, each with ~18.4 historical human solutions building a
  per-task runtime *distribution*. The **Beyond** metric scores a model's solution by its percentile within that
  distribution (not raw runtime), explicitly to avoid comparing absolute wall-clock across hardware. Validated
  **stable across 0.25/0.5/1.0-core VM tiers** precisely because it's always relative to same-machine historical
  runs, never absolute. Leading LLMs hit **~65% Pass but under 50% Beyond** — correct code is reliably far from
  efficient.
- **CONCRETE change to heartgold**: Mercury's core trick (score against a population of known solutions) doesn't
  transfer directly — heartgold optimizes one repo's code against itself, with no population of alternative
  submissions to draw a distribution from. The transferable part is confirmation: `ratios()` is *already* fully
  relative (candidate vs. original, same machine, same call) — exactly the design Mercury's hardware-tier experiment
  argues is necessary for stability. One narrow idea: heartgold's own speed-suite fixtures (LCS, prime counting,
  N-queens, fuzzy matching) resemble LeetCode/competitive-programming shapes; `ideas()`/`more_ideas()` could
  special-case "is this a known competitive-programming problem?" and search specifically for accepted
  LeetCode/Codeforces solutions as pasteable reference implementations (reusing `reference_impl()`'s existing role).
- **Confidence**: low — mostly confirms existing design; the opportunistic idea helps heartgold's own benchmark
  fixtures more than its real target use case (arbitrary repos like Neurotree), so it edges toward benchmark-gaming.

### A6. ENAMEL — "How Efficient is LLM-Generated Code? A Rigorous & High-Standard Benchmark"
*(This is almost certainly what the brief's "Measuring code efficiency of LLMs" item refers to — the most
statistics-rigorous of the efficiency-measurement papers.)*
- **Source**: arXiv:2406.06647, ICLR 2025.
- **Mechanism**: Introduces **eff@k** (efficiency analog of pass@k) with an unbiased, Rao-Blackwellized,
  variance-reduced estimator, fixing the high variance of naive max-over-k-samples estimation. Two statistics points
  matter directly for benchmarking: (1) **right-censored execution time** — a run killed at the time limit has
  *unknown* true time (≥ limit, not = limit); treating a timeout as equal to the limit systematically overestimates
  efficiency, so ENAMEL's score is built to not depend on the exact censored value. (2) To fight hardware-noise
  variance, each case is run **R times and collapsed with the Hodges–Lehmann estimator** (median of all pairwise
  averages `(x_i+x_j)/2`) instead of mean or min, for outlier robustness with high statistical efficiency. They score
  the **worst** test case across several expert-scaled inputs (not the average), normalized against an
  *expert-written* reference. Even GPT-4 (pass@1 = 0.831) only reaches **eff@1 = 0.454**; most LLMs don't clear 0.3.
- **CONCRETE change to heartgold**: Three direct mappings onto `_measure()`/`bench_file()`/`bench_prog()`.
  (a) **Right-censoring**: heartgold already does this correctly — a timeout/crash is recorded as `float("inf")`, not
  the timeout value. Confirmed strength, no fix needed. (b) **Estimator**: `bench_file`/`bench_prog` take the
  **min of 3 reps** — min-of-N is a biased, optimistic estimator (reports only the luckiest run, gets *more*
  optimistic as N grows), exactly what ENAMEL's estimator avoids. Fix: collect all R reps (bump 3→5-7+, still cheap)
  and replace `min(best, v)` with the Hodges–Lehmann estimator — ~10 lines pure Python, no dependency, reused by
  every accept/reject decision in speed mode. (c) **Worst-case-over-cases**: ENAMEL's choice to score the worst case
  (not average) is conceptually identical to heartgold's existing `adversary()`/`objective()`-max minimax design —
  independent confirmation the current minimax framing is correct, not something to change.
- **Confidence**: high for (b) — concrete, cheap, pure-stdlib, fixes a real documented bias in the exact function
  gating every accept/reject decision, and composes directly with the bootstrap-CI changes in section C below.

---

## B. Agent failure modes (GSO) and profile-guided optimization agents

### B1. GSO's own qualitative failure-mode analysis (Section 5)
- **Source**: "GSO: Challenging Software Optimization Tasks for Evaluating SWE-Agents," NeurIPS 2025 D&B Track,
  arXiv:2505.23671 (`gso-bench.github.io`).
- **Mechanism**: Leading SWE-agents solve **under 5%** of GSO's 102 repo-level perf tasks; inference-time scaling
  barely helps (75% of trajectories end before 100 of a 200+ step budget). The paper's LLM-aided trajectory analysis
  names four failure clusters with numbers: (1) **wrong abstraction level** — Opt@10 drops from 21.4% (Python-only)
  to 4.0% when C/C++/Cython is involved; e.g. O4-mini wrapped a C-level NumPy ufunc in pure Python instead of
  touching the C code, Claude-3.5 segfaulted editing Pillow's SIMD pointer arithmetic (25-30% of failures). (2)
  **lazy/minimal optimizations** — ~30% of trajectories make trivial changes (≤15% of the human commit's edit size in
  >60% of incorrect runs): default flags re-added, input-specific fast paths that overfit the given perf test and
  don't generalize, overrides sneaked into `__init__.py`. (3) **compute mismanagement** — explore-heavy agents never
  converge, exploit-heavy agents commit with no exploration; opposite symptoms, same root cause: no hotspot
  localization step. (4) **misdiagnosed bottlenecks** — e.g. an agent "parallelized" a numpy string op, ignored the
  GIL and process-spawn overhead, made it slower, and concluded the code "is already optimal."
- **CONCRETE change to heartgold**: heartgold's `focus_code()` profiles once up-front and feeds hot functions/files
  into `ideas()`, but `attempt()`'s per-round prompt carries no abstraction-layer guardrail. Add an explicit
  instruction to `focus_code()`'s profile section / `attempt()`'s prompt: "if the hot path shown above lives in a
  dependency, C extension, or a different language layer than the file you're about to edit, say so explicitly
  instead of shadowing or wrapping it from this layer — identify whether the fix belongs here or one layer down."
  heartgold's adversarial minimax round already guards well against the "lazy/overfit fast path" failure (an
  adversarial benchmark built to probe shapes unlike the oracle probes would expose exactly that), but has no
  mechanism for the opposite failure — an agent quietly declining to touch the real hotspot and shipping a
  no-op-adjacent "optimization" that merely isn't slower. Cheap, prompt-only addition.
- **Confidence**: high — directly describes the exact failure mode heartgold's architecture is built to prevent on
  one side (overfit fast paths), confirming that design, and names the one gap (no abstraction-layer guardrail) on
  the other side.

### B2. PerfCodeGen — execution-feedback-driven performance self-refinement
- **Source**: arXiv:2412.03578, Salesforce Research, ACM Forge 2025 (`SalesforceAIResearch/perfcodegen`).
- **Mechanism**: After generating a correct candidate, times each unit test and feeds back a **verbalized pointer to
  only the single most expensive test case** ("this is your slowest case, runtime X — optimize for this"), then
  iterates. Their ablation (generic pass/fail feedback vs. most-expensive-test feedback) shows the localized pointer
  raises **%Opt by up to +28 points at k=8** on some models across HumanEval/MBPP/APPS, and the optimized code
  frequently beats the reference solution's own runtime.
- **CONCRETE change to heartgold**: heartgold's oracle/adversarial probes already run hundreds of inputs per
  candidate, but `_measure()` discards per-input timing — only the aggregate `bench_file`/`bench_prog` scalar flows
  into `history`/the next round's `attempt()` prompt (which shows only `"Current speed: X.XXXXs"`). Add a cheap
  instrumentation pass: when running the independent/adversarial benchmark probes, also record per-input timing for
  the current best, find the single slowest surviving input, and inject one line into the next round's `attempt()`
  prompt: "your current best is slowest on input shape/size X (Yms) — that's the case to target." Small, surgical
  (loop + max over already-collected data, no new infra); directly targets the "agent doesn't know what's actually
  slow" gap that's distinct from (and complementary to) `focus_code()`'s function-level aggregate profile.
- **Confidence**: high — cheap (data already generated, just needs per-case retention), directly complements the
  existing cProfile step with a different granularity (per-input vs. per-function).

### B3. SysLLMatic — profiling-guided, pattern-catalog LLM system optimizer
- **Source**: arXiv:2506.01249 (v2), Peng et al. (Purdue/Loyola), 2025.
- **Mechanism**: Profiles the application into a Flame Graph, ranks hotspots, and for each one builds a prompt from
  (a) static AST context, (b) dynamic Flame Graph data, (c) top-K matches from a hand-curated **43-pattern
  optimization catalog** — then does zero-shot CoT generation, re-profiles after applying, and has an "Evaluator" LLM
  explicitly diff before/after Flame Graphs to say which sub-fixes helped vs. hurt. On DaCapoBench (real large Java
  systems, where prior LLM-only approaches hadn't scaled) it beat `-O`-level compiler optimization by a wide margin:
  **1.5x latency vs. 1.01x for the compiler, 1.76x throughput vs. 1.02x**.
- **CONCRETE change to heartgold**: heartgold's `focus_code()` *does* already profile once via cProfile before round
  1 (correcting an earlier assumption that it has no profiling at all) — the real gap vs. SysLLMatic's loop is that
  it's never re-run mid-run (see A1's fix) and there's no curated pattern catalog. Add a small (10-20 entry) curated
  catalog of common perf anti-pattern → fix-instruction pairs (quadratic membership checks → sets/dicts, repeated
  string concatenation → join, redundant recomputation → memoization, N+1-style loops, unnecessary copies),
  retrievable by keyword match against the hot function's source, fed into `ideas()`/`more_ideas()` as a cheap
  complement to the web-research step — saves a `searchify`/`gh` round-trip for "obvious" cases.
- **Confidence**: medium — the profiling-loop half is already covered by A1's fix; the pattern catalog is useful but
  overlaps somewhat with what web research already surfaces, so marginal value is lower and needs de-duplication.

### B4. SBLLM — Search-Based LLMs for Code Optimization
- **Source**: arXiv:2408.12159, Gao et al., ICSE 2025 (`shuzhenggao/sbllm`).
- **Mechanism**: Treats optimization as genetic-algorithm-style search: executes/measures fitness of a population of
  optimized variants, selects promising "parents," retrieves optimization patterns adaptively based on what has/
  hasn't worked, and uses a crossover-style CoT prompt that explicitly asks the LLM to **combine two different
  successful strategies from different parents**. On PIE, improves efficiency by up to **209.59%**, beating CoT/
  Direct/ICL/RAG baselines by 8.75-28.06% (Python) / 1.15-9.56% (C++) in top-5 speedup rate.
- **CONCRETE change to heartgold**: heartgold's two-lineage population + minimax selection is structurally similar to
  SBLLM's fitness-based parent selection, but `attempt()`'s prompt gives the current best + prose history, not an
  explicit "combine strategy A from lineage 1 with strategy B from lineage 2" instruction. When both lineages have a
  surviving non-dominated candidate using *different* approaches (detectable from the idea label/description already
  stored in `history`), add an explicit crossover prompt variant for one `attempt()` call per round. Prompt-only,
  reuses existing tracked data.
- **Confidence**: medium — the core architecture (population + fitness selection) already exists; this is a
  refinement, not a new capability, and the evidence is from small competitive-programming snippets (PIE), not full
  repos.

### B5. RAPGen — retrieval-augmented, zero-shot performance-bug fixing
- **Source**: arXiv:2306.17077 (v2), Microsoft Research, FSE/ICSE-SEIP 2025.
- **Mechanism**: Given a slow code region, retrieves the closest-matching entry from a **pre-built knowledge base of
  past performance-bug-fix pairs** (mined from historical commits), builds a prompt from that specific retrieved
  instruction, and asks an LLM in zero-shot to apply it. On expert-verified real C# perf commits, produces a fix
  equivalent-or-better than the developer's own in **~60%** of cases (~42% verbatim-equivalent); in live Microsoft
  deployment across 10 production codebases, **7 of 10** suggested fixes were accepted and merged.
- **CONCRETE change to heartgold**: heartgold's `ideas()`/`more_ideas()` re-derive ideas from scratch every run via
  web + GitHub search keyed on the current repo's function names — there's no persistent memory of "this inefficiency
  pattern has a known fix" across runs. Add a small local knowledge base (seeded with ~20-30 well-known perf
  anti-patterns, growing over time from heartgold's own successful past diffs) and have `ideas()` do a cheap
  keyword/AST-pattern retrieval pass against it before/alongside web research — cuts research-round latency/cost and
  raises the floor on common cases. The real unlock is cross-run: log every accepted speed-mode diff's
  (bottleneck-type → successful-fix) pair into a persistent (global, not per-repo) store, turning every heartgold run
  into training signal for the next one.
- **Confidence**: medium — the retrieval mechanism is simple and cheap, but the main value needs accumulation across
  many runs (doesn't exist yet, needs a home); for a single run it adds little over existing web research.

### B6. Google PROMPTS — multi-agent, profiler-grounded optimization-config recommender
- **Source**: "PROMPTS: Performance Optimization via Multi-Agent Planning for LLM Training and Serving," Google
  Research, 2026 (`research.google/pubs/prompts-...`).
- **Mechanism**: Multi-agent framework that synthesizes profiler data to diagnose bottlenecks and proposes a small
  **ranked set of candidate configs with explicit natural-language justification**, rather than one black-box answer.
  Across 8 real production workloads, achieved up to **434%** improvement; the human-adopted config was always in
  the agent's **top-3**, and the top-ranked recommendation matched what engineers actually adopted **87.5%** of the
  time. (Meta's "LLM Compiler," arXiv:2407.02524, was also checked: it's a pretrained compiler-IR-level model for
  flag/pass selection, not an agent architecture, and doesn't map onto heartgold's source-level approach — no
  concrete change proposed from it.)
- **CONCRETE change to heartgold**: heartgold already has something PROMPTS lacks — it actually *runs* every
  candidate to verify (PROMPTS can't, in its huge non-executable distributed-config search space), so heartgold is
  methodologically ahead where execution is cheap. The transferable piece is narrower: add a short natural-language
  justification per surviving/rejected candidate to `.heartgold/report.md` (why this one was faster, why that one was
  rejected, tied to a profiler-identified hotspot once B1/A1's fixes land) — matters for user trust when a human
  decides whether to merge.
- **Confidence**: low-medium — PROMPTS solves a different problem (huge non-executable search space); the directly
  transferable part is a cheap report UX improvement, not a core-algorithm change.

---

## C. Measuring speed rigorously: benchmarking statistics

### C1. Mytkowicz et al., "Producing Wrong Data Without Doing Anything Obviously Wrong!"
- **Source**: ASPLOS 2009.
- **Mechanism**: "Innocuous" setup details — UNIX env-var size (shifts stack alignment), linker `.o` file order
  (shifts code/data layout) — change measured `-O3` vs. `-O2` speedup enough to **flip the sign of the conclusion**.
  On one benchmark, env-var size alone moved measured speedup from **0.91x to 1.07x** (regression → win). Four of the
  tested SPEC CPU2006 programs had CI violin plots straddling 1.0 — the same binary pair could be reported as a win
  or a loss depending on setup alone. A 133-paper survey of ASPLOS/PACT/PLDI/CGO found **zero** papers adequately
  controlling for this.
- **CONCRETE change to heartgold**: Because heartgold runs candidate and baseline as separate subprocess invocations,
  per-process layout noise already varies somewhat — but the real fix is: stop reporting a bare point-estimate ratio
  and report it with a dispersion estimate (see C7/C8), so a 3% apparent speedup isn't treated as real when the
  measurement noise floor is also ~3%. Near-zero cost (reuses timing data differently).
- **Confidence**: medium — heartgold's effect sizes are usually huge (2x-600x per the README), so single-digit-%
  Mytkowicz-level noise rarely flips a decision, but it's exactly the regime heartgold is weakest at today (the
  README's own "N-queens gap is within run-to-run noise").

### C2. Curtsinger & Berger, "STABILIZER: Statistically Sound Performance Evaluation"
- **Source**: ASPLOS 2013.
- **Mechanism**: Quantifies Mytkowicz's effect further: link order alone swings performance **up to 57%**, env-var-
  triggered stack shifts **up to 300%**. Stabilizer re-randomizes code/stack/heap layout *during* a run so layout
  effects become normally distributed noise, legitimizing ANOVA/t-tests. Their punchline: once layout effects are
  properly randomized out, the measured `-O3` vs. `-O2` impact becomes **"indistinguishable from random noise"** on
  several benchmarks earlier papers claimed showed a real win.
- **CONCRETE change to heartgold**: Full runtime re-randomization isn't practical (needs a custom malloc/ELF tool,
  language-specific; heartgold spans 10 languages). The actionable principle: a single process invocation is one
  sample from the layout-noise distribution, so more *independent process invocations* (not more loop iterations
  inside one process) is what reduces this noise — heartgold already does per-process repetition in
  `bench_file`/`bench_prog`; the gap is just N=3 and "take min" instead of N≈10-20 and "report a distribution."
- **Confidence**: low-medium — mainly useful as the "why per-process repetition matters" justification.

### C3. hyperfine
- **Source**: `sharkdp/hyperfine`, ongoing.
- **Mechanism**: Standard methodology for benchmarking whole-process CLI commands — exactly heartgold's use case (it
  shells out and times a subprocess). Defaults to **≥10 runs**, auto-scaling to ~3s of total measured time; supports
  explicit `--warmup N` discarded before measurement; subtracts measured shell-startup overhead; flags statistical
  outliers (e.g. scheduler hiccups) as warnings rather than silently including/excluding them.
- **CONCRETE change to heartgold**: `bench_file`/`bench_prog` could optionally shell out through
  `hyperfine --warmup 1 -r 10 --export-json ...` when available (same "optional CLI tool" pattern as `searchify`/
  `gh`), parsing JSON for mean/stddev/min instead of hand-rolled "3 reps, min." Gets warmup separation, auto-scaled
  rep count, and outlier flagging for free; falls back to current logic if `hyperfine` isn't on PATH. ~1-2 hours.
- **Confidence**: high for whole-process timing heartgold already does — a close-to-free swap of hand-rolled logic
  for a well-tested tool built for exactly this workload shape.

### C4. criterion.rs — Analysis Process
- **Source**: `bheisler/criterion.rs`, ongoing.
- **Mechanism**: Four-phase process: time-threshold-based warmup (not fixed count), measurement (N samples, batch
  size increasing geometrically), outlier classification via **modified Tukey's method** (IQR fences at 1.5x/3x,
  flagged but not dropped), then a **bootstrapped T-test** for A-vs-B comparison — resamples both datasets, computes
  the T-statistic distribution, reports the fraction of null-resampled scores more extreme as an effective p-value,
  plus a `noise_threshold` (default **1%** — changes smaller than this are never reported as regressions/
  improvements regardless of p-value, since they're below typical system jitter).
- **CONCRETE change to heartgold**: The most directly transferable idea in this cluster. Replace "min of 3 → ratio →
  max(ratios) wins" with: (a) ~10-20 timed samples per benchmark per candidate (not 3); (b) Tukey-fence outlier
  flagging (cheap, no extra runs); (c) in `objective()`/selection, only prefer a candidate over `best` if its median
  speedup clears a noise threshold (e.g. 2-3%) **and** a bootstrap CI on the ratio excludes 1.0 (see C8). Directly
  fixes the README's own documented weak spot. Cost: medium (~30-line bootstrap-CI helper, pure Python, no new
  dependency; more reps costs wall-clock, mitigated by full N-rep treatment only for the top 2-3 candidates per
  round, cheap 3-rep check for early elimination).
- **Confidence**: high — the single highest-leverage, lowest-risk change in this cluster.

### C5. pyperf
- **Source**: `psf/pyperf`, used by CPython core devs for `pyperformance`, ongoing.
- **Mechanism**: Default non-JIT config (CPython, heartgold's primary language): **20 separate OS processes x 3
  values = 60 total**, 1 warmup value discarded per process. Deliberately uses separate *processes*, not more
  iterations in one process, to sample the process-level layout/ASLR/cache-state space the way Stabilizer's
  randomization does, via brute-force repetition instead. `pyperf system tune` additionally pins worker processes to
  isolated CPU cores (`isolcpus=`), sets the CPU governor to `performance`, and disables Intel Turbo Boost
  specifically because its clock-speed variability is a major noise source on modern CPUs.
- **CONCRETE change to heartgold**: (a) change `bench_file`/`bench_prog`'s `range(3)` to ~2 discarded warmup +
  ~10 measured independent process invocations — same `sh(cmd, wt, timeout)` mechanism, just more reps and a
  discard-first-N policy. (b) On Linux, opportunistically try `taskset -c <isolated-cpu>` / `cpupower frequency-set
  -g performance` before benchmarking, falling back silently if unavailable (pure upside, no-op when not permitted;
  most CI/cloud sandboxes won't allow it, but a dedicated bench runner might). On macOS there's no direct Turbo Boost
  control, but `taskpolicy`/QoS can reduce scheduler noise.
- **Confidence**: high for (a) — same variance-reduction logic as criterion's defaults; medium for (b) — heartgold's
  own bench methodology already runs on "an idle machine," so marginal OS-tuning gain is smaller than fixing the
  min-of-3/no-CI statistics.

### C6. Interleaved / paired A-B timing methodology
- **Source**: practitioner methodology underlying criterion/JMH-style frameworks and Georges et al. (C7); no single
  canonical paper.
- **Mechanism**: Measuring "all of A then all of B" conflates environmental drift (thermal throttling, background
  load ramping, disk-cache warming) with the A-vs-B difference. Alternating single runs (A, B, A, B, ...) makes any
  monotonic drift affect both series roughly equally, canceling out in the paired comparison instead of biasing a
  naive batch comparison in one direction. (A practitioner measurement note on an M-series chip reports
  128-251 microsecond swings from thermal drift alone, motivating "interleaved A/B within one process.")
- **CONCRETE change to heartgold**: `_measure()` compares each candidate against `self.base_m`/`self.adv_base`, which
  were measured **once, at the start of `run()`**, and reused unchanged across every later round — potentially
  minutes to hours of wall clock and drift later. This is exactly the "stale baseline" pattern Mytkowicz/Georges-style
  drift attacks. Fix: re-measure the current best interleaved with each candidate at comparison time (baseline-rep,
  candidate-rep, alternating) inside `bench_file`/`bench_prog`, and report the ratio of the two interleaved series.
  Since heartgold already serializes all measurement through one global lock (`_MEASURE`), interleaving costs no
  extra wall-clock parallelism — it only reorders an already-sequential queue. Cost: medium (structural change —
  `bench_file`/`bench_prog` take both candidate and reference as arguments; `base_m`/`adv_base` become raw sample
  lists, not scalars) but one-time, not repeated.
- **Confidence**: medium-high — fixes a real drift risk in the current architecture; composes naturally with C4/C8's
  bootstrap (an interleaved-series bootstrap is strictly better than an independent one).

### C7. Georges, Buytaert & Eeckhout, "Statistically Rigorous Java Performance Evaluation"
- **Source**: OOPSLA 2007.
- **Mechanism**: The canonical "best-of-N is dangerous" paper, and its cautionary example is almost exactly
  heartgold's current method. On SPECjvm98's `db` benchmark comparing 5 garbage collectors: **"best of 30 runs"**
  makes SemiSpace look clearly better than GenCopy, and CopyMS/GenCopy look about the same — but 95% CIs across the
  same 30 runs show the SemiSpace-vs-GenCopy difference is **within noise** (CIs overlap; SemiSpace just had one
  lucky run among many mediocre ones), while GenCopy-vs-CopyMS is actually real and significant — "best of N"
  obscures the true comparison in **both directions** at once. A 50-paper survey (OOPSLA/PLDI/VEE/ISMM/CGO) found a
  third of papers didn't even specify their methodology.
- **CONCRETE change to heartgold**: This is essentially a formal proof that heartgold's exact current method
  (`best = v if best is None else min(best, v)` over 3 reps) is the specific anti-pattern this paper refutes, capable
  of *either* false positives (noise looks like a win) or false negatives (a real win hidden by one lucky baseline
  run) depending on which side gets the lucky sample. Fix: in `objective()`/the selection logic in `run()`, stop
  selecting "lowest `max(ratios)`" on point estimates alone; compute a CI (t-based for n≥10, or bootstrap — see C8)
  on each candidate's ratio vs. the current best, and require non-overlapping CIs (or a one-sided test that the new
  CI's upper bound stays <1.0 by a margin) before swapping in a new `best`. Shares infrastructure with C4.
- **Confidence**: high — the most on-the-nose citation for why heartgold's current 3-rep min-based comparison can
  mislead; worth quoting directly in any internal write-up justifying a stats overhaul.

### C8. Mann-Whitney U vs. paired t-test for timing; bootstrap CI for a speedup *ratio*
- **Source**: standard nonparametric-statistics literature applied to this domain (no single canonical
  software-benchmarking paper).
- **Mechanism**: Benchmark timing distributions are typically right-skewed (hard floor near fastest-possible
  execution, long tail from GC pauses/scheduler preemption/cache misses/I-O stalls) with unequal variance between
  systems — exactly the conditions where Mann-Whitney is more powerful than a t-test (fewer samples needed for the
  same power under heavy-tailed/contaminated distributions) and where a t-test's normality assumption is simply
  wrong. Separately, a **percentile bootstrap** generalizes to any statistic computed from resampled data, including
  a *ratio*: resample candidate and baseline times (independently, or as matched pairs if interleaved per C6),
  compute `median(candidate_resample) / median(baseline_resample)` (or Hodges-Lehmann-style) for ~2,000-10,000
  replicates, take the 2.5th/97.5th percentiles as a 95% CI directly on the **speedup factor** — the number heartgold
  actually wants to report (its leaderboard already reports speedup as a ratio), not a raw time difference.
- **CONCRETE change to heartgold**: Metric mode already uses a paired bootstrap for score deltas — **speed mode has
  no statistical test of any kind**, just `min(best, v)` and a plain float ratio. Add a
  `bootstrap_speedup_ci(candidate_times, baseline_times, n_resamples=2000)` helper (pure Python, `random.choices` +
  percentile, no numpy) used in two places: (a) inside `objective()`/candidate selection, accepting a new `best` only
  when the CI's relevant bound clears the noise threshold from C4; (b) in `report()` (core.py ~line 470/1141), quote
  the speedup with a CI — e.g. "4.5x faster [3.9x, 5.1x]" instead of a bare number, matching the rigor metric mode
  already applies. Cost: low — one shared helper (~40 lines), reused by both `objective()` and `report()`.
- **Confidence**: high — closes an explicit asymmetry in heartgold's own design philosophy (metric mode calls its
  bootstrap CI "the only number worth quoting"; speed mode makes the same kind of claim with zero uncertainty
  reporting). A consistency/rigor gap to close, not an outside idea to import.

### C9. "How many repetitions are enough" — synthesized guidance
- **Source**: synthesized from C3-C7 above; no single number.
- **Mechanism**: Convergent practical guidance: hyperfine ≥10 (auto-scaled to ~3s wall time); criterion.rs defaults
  to 100 samples (3s warmup + 5s measurement, scaled by iteration cost); pyperf uses 60 total values (20 processes x
  3, doubled with `--rigorous`); Georges et al. explicitly call 3-5 runs insufficient for CIs, noting literature
  practice "typically more than 3... some go up to 50." Common thread: the right N is whatever makes the dispersion
  estimate (stddev, CI half-width, bootstrap width) stabilize and gives the noise-threshold comparison (C4/C8) enough
  power — arguing for an *adaptive* rep count rather than a fixed N.
- **CONCRETE change to heartgold**: heartgold already budgets wall-clock per run (`--time-limit`, `self.slice()`).
  Implement adaptive sampling in `bench_file`/`bench_prog`: start with 2 warmup + 5 measured reps (~1.7x today's
  cost), then keep adding reps (cap ~20, or a per-measurement time budget like hyperfine's ~3s target) only while the
  running bootstrap CI half-width (as a fraction of the median) exceeds a threshold (e.g. 5%) — spends the most
  measurement budget on close calls (where it matters) and the least on blowout wins (where 3-5 reps already answer
  unambiguously). Fits heartgold's existing cost-consciousness. Cost: medium (one adaptive-sampling loop, reused by
  both `bench_file` and `bench_prog`).
- **Confidence**: medium-high — directly actionable and budget-aware; it's the "glue" that makes C4/C5/C8 work
  together efficiently rather than a standalone win.

---

## Ranked top-5 changes to heartgold (across all three clusters)

1. **Replace "min of 3, bare ratio" with N-rep sampling + a robust estimator + a bootstrap CI on the speedup, used
   both for candidate acceptance (`objective()`) and for reporting** (ENAMEL's Hodges–Lehmann estimator, A6; +
   criterion.rs/Georges et al./pyperf methodology, C4/C5/C7/C8). Three independent research threads converge on this
   exact fix, and it closes heartgold's own documented weakness (README: "N-queens gap is within run-to-run noise")
   and the asymmetry where metric mode already has bootstrap rigor and speed mode has none. **High confidence.
   Medium cost** (~40-70 lines pure stdlib: `bench_file`/`bench_prog` collect 5-10+ reps instead of 3, collapse via
   Hodges–Lehmann, `objective()`/`report()` use a shared `bootstrap_speedup_ci()` helper).

2. **Re-profile after every accepted round; re-inject the still-dominant hotspot as a forced next idea if a "win"
   didn't touch it** (SWE-fficiency's satisficing finding, A1; confirmed from the opposite angle by GSO's
   "misdiagnosed bottleneck" failures, B1, and SysLLMatic's profile-re-check loop, B3). heartgold already profiles
   once via `focus_code()`'s cProfile pass before round 1 — the gap is it never runs again. **High confidence. Low
   cost** (reuses existing stdlib cProfile machinery, one extra subprocess call per accepted round).

3. **Feed per-input timing (slowest surviving case) and a memory reading into `attempt()`'s prompt and `ratios()`,
   not just one aggregate wall-clock scalar** (PerfCodeGen's localized-pointer feedback, B2; EffiBench/EffiLearner's
   time+memory profile-guided iteration, A3). heartgold's oracle/adversarial probes already generate per-input data
   that is currently discarded after producing one scalar. **High confidence. Low cost** (stdlib `resource` module
   for memory; a loop over already-collected timing data for the slowest-case pointer).

4. **Interleave baseline-vs-candidate measurement instead of measuring the baseline once and reusing it, stale,
   across every later round** (Mytkowicz/Georges-style drift risk, C1/C6/C7, applied to heartgold's actual
   architecture where `base_m`/`adv_base` are fixed at the start of `run()`). **Medium-high confidence. Medium cost**
   (structural: `bench_file`/`bench_prog` take both candidate and reference, `base_m`/`adv_base` become raw sample
   lists) — composes directly with #1's bootstrap.

5. **Add an explicit abstraction-layer guardrail to the optimization prompt**: "if the hot path is in a dependency,
   C extension, or different language layer than the file you're editing, say so explicitly instead of
   shadowing/wrapping it" (GSO's wrong-abstraction-level failure mode, B1 — Opt@10 drops from 21.4% to 4.0% when
   C/C++/Cython is involved). heartgold's adversarial minimax already catches the complementary overfit-fast-path
   failure well; this targets the failure mode minimax can't catch — an agent quietly avoiding the real hotspot.
   **High confidence it reduces wasted rounds. Low cost** (prompt-only change in `focus_code()`/`attempt()`).

*(Honorable mentions not in the top 5: optional `hyperfine`-backed timing path as a drop-in for `bench_file`/
`bench_prog`, C3 — very cheap but redundant once #1 is implemented; pyperf-style CPU-affinity/governor pinning when
available, C5(b) — real but secondary to the statistics fix since heartgold already benchmarks on an idle machine;
a persistent cross-run knowledge base of past fixes, B5/RAPGen — high potential but needs infrastructure that
doesn't exist yet and pays off only after many runs accumulate.)*
