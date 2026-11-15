# Search / compute-allocation strategies for LLM code improvement under a fixed small budget

Scope: heartgold's `SpeedRun.run()` round loop (`heartgold/core.py:1055-1146`) — 2 attempts/round popped from an
idea queue, a leader + runner-up ("second") lineage, stop after 3 stale rounds or 2 small-gain (<8%) rounds in a
row, research round (`more_ideas`) on stall, repair round for fast-but-wrong attempts, up to 3 adversarial
benchmarks. Budget $3, ~25 min wall clock, `slice(frac, floor)` caps each `claude -p` call
(`heartgold/core.py:63-65`).

---

## 1. heartgold already has unused session-continuation machinery — wire it up

**Source**: grounded by SE-Agent (arXiv:2508.02085, 2025) and Satori-SWE/EvoScale (arXiv:2505.23604, 2025), both
of which show that refining the *same* lineage/session beats cold-restarting a new one each iteration (EvoScale:
32B model reaches 41.6% on SWE-bench Verified with only 50 samples by iteratively refining prior patches, vs.
"hundreds of samples" needed for naive independent best-of-N resampling).

**Mechanism**: EvoScale treats generation as evolution — select a prior candidate, mutate it, re-score — rather
than drawing independent fresh samples each time; this is what makes 50 samples competitive with 100B+ models
that need far more. SE-Agent similarly keeps and reuses full prior *trajectories*, not just final diffs.

**CONCRETE change to heartgold — this one is free, it's heartgold's own code**: `SpeedRun.attempt()`
(`core.py:1014`) already accepts a `session` param and builds a "you are continuing from the session that
produced the CURRENT version... skip re-reading what you already know" prefix (`core.py:1017-1019`), and
`claude()` (`agent.py:20`) already supports `resume=`/`--fork-session`. But **`SpeedRun.run()` never passes
`session=` into the `self.attempt(...)` call** (`core.py:1080-1082` — only `i, ref, idea, best, history`, no
`session` kwarg), even though `best["session"]` and `second[1]["session"]` are populated and carried around
(`core.py:1052`, `1111`). Every attempt in every round currently starts a cold `claude -p` session that has to
re-discover the codebase from scratch, even when it's continuing the exact lineage that wrote the current code.
Fix: pass `session=starts[a[0]][1].get("session")` into the lambda. Guard against unbounded context growth
(ShinkaEvolve/DGM keep *summarized* history, not raw transcripts) by only resuming 1-2 rounds deep, falling back
to a fresh session afterward — e.g. track a `resume_depth` counter per lineage and cap at 2.
**Expected effect**: less time/tokens spent on redundant re-reading per attempt (bigger effect on real repos
like the Neurotree bench than on heartgold's tiny toy fixtures); frees part of each `slice(0.16, floor=0.3)`
budget for actual work, which at a $3 total budget is a meaningful fraction. **Cost**: a few lines, no new
research/infra. **Confidence**: medium-high (clear code gap; some risk of context bloat if resumed too many
rounds, hence the cap).

---

## 2. AlphaEvolve's evaluation cascade — heartgold pays for benchmarks on already-dead candidates

**Source**: AlphaEvolve white paper (arXiv:2506.13131, 2025, Google DeepMind) + AlphaEvolve developer guide
(docs.cloud.google.com/gemini/enterprise/.../alphaevolve/developer-guide/logical-architecture).

**Mechanism**: AlphaEvolve's evaluator is a 3-gate cascade — (1) structural/syntax validation, short-circuits
with a flat -1e12 penalty and skips everything else on failure; (2) functional correctness (dense pass-rate
score); (3) performance benchmarking, run *only* on candidates that already passed (1) and (2). "Cheap tests run
first and expensive tests only run on promising candidates" (medium.com/better-ml AlphaEvolve architecture
writeup, paraphrasing the paper). OpenEvolve's implementation of this is literally called `cascade_evaluation`.

