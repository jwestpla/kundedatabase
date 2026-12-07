import itertools
import random
import time

import pytest

from kundedb.route_opt import Problem, held_karp, heuristic, is_valid, nearest_neighbour, optimise, route_cost


def matrix(n, seed, asymmetric=True):
    rng = random.Random(seed)
    pts = [(rng.random() * 100, rng.random() * 100) for _ in range(n)]
    c = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                d = ((pts[i][0] - pts[j][0]) ** 2 + (pts[i][1] - pts[j][1]) ** 2) ** 0.5
                c[i][j] = d * (1 + (0.3 * rng.random() if asymmetric else 0))
    return c


def brute(p):
    best = None
    for perm in itertools.permutations(p.stops):
        if not is_valid(p, perm):
            continue
        cost = route_cost(p, perm)
        if best is None or cost < best[0] - 1e-9:
            best = (cost, list(perm))
    return best


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("end", ["round", "open", "fixed"])
def test_exact_matches_brute_force(seed, end):
    c = matrix(9, seed)
    p = Problem(c, start=0, stops=list(range(1, 8)), end={"round": 0, "open": None, "fixed": 8}[end])
    order = held_karp(p)
    assert is_valid(p, order)
    assert route_cost(p, order) == pytest.approx(brute(p)[0])


@pytest.mark.parametrize("seed", range(4))
def test_locks_are_kept_and_optimal(seed):
    c = matrix(8, seed)
    p = Problem(c, start=0, stops=list(range(1, 8)), end=0, locked={0: 5, 4: 2})
    order = held_karp(p)
    assert order[0] == 5 and order[4] == 2
    assert route_cost(p, order) == pytest.approx(brute(p)[0])
    h = heuristic(p, time_limit=0.2)
    assert is_valid(p, h) and h[0] == 5 and h[4] == 2


def test_known_optimum_on_a_line():
    # points on a line 0..5; start at 0, open end: visit in order
    c = [[abs(i - j) for j in range(6)] for i in range(6)]
    p = Problem(c, start=0, stops=[3, 5, 1, 4, 2], end=None)
    assert optimise(p) == [1, 2, 3, 4, 5]
    # round trip from 0: there and back costs 10 either way
    assert route_cost(Problem(c, 0, [3, 5, 1, 4, 2], end=0), optimise(Problem(c, 0, [3, 5, 1, 4, 2], end=0))) == 10
    # fixed end at 0 from start 5 – the reverse
    assert optimise(Problem(c, start=5, stops=[1, 2, 3, 4], end=0)) == [4, 3, 2, 1]


def test_round_trip_and_open_route_differ():
    # start 0 far left; stops 1 (near) and 2 (far right). Open: 1 then 2. Round trip: same order but
    # asymmetric costs can make the other direction cheaper on the way back.
    c = [[0, 1, 10], [1, 0, 9], [10, 9, 0]]
    assert optimise(Problem(c, 0, [2, 1], end=None)) == [1, 2]
    asym = [[0, 1, 10], [5, 0, 9], [1, 1, 0]]  # 2 -> 0 is cheap, 1 -> 0 is expensive
    assert optimise(Problem(asym, 0, [1, 2], end=0)) == [1, 2]
    assert route_cost(Problem(asym, 0, [1, 2], end=0), [1, 2]) == 1 + 9 + 1


@pytest.mark.parametrize("seed", range(3))
def test_heuristic_close_to_optimum_and_better_than_nearest_neighbour(seed):
    c = matrix(12, seed)
    p = Problem(c, start=0, stops=list(range(1, 11)), end=11)
    exact = route_cost(p, held_karp(p))
    h = heuristic(p, time_limit=0.3)
    assert is_valid(p, h)
    assert route_cost(p, h) <= route_cost(p, nearest_neighbour(p)) + 1e-9
    assert route_cost(p, h) <= exact * 1.03


def test_large_problem_respects_time_limit_and_locks():
    c = matrix(41, 7)
    p = Problem(c, start=0, stops=list(range(1, 41)), end=0, locked={0: 17, 39: 3})
    t0 = time.monotonic()
    order = optimise(p, time_limit=0.5)
    assert time.monotonic() - t0 < 2.5
    assert is_valid(p, order) and order[0] == 17 and order[-1] == 3
    assert route_cost(p, order) <= route_cost(p, nearest_neighbour(p)) + 1e-9


def test_exact_is_fast_enough_for_12_stops():
    c = matrix(13, 3)
    t0 = time.monotonic()
    order = optimise(Problem(c, 0, list(range(1, 13)), end=0))
    assert len(order) == 12 and time.monotonic() - t0 < 3


def test_bad_input():
    c = matrix(4, 1)
    with pytest.raises(ValueError):
        optimise(Problem(c, 0, [1, 1, 2]))
    with pytest.raises(ValueError):
        optimise(Problem(c, 0, [1, 2, 3], locked={5: 1}))
    assert optimise(Problem(c, 0, [2])) == [2] and optimise(Problem(c, 0, [])) == []
