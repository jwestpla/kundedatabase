"""The order of the stops on a route with the shortest total cost (driving time). Pure Python, no packages.

A problem has a cost matrix (cost[i][j] = from node i to node j; may differ by direction), a fixed start node,
the stop nodes to visit, and an end: the start again (round trip), another node (fixed end), or None (open:
the route ends at the last stop). Locked stops keep their position (0-based index in the stop order).

- Up to EXACT_LIMIT stops: Held-Karp dynamic programming – the true optimum (with the locks).
- More stops: nearest neighbour, then 2-opt (reverse a run) and Or-opt (move a run of 1–3 stops) until nothing
  improves; then, while time is left, small random changes ("double bridge") followed by the same local search,
  keeping the best (iterated local search, fixed random seed so results repeat). Locked stops stay in their
  slots; only the free stops move, among the free slots.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Sequence

EXACT_LIMIT = 12
TIME_LIMIT_S = 2.0


@dataclass
class Problem:
    cost: Sequence[Sequence[float]]
    start: int
    stops: list[int]
    end: int | None = None                           # None = open end; == start for a round trip
    locked: dict[int, int] = field(default_factory=dict)  # position -> stop node

    def check(self) -> None:
        if len(set(self.stops)) != len(self.stops):
            raise ValueError("a stop is listed twice")
        for pos, node in self.locked.items():
            if not 0 <= pos < len(self.stops) or node not in self.stops:
                raise ValueError(f"bad lock {pos} -> {node}")
        if len(set(self.locked.values())) != len(self.locked):
            raise ValueError("a stop is locked to two positions")


def route_cost(p: Problem, order: Sequence[int]) -> float:
    """Total cost of visiting `order` (stop nodes) from the start, plus the way to the end (if any)."""
    c = p.cost
    total = 0.0
    prev = p.start
    for node in order:
        total += c[prev][node]
        prev = node
    if p.end is not None:
        total += c[prev][p.end]
    return total


def is_valid(p: Problem, order: Sequence[int]) -> bool:
    return sorted(order) == sorted(p.stops) and all(order[pos] == node for pos, node in p.locked.items())


def optimise(p: Problem, time_limit: float = TIME_LIMIT_S, exact_limit: int = EXACT_LIMIT) -> list[int]:
    p.check()
    if len(p.stops) <= 1:
        return list(p.stops)
    if len(p.stops) <= exact_limit:
        return held_karp(p)
    return heuristic(p, time_limit)


# --- Exact ------------------------------------------------------------------------------------------


def held_karp(p: Problem) -> list[int]:
    """dp[mask][j]: cheapest way from the start through the stops in `mask` (taken in positions 0..k-1, k = the
    number of stops in mask), ending at stop j. Locked positions only accept their stop; locked stops only fit
    their own position."""
    n = len(p.stops)
    c = p.cost
    nodes = p.stops
    locked_at = {pos: nodes.index(node) for pos, node in p.locked.items()}  # position -> stop index
    locked_idx = set(locked_at.values())
    inf = float("inf")
    full = (1 << n) - 1
    dp = [[inf] * n for _ in range(1 << n)]
    parent = [[-1] * n for _ in range(1 << n)]

    def allowed(pos: int, j: int) -> bool:
        if pos in locked_at:
            return locked_at[pos] == j
        return j not in locked_idx

    for j in range(n):
        if allowed(0, j):
            dp[1 << j][j] = c[p.start][nodes[j]]
    by_size: list[list[int]] = [[] for _ in range(n + 1)]
    for mask in range(1, full + 1):
        by_size[bin(mask).count("1")].append(mask)
    for size in range(2, n + 1):
        pos = size - 1
        for mask in by_size[size]:
            row = dp[mask]
            prow = parent[mask]
            for j in range(n):
                bit = 1 << j
                if not mask & bit or not allowed(pos, j):
                    continue
                prev_mask = mask ^ bit
                prev = dp[prev_mask]
                nj = nodes[j]
                best, best_i = inf, -1
                m = prev_mask
                while m:
                    low = m & -m
                    i = low.bit_length() - 1
                    m ^= low
                    v = prev[i]
                    if v < inf:
                        v += c[nodes[i]][nj]
                        if v < best:
                            best, best_i = v, i
                row[j] = best
                prow[j] = best_i
    best, last = inf, -1
    for j in range(n):
        v = dp[full][j]
        if v == inf:
            continue
        if p.end is not None:
            v += c[nodes[j]][p.end]
        if v < best:
            best, last = v, j
    if last < 0:
        raise ValueError("no order satisfies the locks")
    order = []
    mask = full
    while last >= 0:
        order.append(nodes[last])
        prev = parent[mask][last]
        mask ^= 1 << last
        last = prev
    return order[::-1]


# --- Heuristic --------------------------------------------------------------------------------------


def nearest_neighbour(p: Problem) -> list[int]:
    c = p.cost
    free = [s for s in p.stops if s not in p.locked.values()]
    order: list[int] = []
    prev = p.start
    for pos in range(len(p.stops)):
        if pos in p.locked:
            node = p.locked[pos]
        else:
            node = min(free, key=lambda s: c[prev][s])
            free.remove(node)
        order.append(node)
        prev = node
    return order


def heuristic(p: Problem, time_limit: float = TIME_LIMIT_S, seed: int = 1) -> list[int]:
    import random

    deadline = time.monotonic() + time_limit
    base = nearest_neighbour(p)
    slots = [pos for pos in range(len(base)) if pos not in p.locked]  # positions the free stops may use

    def place(free_seq: list[int]) -> list[int]:
        out = list(base)
        for pos, node in zip(slots, free_seq):
            out[pos] = node
        return out

    def cost_of(free_seq: list[int]) -> float:
        return route_cost(p, place(free_seq))

    best_seq = _local_search([base[pos] for pos in slots], cost_of, deadline)
    best = cost_of(best_seq)
    rng = random.Random(seed)
    current, current_cost = best_seq, best
    while time.monotonic() < deadline and len(current) >= 8:
        cand = _local_search(_double_bridge(current, rng), cost_of, deadline)
        cost = cost_of(cand)
        if cost < current_cost - 1e-9:
            current, current_cost = cand, cost
            if cost < best - 1e-9:
                best_seq, best = cand, cost
    return place(best_seq)


def _double_bridge(seq: list[int], rng) -> list[int]:
    """Cut into four parts A B C D and join as A C B D (a change 2-opt can't undo in one step)."""
    n = len(seq)
    a, b, c = sorted(rng.sample(range(1, n), 3))
    return seq[:a] + seq[b:c] + seq[a:b] + seq[c:]


def _local_search(free_seq: list[int], cost_of, deadline: float) -> list[int]:
    best = cost_of(free_seq)
    improved = True
    while improved and time.monotonic() < deadline:
        improved = False
        m = len(free_seq)
        # 2-opt: reverse free_seq[i..k]
        for i in range(m - 1):
            for k in range(i + 1, m):
                cand = free_seq[:i] + free_seq[i:k + 1][::-1] + free_seq[k + 1:]
                cost = cost_of(cand)
                if cost < best - 1e-9:
                    free_seq, best, improved = cand, cost, True
            if time.monotonic() > deadline:
                return free_seq
        # Or-opt: move a run of 1–3 to another place (also reversed)
        for length in (1, 2, 3):
            for i in range(m - length + 1):
                run = free_seq[i:i + length]
                rest = free_seq[:i] + free_seq[i + length:]
                for j in range(len(rest) + 1):
                    if j == i:
                        continue
                    for seg in ((run, run[::-1]) if length > 1 else (run,)):
                        cand = rest[:j] + seg + rest[j:]
                        cost = cost_of(cand)
                        if cost < best - 1e-9:
                            free_seq, best, improved = cand, cost, True
                            rest = None  # restart from the new order
                            break
                    if rest is None:
                        break
                if rest is None or time.monotonic() > deadline:
                    break
            if improved or time.monotonic() > deadline:
                break
    return free_seq