**CONCRETE change to heartgold**: `Run.gate()` (`core.py:136-152`) runs `self.tests(wt, ...)` (orig/spec/diff/adv
tests) **and then unconditionally runs `self.bench(wt)`** (`core.py:146`) — which executes the benchmark command
up to 3 times with a 120s timeout each (`core.py:123-134`) — regardless of whether `orig["ok"]` already failed.
`SpeedRun._measure()` (`core.py:969-1012`) then *also* unconditionally runs the full probe comparison
(hundreds of inputs, `run_probe`/`run_probe_program`), the independent alt-benchmark, and every accumulated
adversarial benchmark (up to 3), even when the gate's own tests already failed and `ok = tests_ok and same` is
guaranteed False. Add a short-circuit: if `not g["orig"]["ok"]` and the failure isn't already covered by the
pre-existing `base_failing` carve-out (`core.py:1009`), skip `self.bench()` inside `gate()` and skip the probe
run / alt bench / adv benches inside `_measure()`, returning a cheap rejection immediately. **Expected effect**:
this is a *time* win, not a $ win — up to ~6 benchmark executions (bench×3 + alt×3) plus a full probe run
and up to 3 adversarial benchmarks can currently run on code that's already known-broken. Given heartgold's hard
25-min wall clock and the `time.time() + 420 < deadline` guard (`core.py:1073`), reclaiming that time can let a
stalled run fit in one more round. **Cost**: a handful of lines in `gate()`/`_measure()`. **Confidence**: high
— this is a direct, low-risk reading of heartgold's own code against a documented AlphaEvolve pattern, not
already on the "already used" list.

---

## 3. ShinkaEvolve's novelty rejection-sampling — don't spend a full attempt on a near-duplicate idea

**Source**: ShinkaEvolve (arXiv:2509.19349, 2025, Sakana AI; accepted ICLR 2026) — "ShinkaEvolve: Towards
Open-Ended And Sample-Efficient Program Evolution."

