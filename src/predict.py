"""Match predictions, backtested on real results (2026-12-18).

Every model sees only the matches played before the one it predicts (TBA's times), across events in date order, so a team's
earlier event counts. The models:

  * avg:   each team's mean alliance score / 3 so far (the simplest scout sheet);
  * opr:   OPR (least squares of alliance scores on the teams) over all earlier matches;
  * parts: our model. FUEL as a rating per team, moved after each match by a share of the alliance's FUEL error (like an EPA;
           FMS counts FUEL per alliance only); TOWER points per robot exactly from FMS's per-station levels, averaged per team;
           foul points as the league's running mean.

Win chance = Phi(margin / S); S and the rates are tuned on the first half of the events (by date) and the numbers reported on the
second half only. Statbotics' published predictions are the outside benchmark (statbotics_compare, when its API answers).

    python src/predict.py                     # the backtest
    python src/predict.py --tune              # the grid search on the first half (prints the best rates)
"""
from __future__ import annotations

import argparse
import math
from collections import defaultdict

import numpy as np

import tba_results as T

# tuned on the first four 2026 Turkish regionals (--tune), 2026-12-18
K_FUEL = 0.5          # share of the alliance FUEL error given to each of its robots' ratings (split three ways)
A_TOWER = 0.5         # weight of the newest match in a team's TOWER average
SIGMA = 45.0           # points: spread of the real margin around the predicted one


def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def ordered(events):
    ms = []
    for e, d in events.items():
        for m in d["matches"]:
            if m["red"].get("fuel") is None:
                continue
            ms.append((e, m))
    ms.sort(key=lambda em: (em[1]["time"] or 0, em[1]["key"]))
    return ms


class Parts:
    name = "parts"

    def __init__(self, k=K_FUEL, a=A_TOWER):
        self.k, self.a = k, a
        self.fuel, self.tower = {}, {}
        self.n_f, self.sum_f, self.n_t, self.sum_t, self.n_foul, self.sum_foul = 0, 0.0, 0, 0.0, 0, 0.0

    def _f(self, t):
        return self.fuel.get(t, self.sum_f / self.n_f if self.n_f else 30.0)

    def _t(self, t):
        return self.tower.get(t, self.sum_t / self.n_t if self.n_t else 5.0)

    def alliance(self, teams):
        foul = self.sum_foul / self.n_foul if self.n_foul else 5.0
        return sum(self._f(t) for t in teams) + sum(self._t(t) for t in teams) + foul

    def fuel_pred(self, teams):
        return sum(self._f(t) for t in teams)

    def update(self, m):
        for c in ("red", "blue"):
            al = m[c]
            pred = self.fuel_pred(al["teams"])
            err = al["fuel"] - pred
            for t in al["teams"]:
                self.fuel[t] = self._f(t) + self.k * err / 3        # each robot moves by k * err / 3
            for i, t in enumerate(al["teams"]):
                pts = T.robot_tower(al, i)
                self.tower[t] = (1 - self.a) * self._t(t) + self.a * pts if t in self.tower else pts
                self.n_t += 1; self.sum_t += pts
            self.n_f += 3; self.sum_f += al["fuel"]
            self.n_foul += 1; self.sum_foul += al.get("foul_points") or 0


class Avg:
    name = "avg"

    def __init__(self):
        self.s, self.n = defaultdict(float), defaultdict(int)
        self.all, self.cnt = 0.0, 0

    def alliance(self, teams):
        base = self.all / self.cnt if self.cnt else 40.0
        return sum(self.s[t] / self.n[t] if self.n[t] else base for t in teams)

    def update(self, m):
        for c in ("red", "blue"):
            for t in m[c]["teams"]:
                self.s[t] += m[c]["score"] / 3; self.n[t] += 1
            self.all += m[c]["score"] / 3; self.cnt += 1


class Opr:
    name = "opr"

    def __init__(self):
        self.rows, self.ys, self.idx, self.x = [], [], {}, None
        self.mean = 40.0

    def alliance(self, teams):
        if self.x is None:
            return 3 * self.mean
        return sum(self.x[self.idx[t]] if t in self.idx else self.mean for t in teams)

    def update(self, m):
        for c in ("red", "blue"):
            for t in m[c]["teams"]:
                self.idx.setdefault(t, len(self.idx))
            self.rows.append([self.idx[t] for t in m[c]["teams"]]); self.ys.append(m[c]["score"])
        n = len(self.idx)
        A = np.zeros((len(self.rows), n))
        for r, row in enumerate(self.rows):
            A[r, row] = 1
        y = np.array(self.ys, float)
        self.mean = y.mean() / 3
        lam = 1.0                                         # a little ridge toward the mean: teams with one match stay sane
        self.x = np.linalg.solve(A.T @ A + lam * np.eye(n), A.T @ y + lam * self.mean)


