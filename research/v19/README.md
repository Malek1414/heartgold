# Research round for v19

Five research passes, run with `searchify` (web passages and page extraction) plus GitHub, on topics heartgold had
not drawn on before. The full notes, with sources and the exact heartgold function each idea maps to, are next to
this file:

| file | topic |
|---|---|
| [r1-perf.md](r1-perf.md) | why agents fail at real performance work (SWE-fficiency, ECCO, PIE, EffiBench, Mercury, GSO failure modes, PerfCodeGen, SysLLMatic, SBLLM, RAPGen) and benchmarking statistics (Mytkowicz, Stabilizer, Georges et al., criterion, pyperf, hyperfine) |
| [r2-anyrepo.md](r2-anyrepo.md) | working on any repo without setup (ExecutionAgent, Repo2Run, RepoLaunch, SetUpAgent, EnvBench, Installamatic), benchmarks for repos that have none (Codeflash trace and replay), profilers per language, public-API discovery |
| [r3-search.md](r3-search.md) | spending a small budget well (ShinkaEvolve, AlphaEvolve, Darwin Gödel Machine, SE-Agent, AIDE, CodeMonkeys, Satori-SWE, S*, successive halving and bandits) |
| [r4-verify.md](r4-verify.md) | catching cheating agents and proving correctness (ImpossibleBench, METR, School of Reward Hacks, Meta ACH, TestGen-LLM, mutation testing, Hypothesis, metamorphic testing, EquiBench) |
| [r5-goals.md](r5-goals.md) | turning any goal into a measurable objective (Agentless, Otter, Issue2Test, SWT-bench, peak-RSS and bundle-size metrics, Pareto keep rules) and the 2026 competitors (Codeflash, Weco, AlphaEvolve service, ShinkaEvolve, Factory, Cursor) |

## Adopted in v19

- **Goal compiler** (r5 #1): one cheap agent call routes any goal to speed, bug or spec mode and names the target;
  a keyword rule is the fallback. Speed mode no longer needs the words "as fast as possible".
- **Benchmarks for repos without one** (r2 #1, Codeflash): an agent writes the benchmark from real usage (tests,
  README, call sites) into `.heartgold/`, out of reach of every attempt.
- **Bug mode** (r5 #2, Agentless/Otter/Issue2Test): reproduction tests must run and fail on the original code
  (fail-to-pass) before they count; a fix is kept only if they pass and the original tests still do.
- **Harder gate** (r2 #2, r4 #4, ImpossibleBench): benchmark files and test-runner config are restored with the
  tests; a candidate must pass at least as many original tests as the original code; test or harness edits are
  logged as `tamper`.
- **Timing statistics** (r1 #1 and #4): close wins are re-timed interleaved against the current best and kept only if
  the bootstrap 95 % interval of the time ratio is below 1; the report quotes the final speedup with its interval.
- **Evaluation cascade** (r3 #2, AlphaEvolve): a candidate that already failed tests or the oracle skips the
  independent and adversarial benchmarks.

## Backlog, ranked

1. Re-profile after each kept round and push the still-dominant hotspot (r1 #2, SWE-fficiency).
2. Coverage check that the probe inputs reach the changed lines (r4 #1).
3. A memory metric through `/usr/bin/time` peak RSS for every language (r5 #3).
4. One-time setup-and-retry loop when the test command does not run (r2 #3, ExecutionAgent).
5. Novelty filter on ideas before spending an attempt (r3 #3, ShinkaEvolve).
6. Diff-scoped mutation check of heartgold's own tests (r4 #2, Meta ACH).