**Mechanism**: before an LLM-proposed mutation is evaluated, ShinkaEvolve embeds the code diff and compares it
via cosine similarity against the existing archive; proposals above a similarity threshold are rejected *before*
spending an evaluation, optionally with a secondary LLM check. Combined with weighted rank-based parent sampling
(`p_i ∝ rank_i^-α`, interpolating uniform exploration and greedy exploitation, discounted by `1/(1+N(parent))`
to avoid resampling an over-mined parent) and a UCB1 bandit over the LLM ensemble (reward = child fitness minus
parent's baseline fitness, used to pick which model proposes the next mutation), these three mechanisms together
let ShinkaEvolve find a new state-of-the-art 26-circle-packing solution in **150 samples**, vs. the thousands
AlphaEvolve-style evolution usually needs.

**CONCRETE change to heartgold**: heartgold already shows the agent a text history of "tried so far" ideas in
every prompt (`attempt()` `core.py:1016`, `more_ideas()` `core.py:883`), which deters *verbatim* repeats, but
nothing stops the LLM from proposing (and heartgold from spending a full `slice(0.16, floor=0.3)` ≈ $0.3-0.5
attempt on) an idea that's semantically the same as one already rejected, just reworded. Add a cheap filter in
`SpeedRun.ideas()`/`more_ideas()` (`core.py:599-623`, `879-928`) before enqueuing: compare each new idea's
`name`/`how` string against `history` with a simple text-overlap or short embedding similarity check (no need
for a full LLM call — a local embedding or even trigram-overlap threshold is enough at this scale) and drop/flag
near-duplicates instead of letting them consume a full attempt. **Expected effect**: at 2 attempts/round and a
handful of total rounds under $3, avoiding even one wasted duplicate attempt is ~15-25% of the whole run's
attempt budget. **Cost**: low — pure text processing, no extra LLM calls needed. **Confidence**: high.

---

## 4. ShinkaEvolve's bandit-based mutation-source selection — lower priority at this budget

**Source**: same as #3 (arXiv:2509.19349).

**Mechanism**: UCB1 multi-armed bandit over an *ensemble* of LLMs/configs used as mutation operators, reward
defined from relative fitness gain over the parent; visitation counts steer future proposals toward
historically-productive models while still exploring.

**CONCRETE change to heartgold**: heartgold runs every attempt with a single fixed `--model sonnet`
(`core.py:37`, README "every tool gets the same model (Sonnet)"), so there's no ensemble to bandit over today.
Transplanting this literally would mean adding a second (cheaper/different-config) model as an "explore" arm —
but per the user's own standing rule, Haiku must not be used for any of their agents, which rules out the
obvious cheap-explore-model pairing AlphaEvolve/ShinkaEvolve use. A same-tier variant (e.g. bandit over
temperature/thinking-budget "configs" of Sonnet rather than over models) is possible but unproven and adds
complexity for a run that only gets ~4-8 attempts total. **Confidence**: low for heartgold specifically at a
$3 budget; the idea-level novelty filter (#3) captures most of the practical benefit more cheaply.

---

## 5. AlphaEvolve's prompt construction — richer in-context examples, not just names

**Source**: AlphaEvolve white paper (arXiv:2506.13131) + "AlphaEvolve: a reference architecture" (medium.com,
Better ML).

**Mechanism**: AlphaEvolve's prompt sampler builds each mutation prompt from the program database: the current
parent, several sampled *inspiration* programs (not just the single best), their scores, and execution
artifacts/error text — "the LLM sees examples of what worked before, what failed, and what objective it is
optimizing." This in-context evolutionary memory, not just a one-line verdict, is called out as central to why
the approach works.

**CONCRETE change to heartgold**: `attempt()`'s prompt only lists `history` as one-line text verdicts ("name:
kept/rejected (bench X, identical=Y, tests=Z)", `core.py:1098-1099`) — no actual code/diff content from past
attempts. For a repo small enough to fit in context (heartgold's bench fixtures are tiny toy files per the
README), including the actual diff of the best 1-2 *rejected-but-close* attempts (not just their names) as
few-shot material could help the agent avoid repeating the same mistake or build on a near-miss. **Expected
effect**: moderate, dependent on repo size — more useful on larger real repos where "what nearly worked" detail
otherwise gets lost in a one-line summary. **Cost**: medium (need to capture and truncate diffs; prompt-length
budget risk on larger repos). **Confidence**: medium.

---

## 6. SE-Agent's trajectory recombination — merge two correct-but-different winners

**Source**: SE-Agent (arXiv:2508.02085, 2025) — "SE-Agent: Self-Evolution Trajectory Optimization in
Multi-Step Reasoning with LLM-Based Agents," 80.0% Pass@1 on SWE-bench Verified with Claude-4-Sonnet (up to 55%
relative improvement over baseline).

**Mechanism**: three operators — **revision** (improve one trajectory via introspection), **recombination**
(crossover: splice high-performing *segments* from two different trajectories into a hybrid that "inherits the
strengths of multiple parents"; plus transfer-learning and restructuring variants), and **refinement** (score
and pick the best trajectory via a weighted multi-dimensional reward). Ablations show recombination and revision
are both independently load-bearing — removing either drops performance.

**CONCRETE change to heartgold**: heartgold's 2 parallel attempts per round are evaluated independently and only
the single best (minimax `objective()`) is kept as `winner`; the loser becomes `second` purely as a fallback
lineage, its *technique* is never merged with the winner's. When a round ends with winner and second both
correct (`m["ok"]`) but Pareto-non-dominated (e.g. winner is faster on `bench` but second is faster on one
adversarial benchmark — `ratios()`, `core.py:861-873`), queue one extra idea: "combine the two attached
techniques — [winner's idea] and [second's idea] — into one implementation." This only fires when both survive
and disagree about which benchmark they win, so it's rare and cheap relative to the round budget.
**Expected effect**: potentially a real speedup those two attempts individually missed, for the cost of one
extra attempt only in the (uncommon) case where it's likely to matter. **Cost**: low-medium — needs a
Pareto-dominance check on `ratios()` vectors plus one more queue entry. **Confidence**: medium-high — genuinely
new for heartgold (not on the "already used" exclude list) and directly actionable.

---

## 7. Darwin Gödel Machine — validates heartgold's archive-via-history design; minor tag addition

**Source**: Darwin Gödel Machine (arXiv:2505.22954, 2025) — DGM self-improves SWE-bench 20.0%→50.0% and
Polyglot 14.2%→30.7% over 80 iterations by keeping an *archive of all previously generated agents* (not just
the current best) and sampling from it by performance **and novelty**; ablations show both open-ended
exploration and the full archive are necessary (a pure hill-climbing baseline underperforms). Note: a full
SWE-bench DGM run cost ~$22,000 and took ~2 weeks — this family of technique assumes orders of magnitude more
budget than heartgold's $3/25-min; the relevant transplant is the *principle*, not the scale.

**CONCRETE change to heartgold**: heartgold's `history` list (`core.py:1065`, appended every round at
`1098-1099`) already is a lightweight archive of every attempt's outcome across the *whole* run, not just the
2 live lineages — so the core "don't throw away diversity" lesson is largely already satisfied. The one gap:
`history` entries don't carry a technique tag/category, so `more_ideas()`'s research prompt can't easily tell
the model "here are 3 different *kinds* of approach already covered, find a 4th kind" versus "these 5 attempts
were all micro-optimizations, try an algorithmic change." Add a one-word category tag when an idea is proposed
(the `ideas()`/`more_ideas()` JSON could include `"category"`) and surface the set of *distinct* categories
tried so far in the stall-research prompt. **Expected effect**: marginal, mostly helps avoid the LLM proposing
"flavor variants" of the same strategy after a stall. **Cost**: very low (schema + prompt line change).
**Confidence**: low-medium.

