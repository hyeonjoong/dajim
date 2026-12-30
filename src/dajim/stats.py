"""Intervals that respect sessions, and a test for late against early."""

from __future__ import annotations

import math
import random

Z = 1.959964
ENOUGH = 6  # with fewer informative sessions no result could reach p < 0.05
DRAWS = 20_000


def interval(groups: list[tuple[int, int]]) -> tuple[float, float] | None:
    """95% interval for a share, from (kept, occasions) per session.

    A Wilson interval on an effective sample size: occasions in one session resemble each other, so they count
    for less than as many separate ones. When all or none were kept that resemblance cannot be estimated, and
    the number of sessions is used. None with a single session, which cannot show how sessions differ.
    """
    groups = [g for g in groups if g[1]]
    k = len(groups)
    if k < 2:
        return None
    n = sum(g[1] for g in groups)
    p = sum(g[0] for g in groups) / n
    if p in (0, 1):
        size = float(k)
    else:
        var = k / (k - 1) * sum((x - p * m) ** 2 for x, m in groups) / n**2
        size = n / max(1.0, var / (p * (1 - p) / n))
    mid = (p + Z * Z / (2 * size)) / (1 + Z * Z / size)
    half = Z * math.sqrt(p * (1 - p) / size + Z * Z / (4 * size * size)) / (1 + Z * Z / size)
    return max(0.0, mid - half), min(1.0, mid + half)


def compare(sessions: list[list[tuple[bool, bool]]]) -> dict:
    """Is the rule broken more often in one part of a session? Input per session: (kept, in the later part).

    Each session is compared with itself: breaches in the later part minus the number expected if its breaches
    were spread evenly over its occasions. Two tests look at the sum of these differences and the larger p counts.
    One deals the breaches of each session out again at random, which allows for parts of unequal size. The other
    flips the signs of the differences, which allows for breaches that come in clusters.
    """
    early = [k for s in sessions for k, late in s if not late]
    late = [k for s in sessions for k, late in s if late]
    scores, tables = [], []
    for s in sessions:
        n, b, n_late = len(s), sum(not k for k, _ in s), sum(x for _, x in s)
        if 0 < b < n and 0 < n_late < n:
            scores.append(sum(not k for k, x in s if x) - n_late * b / n)
            tables.append((n, b, n_late))
    out = {"early": [early.count(False), len(early)], "late": [late.count(False), len(late)], "sessions": len(scores), "p": None, "more_late": sum(scores) > 0}
    if len(scores) < ENOUGH:
        return out
    seen = abs(sum(scores)) - 1e-9
    if len(scores) <= 14:
        sums = [0.0]
        for x in scores:
            sums = [a + b for a in sums for b in (x, -x)]
        out["p"] = sum(abs(a) >= seen for a in sums) / len(sums)
    else:
        rng = random.Random(1)
        hits = sum(abs(sum(x if rng.random() < 0.5 else -x for x in scores)) >= seen for _ in range(DRAWS))
        out["p"] = (hits + 1) / (DRAWS + 1)
    out["p"] = max(out["p"], dealt(tables, abs(sum(scores))))
    return out


def dealt(tables: list[tuple[int, int, int]], seen: float) -> float:
    """Chance of a difference of at least `seen` when each session's breaches fall on its occasions at random.

    Per session: occasions, breaches, occasions in the later part. Exact, or the normal curve for large counts.
    """
    mean = sum(b * m / n for n, b, m in tables)
    if sum(min(b, m) for _, b, m in tables) > 1500:
        var = sum(b * m * (n - b) * (n - m) / (n * n * (n - 1)) for n, b, m in tables)
        return math.erfc(max(0.0, seen - 0.5) / math.sqrt(2 * var))
    total = [1.0]
    for n, b, m in tables:
        one = [math.comb(m, x) * math.comb(n - m, b - x) / math.comb(n, b) if b - x <= n - m else 0.0 for x in range(min(b, m) + 1)]
        new = [0.0] * (len(total) + len(one) - 1)
        for i, a in enumerate(total):
            for j, c in enumerate(one):
                new[i + j] += a * c
        total = new
    return min(1.0, sum(p for x, p in enumerate(total) if abs(x - mean) >= seen - 1e-9))


def holm(ps: list[float]) -> list[float]:
    """Adjusted p values for several tests at once."""
    order, out, top = sorted(range(len(ps)), key=lambda i: ps[i]), [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        top = max(top, min(1.0, ps[i] * (len(ps) - rank)))
        out[i] = top
    return out