class Blend:
    """The mean of OPR and parts: OPR sees a team's whole record at once, parts follows its newest matches."""
    name = "blend"

    def __init__(self):
        self.o, self.p = Opr(), Parts()

    def alliance(self, teams):
        return (self.o.alliance(teams) + self.p.alliance(teams)) / 2

    def update(self, m):
        self.o.update(m); self.p.update(m)


def backtest(models, events, test_events, sigma=None):
    """Plays every match in time order; scores predictions on the matches of test_events."""
    res = {mdl.name: {"n": 0, "right": 0, "brier": 0.0, "abs": 0.0, "ties": 0} for mdl in models}
    rows = []
    for e, m in ordered(events):
        preds = {mdl.name: (mdl.alliance(m["red"]["teams"]), mdl.alliance(m["blue"]["teams"])) for mdl in models}
        if e in test_events:
            real = m["red"]["score"] - m["blue"]["score"]
            for name, (r, b) in preds.items():
                s = res[name]
                p = phi((r - b) / ((sigma or {}).get(name) or SIGMA))
                if real == 0:
                    s["ties"] += 1
                    continue
                s["n"] += 1
                s["right"] += (r > b) == (real > 0)
                s["brier"] += (p - (real > 0)) ** 2
                s["abs"] += (abs(r - m["red"]["score"]) + abs(b - m["blue"]["score"])) / 2
            rows.append({"key": m["key"], "real": [m["red"]["score"], m["blue"]["score"]],
                         **{n: [round(r, 1), round(b, 1)] for n, (r, b) in preds.items()}})
        for mdl in models:
            mdl.update(m)
    out = {}
    for n, s in res.items():
        k = max(s["n"], 1)
        out[n] = {"matches": s["n"], "winner_right": round(float(s["right"]) / k, 3), "brier": round(float(s["brier"]) / k, 4),
                  "score_mae": round(float(s["abs"]) / k, 1), "ties_skipped": s["ties"]}
    return out, rows


def halves(events):
    keys = list(events)                                   # start-date order
    h = len(keys) // 2
    return keys[:h], keys[h:]


def tune(events):
    first, _ = halves(events)
    ev = {e: events[e] for e in first}
    best = None
    for k in (0.3, 0.5, 0.7, 0.9, 1.2):
        for a in (0.35, 0.5, 0.7, 0.9):
            for sg in (35.0, 45.0, 55.0, 65.0):
                r, _ = backtest([Parts(k, a)], ev, set(first[1:]), {"parts": sg})   # the first event only warms the ratings up
                score = r["parts"]["brier"]
                if best is None or score < best[0]:
                    best = (score, k, a, sg, r["parts"])
    return best


def sigmas(events):
    """Each model's own S, the one with the best Brier score on the first half (fair to the baselines)."""
    first, _ = halves(events)
    ev = {e: events[e] for e in first}
    out = {}
    for make in (Avg, Opr, Parts, Blend):
        best = None
        for sg in range(25, 101, 5):
            r, _ = backtest([make()], ev, set(first[1:]), {make.name: float(sg)})
            b = r[make.name]["brier"]
            if best is None or b < best[0]:
                best = (b, float(sg))
        out[make.name] = best[1]
    return out


def statbotics_preds(events):
    """{match key: Statbotics' published red win chance and scores}, cached in data/statbotics/<event>.json; {} if unreachable."""
    import json, requests
    from pathlib import Path
    cache = T.ROOT / "data" / "statbotics"
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for e in events:
        p = cache / f"{e}.json"
        if not p.exists():
            try:
                r = requests.get(f"https://api.statbotics.io/v3/matches?event={e}&limit=1000", timeout=30)
                rows = r.json() if r.ok else []
            except (requests.RequestException, ValueError):
                rows = []
            if not rows:
                continue
            p.write_text(json.dumps(rows, separators=(",", ":")))
        for m in json.loads(p.read_text()):
            pr = m.get("pred") or {}
            if pr.get("red_win_prob") is not None:
                out[m["key"]] = (pr["red_win_prob"], pr.get("red_score"), pr.get("blue_score"))
    return out