---

## 8. AIDE's tree search — validates heartgold's existing repair/restack design

**Source**: AIDE (arXiv:2502.13138, 2025; aide.ml / github.com/WecoAI/aideml) — tree-structured search over
solution scripts with 3 node types (draft / debug / improve) chosen by a search policy based on node state;
"4x more medals than the best linear agent" on OpenAI's MLE-bench (75 Kaggle competitions).

**Mechanism**: AIDE explicitly branches by node state — draft a fresh solution from an empty root, debug a
broken script, or refine a working one — reusing promising partial solutions rather than discarding and
restarting, which keeps each prompt focused and avoids oversized context.

**CONCRETE change to heartgold**: this is informational/validating rather than new. Heartgold's fast-but-wrong
repair path (`attempt()`, `core.py:1035-1049`) is functionally AIDE's "debug" node type, and the `restack`
mechanism (retry a correct-but-not-faster idea on top of the new best, `core.py:1094-1097`, `1133-1136`) is
AIDE's "improve a working but suboptimal node" — both already match AIDE's design. **No new change
recommended**; this mainly confirms the current repair/restack logic is well-founded, so it should be kept
as-is rather than simplified away. **Confidence**: n/a (validation finding).

---

## 9. CodeMonkeys — a budget sanity check, not a lever to pull

**Source**: CodeMonkeys (arXiv:2501.14723, 2025, Stanford Scaling Intelligence Lab) — 57.4%/66.2% on SWE-bench
Verified, selection via test-based voting + an iterative "selection state machine" across many sampled
trajectories; total cost ~$2,300 for the full benchmark, **~$4.60 per issue**.

**Mechanism**: scales both serial compute (iteratively write-and-run a test script alongside each edit) and
parallel compute (many independent trajectories per issue), then picks among candidates with majority voting
filtered to the top-3, refined by a dedicated selection pass.

