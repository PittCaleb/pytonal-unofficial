import pytest

from pytonal_unofficial import build_workout_sets

CATALOG = [
    {"id": "bench", "name": "Bench Press", "shortName": "Bench", "countReps": True, "isAlternating": False},
    {"id": "row", "name": "Bent Over Row", "shortName": "Row", "countReps": True, "isAlternating": False},
    {"id": "lunge", "name": "Alternating Lunge", "shortName": "Lunge", "countReps": True, "isAlternating": True},
    {"id": "plank", "name": "Plank", "shortName": "Plank", "countReps": False, "isAlternating": False},
]


def test_superset_alternates_round_by_round():
    sets = build_workout_sets([{"exercises": [
        {"name": "bench press", "sets": 2, "reps": 8},
        {"name": "Bent Over Row", "sets": 3, "spotter": True},
    ]}], CATALOG)
    assert [(s["movementId"], s["round"], s["setGroup"]) for s in sets] == [
        ("bench", 1, 1), ("row", 1, 2), ("bench", 2, 1), ("row", 2, 2), ("row", 3, 2),
    ]
    assert sets[0]["blockStart"] is True and not any(s["blockStart"] for s in sets[1:])
    assert sets[0]["prescribedReps"] == 8
    assert sets[1]["prescribedReps"] == 10 and sets[1]["spotter"] is True
    assert sets[1]["repetitionTotal"] == 3


def test_blocks_number_and_timed_and_alternating_movements():
    sets = build_workout_sets([
        {"exercises": [{"movement_id": "lunge", "sets": 1, "reps": 6}]},
        {"exercises": [{"name": "Plank", "sets": 1}]},
    ], CATALOG)
    lunge, plank = sets
    assert lunge["prescribedReps"] == 12 and lunge["blockNumber"] == 1
    assert plank["blockNumber"] == 2 and plank["blockStart"] is True
    assert plank["prescribedDuration"] == 30 and plank["prescribedResistanceLevel"] == 5
    assert "prescribedReps" not in plank


def test_unknown_movements_are_all_reported():
    with pytest.raises(ValueError) as info:
        build_workout_sets([{"exercises": [
            {"name": "Bench", "sets": 1},  # matches shortName
            {"name": "Squat", "sets": 1},
            {"name": "Press", "sets": 1},
        ]}], CATALOG)
    message = str(info.value)
    assert "'Squat'" in message and "'Press'" in message and "Bench Press" in message


def test_sets_must_be_positive():
    with pytest.raises(ValueError, match="sets"):
        build_workout_sets([{"exercises": [{"name": "Plank", "sets": 0}]}], CATALOG)
