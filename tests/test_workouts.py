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


def _shape(rows):
    return [(r["movementId"], r["round"], r["repetition"], r["repetitionTotal"], r.get("prescribedReps"),
             r["warmUp"], r["weightPercentage"]) for r in rows]


def test_warm_ups_take_the_first_round_like_tonals_own_builder():
    # Same layout as a custom saved by Tonal's app: warm-ups for two of four movements.
    rows = build_workout_sets([{"exercises": [
        {"name": "Bench Press", "sets": 2, "reps": 10, "warm_up": True},
        {"name": "Bent Over Row", "sets": 2, "reps": [12, 8], "warm_up": True, "warm_up_reps": 6},
        {"name": "Alternating Lunge", "sets": 1, "reps": 5},
    ]}], CATALOG)
    assert _shape(rows) == [
        ("bench", 1, 1, 3, 10, True, 60),
        ("row", 1, 1, 3, 6, True, 60),
        ("bench", 2, 2, 3, 10, False, 100),
        ("row", 2, 2, 3, 12, False, 100),
        ("lunge", 2, 1, 1, 10, False, 100),
        ("bench", 3, 3, 3, 10, False, 100),
        ("row", 3, 3, 3, 8, False, 100),
    ]
    assert rows[0]["blockStart"] and not any(r["blockStart"] for r in rows[1:])


def test_a_block_without_warm_ups_starts_at_round_one():
    rows = build_workout_sets([
        {"exercises": [{"name": "Bench Press", "sets": 1, "warm_up": True}]},
        {"exercises": [{"name": "Bent Over Row", "sets": 2, "reps": [10, 12]}]},
    ], CATALOG)
    assert _shape(rows)[2:] == [("row", 1, 1, 2, 10, False, 100), ("row", 2, 2, 2, 12, False, 100)]
    assert rows[1]["blockStart"] is False and rows[2]["blockStart"] is True


def test_smart_flex_and_the_other_modes_go_on_every_row():
    rows = build_workout_sets([{"exercises": [
        {"name": "Bench Press", "sets": 2, "flex": True, "spotter": True, "warm_up": True},
        {"name": "Bent Over Row", "sets": 2, "chains": True, "burnout": True},
        {"name": "Alternating Lunge", "sets": 2, "eccentric": True, "drop_set": True},
    ]}], CATALOG)
    bench = [r for r in rows if r["movementId"] == "bench"]
    assert all(r["flex"] and r["spotter"] and not r["chains"] for r in bench)
    assert all(r["chains"] and r["burnout"] and not r["flex"] for r in rows if r["movementId"] == "row")
    assert all(r["eccentric"] and r["dropSet"] for r in rows if r["movementId"] == "lunge")


def test_per_set_durations_for_timed_movements():
    rows = build_workout_sets([{"exercises": [{"name": "Plank", "sets": 3, "duration": [30, 45, 60]}]}], CATALOG)
    assert [r["prescribedDuration"] for r in rows] == [30, 45, 60]


def test_warm_up_on_a_timed_movement_uses_the_first_duration():
    rows = build_workout_sets([{"exercises": [{"name": "Plank", "sets": 1, "duration": [40], "warm_up": True}]}],
                              CATALOG)
    assert [(r["prescribedDuration"], r["warmUp"]) for r in rows] == [(40, True), (40, False)]


def test_a_reps_list_must_have_one_value_per_set():
    with pytest.raises(ValueError, match="3 sets but 2 'reps'"):
        build_workout_sets([{"exercises": [{"name": "Bench Press", "sets": 3, "reps": [10, 8]}]}], CATALOG)


def test_bad_values_in_a_reps_list_fall_back_to_the_default():
    rows = build_workout_sets([{"exercises": [{"name": "Bench Press", "sets": 2, "reps": [0, 12]}]}], CATALOG)
    assert [r["prescribedReps"] for r in rows] == [10, 12]


def test_a_drop_set_on_the_last_set_only_like_tonals_coach_workouts():
    # "Chest and Triceps Drop Sets": warm-up, a regular set with Spotter, then a drop set without it.
    rows = build_workout_sets([{"exercises": [
        {"name": "Bench Press", "sets": 2, "reps": 8, "warm_up": True, "warm_up_reps": 6,
         "spotter": [True, False], "drop_set": [False, True]},
    ]}], CATALOG)
    assert [(r["round"], r["prescribedReps"], r["warmUp"], r["spotter"], r["dropSet"]) for r in rows] == [
        (1, 6, True, True, False), (2, 8, False, True, False), (3, 8, False, False, True)]


def test_a_warm_up_is_never_a_drop_set():
    rows = build_workout_sets([{"exercises": [{"name": "Bench Press", "sets": 2, "warm_up": True, "drop_set": True}]}],
                              CATALOG)
    assert [r["dropSet"] for r in rows] == [False, True, True]


def test_a_mode_list_must_have_one_value_per_set():
    with pytest.raises(ValueError, match="2 sets but 3 'drop_set'"):
        build_workout_sets([{"exercises": [{"name": "Bench Press", "sets": 2, "drop_set": [False, False, True]}]}],
                           CATALOG)


def test_a_lift_can_run_for_time_at_its_usual_weight():
    rows = build_workout_sets([{"exercises": [
        {"name": "Alternating Lunge", "sets": 2, "timed": True, "duration": [30, 45], "warm_up": True},
    ]}], CATALOG)
    assert [(r["prescribedDuration"], r["warmUp"]) for r in rows] == [(30, True), (30, False), (45, False)]
    assert not any("prescribedReps" in r or "prescribedResistanceLevel" in r for r in rows)
    assert rows[0]["weightPercentage"] == 60 and rows[1]["weightPercentage"] == 100


def test_timed_can_change_set_by_set():
    rows = build_workout_sets([{"exercises": [
        {"name": "Bench Press", "sets": 3, "timed": [False, False, True], "reps": [10, 8, 0], "duration": 40},
    ]}], CATALOG)
    assert [(r.get("prescribedReps"), r.get("prescribedDuration")) for r in rows] == [(10, None), (8, None), (None, 40)]


def test_a_timed_lift_defaults_to_thirty_seconds():
    rows = build_workout_sets([{"exercises": [{"name": "Bench Press", "sets": 1, "timed": True, "reps": 12}]}], CATALOG)
    assert rows[0]["prescribedDuration"] == 30 and "prescribedReps" not in rows[0]
