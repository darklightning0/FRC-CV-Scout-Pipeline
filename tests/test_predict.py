"""Match predictions (predict.py) and the TBA records they read (tba_results.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import predict as P  # noqa: E402
import tba_results as T  # noqa: E402


def al(teams, fuel, end=("None", "None", "None"), auto=("None", "None", "None"), foul=0):
    tower = sum(T.TOWER_END.get(x, 0) for x in end) + sum(T.TOWER_AUTO.get(x, 0) for x in auto)
    return {"teams": list(teams), "fuel": fuel, "score": fuel + tower + foul, "tower_end": list(end), "tower_auto": list(auto),
            "tower_points": tower, "foul_points": foul}


def match(i, red, blue):
    return {"key": f"ev_qm{i}", "level": "qm", "time": 1000 + i, "red": red, "blue": blue,
            "winner": "red" if red["score"] > blue["score"] else "blue" if blue["score"] > red["score"] else ""}


def test_tower_points_per_robot():
    a = al("123", 0, end=("Level1", "Level3", "None"), auto=("Level1", "None", "None"))
    assert [T.robot_tower(a, i) for i in range(3)] == [25, 30, 0]


def test_a_strong_team_is_found_and_predicted_to_win():
    # team "1" scores 60 FUEL a match, everyone else 20: it should end with the top rating and its alliance favoured
    ms = []
    others = [str(t) for t in range(2, 12)]
    for i in range(40):
        a = ["1", others[i % 10], others[(i + 3) % 10]]
        b = [others[(i + 5) % 10], others[(i + 7) % 10], others[(i + 1) % 10]]
        ms.append(match(i, al(a, 100), al(b, 60)))
    model = P.Parts()
    for m in ms:
        model.update(m)
    assert max(model.fuel, key=model.fuel.get) == "1"
    assert model.alliance(["1", "2", "3"]) > model.alliance(["4", "5", "6"])


def test_climbs_are_per_robot():
    model = P.Parts(a=1.0)
    model.update(match(0, al("123", 50, end=("Level3", "None", "None")), al("456", 50)))
    assert model.tower["1"] == 30 and model.tower["2"] == 0


def test_backtest_never_uses_the_match_it_predicts():
    # one match only: every model predicts it from nothing, so all predict the same for both alliances
    ev = {"ev": {"event": "ev", "start": "2026-01-01", "matches": [match(0, al("123", 90), al("456", 10))]}}
    res, rows = P.backtest([P.Avg(), P.Opr(), P.Parts()], ev, {"ev"})
    for name in ("avg", "opr", "parts"):
        assert rows[0][name][0] == rows[0][name][1]
        assert res[name]["matches"] == 1