**CONCRETE implication for heartgold**: $4.60/issue is ~1.5x heartgold's *entire* $3 budget for a single
candidate-selection step. This is a caution, not a change: heartgold's 2-attempts/round design is already
correctly scaled down from the CodeMonkeys/AlphaEvolve regime (which assumes 10-100x more budget); don't be
tempted to raise `min(2, len(queue))` (`core.py:1075`) to 3+ attempts/round without first checking it doesn't
starve `slice()` floors — at $3 total, more breadth per round means less depth per attempt, which the evidence
elsewhere (EvoScale, S*, below) suggests is the wrong trade at this scale. **Confidence**: high (as a caution).

---

## 10. S* — coverage (sequential debugging) matters more than selection breadth at this budget

**Source**: S* (arXiv:2502.14382, 2025; EMNLP Findings 2025) — "S*: Test Time Scaling for Code Generation."

**Mechanism**: S* is a hybrid of *parallel* scaling (many samples) and *sequential* scaling (iterative
debugging of each sample against public tests/errors before selection), plus "adaptive input synthesis" for the
selection stage — when candidates agree on all known tests, synthesize new distinguishing inputs and run
candidates against each other to break ties, rather than generating test inputs indiscriminately.

**CONCRETE implication for heartgold**: heartgold's identical-output oracle (hundreds of probe inputs recorded
against the *original* code, `oracle()` `core.py:625-685`) is already a stronger correctness signal than S*'s
differential tie-breaking, because it has ground truth rather than just disagreement detection — and DiffSpec
(spec mode) already covers the "synthesize distinguishing inputs" idea for the no-ground-truth case (both are on
the "already used" list). The genuinely transferable lesson is the *coverage vs. selection* framing: S*'s gains
come mostly from giving each sample room to iteratively debug (sequential scaling) rather than from having many
parallel samples to choose from. This reinforces #9's caution — at heartgold's budget, a longer/better single
attempt (current `slice(0.16, floor=0.3)`, `timeout=1500`) is likely worth more than a 3rd parallel attempt with
a thinner slice each. **No code change** beyond what #9 already implies. **Confidence**: medium (reinforcing,
not new).

---

## 11. "Thinking vs. Doing" (TTI) — limited transfer to a prompted (non-RL) agent

**Source**: "Thinking vs. Doing: Agents that Reason by Scaling Test-Time Interaction" (arXiv:2506.07976, 2025;
NeurIPS 2025) — TTI, a curriculum-based online RL method that trains agents to adaptively extend *interaction*
length (acting and observing) instead of just generating longer upfront reasoning traces before acting.

**Mechanism**: shows that letting an agent interact more with its environment (act, observe, adapt) beats
making it "think" longer before a single action, because long upfront reasoning can't incorporate new
information the environment would have given it for free.

**CONCRETE implication for heartgold**: the finding is from RL-trained interactive agents; heartgold's
`claude -p` attempts are a prompted agentic loop (not RL-trained) that already naturally interleaves
reasoning/tool calls/test runs within one session — i.e. it already "does" rather than purely "thinks," so this
paper doesn't identify a new gap. The adjacent, more actionable idea is checkpointing mid-attempt (see #12).
**Confidence**: low that this paper specifically changes anything in heartgold; included for completeness since
the brief named it.

---

## 12. Early-abort of doomed attempts — real idea, blocked by heartgold's current plumbing

**Source**: "Doomed from the Start: Early Abort of LLM Agent Episodes via a Recall-Controlled Probe Cascade"
(arXiv:2607.06503, 2026). Saves 37-47% of inference compute on TextCraft by using lightweight linear probes on
hidden activations to predict episode failure from the *first* interaction round, far earlier than
behavior-only monitors, then applying a distribution-free recall-controlled abort cascade.

**Mechanism**: a cheap classifier watches internal model state during a multi-step episode and kills it the
moment failure becomes predictable, rather than waiting for the full budget/turn limit.