def compare_statbotics(events, test):
    """Statbotics' predictions scored like ours, on the test matches it has."""
    sb = statbotics_preds(test)
    if not sb:
        return None
    n = right = 0; brier = absd = 0.0
    for e, m in ordered({k: events[k] for k in test}):
        if m["key"] not in sb:
            continue
        real = m["red"]["score"] - m["blue"]["score"]
        if real == 0:
            continue
        p, rs, bs = sb[m["key"]]
        n += 1; right += (p > 0.5) == (real > 0); brier += (p - (real > 0)) ** 2
        if rs is not None:
            absd += (abs(rs - m["red"]["score"]) + abs(bs - m["blue"]["score"])) / 2
    return {"matches": n, "winner_right": round(right / n, 3), "brier": round(brier / n, 4), "score_mae": round(absd / n, 1)}


def hindsight_epa(events, test, epa_file):
    """Both with hindsight, on the test matches: Statbotics' season EPA sums (a saved team_year file, fetched after these
    matches) against our OPR fitted on every match. Neither is a real prediction; it shows which rating describes the matches
    better when both have seen them. The fair test (its pre-match predictions) needs Statbotics' matches API."""
    import json
    epa = {str(k): v.get("epa") for k, v in json.loads(open(epa_file).read())["teams"].items()}
    o = Opr()
    for _, m in ordered(events):
        for c in ("red", "blue"):
            for t in m[c]["teams"]:
                o.idx.setdefault(t, len(o.idx))
            o.rows.append([o.idx[t] for t in m[c]["teams"]]); o.ys.append(m[c]["score"])
    n = len(o.idx); A = np.zeros((len(o.rows), n))
    for r, row in enumerate(o.rows):
        A[r, row] = 1
    y = np.array(o.ys, float); o.mean = y.mean() / 3
    o.x = np.linalg.solve(A.T @ A + np.eye(n), A.T @ y + o.mean)
    num = lambda t: str(t).replace("frc", "")
    res = {k: {"n": 0, "right": 0, "abs": 0.0} for k in ("statbotics_epa", "opr")}
    skipped = 0
    for e, m in ordered({k: events[k] for k in test}):
        real = m["red"]["score"] - m["blue"]["score"]
        es = [[epa.get(num(t)) for t in m[c]["teams"]] for c in ("red", "blue")]
        if real == 0 or any(v is None for side in es for v in side):
            skipped += real != 0
            continue
        preds = {"statbotics_epa": (sum(es[0]), sum(es[1])), "opr": (o.alliance(m["red"]["teams"]), o.alliance(m["blue"]["teams"]))}
        for k, (r, b) in preds.items():
            s = res[k]; s["n"] += 1; s["right"] += (r > b) == (real > 0)
            s["abs"] += (abs(r - m["red"]["score"]) + abs(b - m["blue"]["score"])) / 2
    out = {k: {"matches": s["n"], "winner_right": round(float(s["right"]) / max(s["n"], 1), 3), "score_mae": round(float(s["abs"]) / max(s["n"], 1), 1)}
           for k, s in res.items()}
    out["skipped_no_epa"] = skipped
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tune", action="store_true")
    ap.add_argument("--epa-file", help="a saved Statbotics team_year file ({teams: {num: {epa}}}) for the hindsight comparison")
    a = ap.parse_args(argv)
    events = T.load()
    if a.tune:
        print(tune(events))
        return
    first, second = halves(events)
    print(f"tuned on {first}; tested on {second}")
    sig = sigmas(events)
    print(f"  win-chance spread S per model (tuned on the first half): {sig}")
    res, _ = backtest([Avg(), Opr(), Parts(), Blend()], events, set(second), sig)
    for n, r in res.items():
        print(f"  {n:6s} {r}")
    sb = compare_statbotics(events, second)
    print(f"  statbotics {sb}" if sb else "  statbotics: API not answering, no comparison (run again later)")
    if a.epa_file:
        print(f"  hindsight (both have seen the matches): {hindsight_epa(events, second, a.epa_file)}")


if __name__ == "__main__":
    main()
