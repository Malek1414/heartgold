# Copyright 2026 Malek Hassan (https://github.com/Malek1414/heartgold)
# SPDX-License-Identifier: Apache-2.0
"""Timing statistics: is a speedup real, and how large is it, with a confidence interval.

A single best-of-3 ratio cannot tell a 5 % gain from machine noise (frequency scaling, caches, other processes;
Mytkowicz et al. 2009, Georges et al. 2007). heartgold re-times close calls interleaved - old, new, old, new - so
drift hits both sides alike, and bootstraps the ratio of medians (criterion.rs and pyperf do the same).
"""
import random, statistics


def hodges_lehmann(xs):
    """Median of all pairwise means: robust to a slow outlier run, more efficient than the plain median."""
    xs = [x for x in xs if x != float("inf")]
    if not xs:
        return float("inf")
    return statistics.median((a + b) / 2 for i, a in enumerate(xs) for b in xs[i:])


def ratio_ci(old, new, n=2000, level=0.95, seed=0):
    """(low, estimate, high) of median(new) / median(old). Below 1.0 means new is faster."""
    old = [x for x in old if x != float("inf")]
    new = [x for x in new if x != float("inf")]
    if not old or not new:
        return (float("inf"),) * 3
    rng = random.Random(seed)
    est = statistics.median(new) / max(statistics.median(old), 1e-12)
    boots = sorted(statistics.median(rng.choices(new, k=len(new))) /
                   max(statistics.median(rng.choices(old, k=len(old))), 1e-12) for _ in range(n))
    a = (1 - level) / 2
    return boots[int(a * n)], est, boots[min(n - 1, int((1 - a) * n))]