**CONCRETE change to heartgold**: the exact mechanism (hidden-state probes) isn't available — `agent.py`'s
`claude()` (`agent.py:20-55`) calls `subprocess.run(..., capture_output=True, text=True, timeout=timeout)` with
`--output-format json`, i.e. it blocks until the whole session finishes or times out; there is no access to
model internals and no streaming visibility into a session in progress. A *behavioral* proxy is still
implementable: switch to `--output-format stream-json`, and kill the subprocess early if, say, N turns have
passed with no test/benchmark run yet, or the last K tool outputs are repeated failures — freeing that attempt's
remaining `slice()` budget for a repair pass or the next round. **Expected effect**: real but hard to size
without data; each attempt's slice is already fairly tight (~$0.3-0.5), so the save is capped at well under a
full slice, not the 37-47% TextCraft number (that's for much longer RL rollouts). **Cost**: medium-high —
requires reworking the core subprocess/streaming plumbing in `agent.py`, a bigger lift than most items here.
**Confidence**: medium (sound idea, meaningfully more engineering than #1-#3).

---

## 13. Successive halving / Hyperband / UCB — heartgold's stop rule is already roughly this; one refinement

**Source**: Hyperband (Li, Jamieson, DeSalvo, Rostamizadeh & Talwalkar, 2018) treats hyperparameter search as a
non-stochastic infinite-arm bandit: evaluate many configs at a small budget, keep the top `1/η`, repeat at `η`x
budget — "found high-quality configurations 5-30x faster than Bayesian methods." General evolutionary-algorithm
practice combines a hard generation cap with a **stagnation window** (stop if best fitness hasn't improved by
more than ε over the last T generations) — exactly heartgold's `self.stale >= 3` rule (`core.py:1125-1126`).
ShinkaEvolve's UCB1 bandit (#3/#4) is the same family applied to *mutation-operator* selection rather than
hyperparameters.

**CONCRETE change to heartgold**: the existing stop rule (`stale >= 3` stagnation window **or** `small_gains >=
2` — two winning-but-<8%-gain rounds in a row, `core.py:1120-1126`) already matches textbook EA stopping
practice; this is a validation, not a gap. One refinement worth the small cost: also treat **lineage-diversity
collapse** as a stop/pivot signal — when `second`'s objective converges to within, say, 1-2% of `best`'s
objective (`core.py:1117`), the two-lineage population has lost its diversity and further attempts on either
lineage are unlikely to escape the local optimum; that's exactly when to force a `more_ideas()` research round
(`core.py:1127-1129`) even if `self.stale` hasn't hit 3 yet, rather than waiting for 3 full stale rounds to pass
first. **Expected effect**: could trigger useful research rounds 1 round earlier in some runs, saving an
attempt's worth of budget. **Cost**: very low — one extra condition using numbers already computed.
**Confidence**: medium.

---

## Ranked top 5 changes (verified gain per dollar)

1. **Wire up session resumption in the round loop** (#1) — zero research cost, pure bug-fix-shaped change,
   directly increases usable budget per attempt by cutting redundant re-discovery. *Do this first.*
2. **Evaluation cascade: short-circuit `gate()`/`_measure()` on test failure** (#2) — high confidence, low
   cost, reclaims wall-clock time against the hard 25-min limit, which is heartgold's tighter constraint at this
   budget (more so than $).
3. **Idea novelty filter before spending an attempt** (#3) — high confidence, low cost, ShinkaEvolve-grounded;
   directly reduces the chance of burning one of only ~4-8 total attempts on a near-duplicate idea.
4. **Trajectory crossover for Pareto-non-dominated winner/second pairs** (#6) — medium-high confidence,
   SE-Agent-grounded, genuinely new mechanism for heartgold, cheap because it's gated to a rare case.
5. **Diversity-collapse as an extra stall trigger** (#13) — medium confidence, nearly free, tightens heartgold's
   already-sound EA-style stopping rule using numbers it already computes.

(Everything else — bandit model selection, richer diff-based prompts, DGM-style category tags, hidden-state
early-abort, "Thinking vs Doing" — is either lower-confidence at this specific $3/25-min scale, needs
infrastructure heartgold doesn't have yet, or mainly serves to validate design choices heartgold already made.)
