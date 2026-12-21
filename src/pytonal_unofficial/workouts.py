"""
Builds the set rows Tonal's custom-workout endpoints expect from a simple description.

Ported from the workout builder in Jeff Otano's tonal-mcp
(https://github.com/JeffOtano/tonal-mcp, MIT licensed).

A workout is a list of blocks. Each block is a list of exercises that alternate round
by round, which is how Tonal runs supersets and circuits:

    blocks = [
        {"exercises": [
            {"name": "Bench Press", "sets": 3, "reps": [12, 10, 8], "warm_up": True},
            {"name": "Bent Over Row", "sets": 3, "reps": 10, "spotter": True, "flex": True},
        ]},
        {"exercises": [{"name": "Plank", "sets": 2, "duration": 45}]},
    ]

Each exercise needs "name" (an exact Tonal movement name, case ignored) or
"movement_id", plus "sets". Rep-counted movements take "reps" (per side for alternating
movements, default 10); timed movements take "duration" in seconds (default 30). Either
can be one number for every set or a list with one number per set.
"timed": True runs a rep-counted movement for time instead, at your usual weight, as Tonal's
own workouts often do ("30 seconds of Goblet Squats"): its sets take "duration" rather than
"reps". It can also be a list with one True/False per set, each set then taking its number
from "duration" or "reps" (a list there has one entry per set; the other kind's are ignored).
Optional flags: spotter, eccentric, chains, flex (Smart Flex), burnout, drop_set, warm_up.
The modes (all but warm_up) can be True for every set or a list with one True/False per
set, e.g. "drop_set": [False, True] for a regular set followed by a drop set, as in
Tonal's own coach workouts.

A warm-up is one extra set before the first working set, at 60% weight, with the reps and
modes of the first working set (never a drop set) unless "warm_up_reps" says otherwise. It does not count toward
"sets". Tonal puts every warm-up of a block in the block's first round, so when any
exercise in a block has one, the working sets of the whole block start in round 2.
"""

from typing import Any, Dict, List, Optional

DEFAULT_REPS = 10
DEFAULT_DURATION_SECONDS = 30
DURATION_RESISTANCE_LEVEL = 5
WARM_UP_WEIGHT_PERCENTAGE = 60


def resolve_movement(exercise: Dict[str, Any], movements: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Finds the catalog movement for an exercise by movement_id or exact name. Raises ValueError if none."""
    movement_id = exercise.get("movement_id") or exercise.get("movementId")
    if movement_id:
        for movement in movements:
            if movement.get("id") == movement_id:
                return movement
        raise ValueError(f"Movement ID {movement_id!r} is not in Tonal's catalog.")

    name = (exercise.get("name") or "").strip()
    if not name:
        raise ValueError("Each exercise needs a 'name' or a 'movement_id'.")

    wanted = name.casefold()
    for field in ("name", "shortName"):
        matches = [m for m in movements if str(m.get(field) or "").casefold() == wanted]
        if len(matches) == 1:
            return matches[0]

    close = sorted(m.get("name", "") for m in movements if wanted in str(m.get("name") or "").casefold())[:5]
    hint = f" Closest: {', '.join(close)}." if close else ""
    raise ValueError(f"{name!r} is not an exact Tonal movement name.{hint}")


def build_workout_sets(blocks: List[Dict[str, Any]], movements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Expands blocks into Tonal's one-row-per-set payload, for get_workout_estimate(),
    create_custom_workout() and update_custom_workout(). `movements` is the catalog
    from TonalClient.get_movement_catalog(). Reports every unknown exercise at once.
    """
    problems: List[str] = []
    resolved_blocks: List[List[Dict[str, Any]]] = []
    for block in blocks:
        resolved = []
        for exercise in block.get("exercises", []):
            try:
                resolved.append((exercise, resolve_movement(exercise, movements)))
            except ValueError as error:
                problems.append(str(error))
        resolved_blocks.append(resolved)

    if problems:
        raise ValueError("Could not match these exercises to Tonal movements:\n- " + "\n- ".join(problems))

    rows: List[Dict[str, Any]] = []
    for block_index, exercises in enumerate(resolved_blocks):
        block_rows: List[Dict[str, Any]] = []
        warm_up_round = any(_flag(e, "warm_up", "warmUp") for e, _ in exercises)
        rounds = max([_sets(e) for e, _ in exercises] or [0])
        done = [0] * len(exercises)  # rows written so far per exercise: its "repetition" counter

        def add(exercise, movement, exercise_index, round_number, target, set_index):
            done[exercise_index] += 1
            block_rows.append(_build_set(exercise, movement, block_index + 1, exercise_index + 1, round_number,
                                         done[exercise_index], target, set_index, block_start=not block_rows))

        if warm_up_round:
            for exercise_index, (exercise, movement) in enumerate(exercises):
                if _flag(exercise, "warm_up", "warmUp"):
                    first = _targets(exercise, movement)[0]
                    warm_target = first if _is_timed(exercise, movement, 0) else _positive_or(
                        exercise.get("warm_up_reps", exercise.get("warmUpReps")), first)
                    add(exercise, movement, exercise_index, 1, warm_target, set_index=None)

        offset = 1 if warm_up_round else 0
        for round_number in range(1, rounds + 1):
            for exercise_index, (exercise, movement) in enumerate(exercises):
                if round_number > _sets(exercise):
                    continue
                add(exercise, movement, exercise_index, round_number + offset,
                    _targets(exercise, movement)[round_number - 1], set_index=round_number - 1)
        rows.extend(block_rows)
    return rows


def _sets(exercise: Dict[str, Any]) -> int:
    sets = exercise.get("sets")
    if not isinstance(sets, int) or isinstance(sets, bool) or sets < 1:
        raise ValueError(f"Exercise {_label(exercise)!r} needs 'sets' of 1 or more.")
    return sets


def _label(exercise: Dict[str, Any]) -> Any:
    return exercise.get("name") or exercise.get("movement_id") or exercise.get("movementId")


def _is_timed(exercise: Dict[str, Any], movement: Dict[str, Any], set_index: int) -> bool:
    """Whether a working set runs for time: always for a timed movement, else when "timed" says so."""
    return movement.get("countReps") is False or _mode(exercise, "timed", None, set_index)


def _targets(exercise: Dict[str, Any], movement: Dict[str, Any]) -> List[Any]:
    """One rep count (or duration) per working set, from a single number or a list of them."""
    sets = _sets(exercise)
    out = []
    for set_index in range(sets):
        timed = _is_timed(exercise, movement, set_index)
        field = "duration" if timed else "reps"
        value = exercise.get(field)
        if isinstance(value, (list, tuple)):
            if len(value) != sets:
                raise ValueError(f"Exercise {_label(exercise)!r} has {sets} sets but {len(value)} '{field}' values.")
            value = value[set_index]
        out.append(_positive_or(value, DEFAULT_DURATION_SECONDS if timed else DEFAULT_REPS))
    return out


def _mode(exercise: Dict[str, Any], snake: str, camel: Optional[str], set_index: int) -> bool:
    """A mode for one working set: True/False for every set, or a list with one value per set."""
    value = exercise.get(snake, exercise.get(camel, False) if camel else False)
    if isinstance(value, (list, tuple)):
        if len(value) != _sets(exercise):
            raise ValueError(f"Exercise {_label(exercise)!r} has {_sets(exercise)} sets but {len(value)} "
                             f"'{snake}' values.")
        return bool(value[set_index])
    return bool(value)


def _flag(exercise: Dict[str, Any], snake: str, camel: Optional[str] = None) -> bool:
    return bool(exercise.get(snake, exercise.get(camel, False) if camel else False))


def _build_set(exercise: Dict[str, Any], movement: Dict[str, Any], block_number: int, set_group: int,
               round_number: int, repetition: int, target: Any, set_index: Optional[int],
               block_start: bool) -> Dict[str, Any]:
    """One row. set_index is the working set (from 0), or None for the warm-up, which takes the first set's modes."""
    warm_up = set_index is None
    at = 0 if warm_up else set_index
    row: Dict[str, Any] = {
        "movementId": movement["id"],
        "blockStart": block_start,
        "blockNumber": block_number,
        "setGroup": set_group,
        "round": round_number,
        "repetition": repetition,
        "repetitionTotal": _sets(exercise) + (1 if _flag(exercise, "warm_up", "warmUp") else 0),
        "burnout": _mode(exercise, "burnout", None, at),
        "spotter": _mode(exercise, "spotter", None, at),
        "eccentric": _mode(exercise, "eccentric", None, at),
        "chains": _mode(exercise, "chains", None, at),
        "flex": _mode(exercise, "flex", None, at),
        "warmUp": warm_up,
        # Tonal never marks a warm-up as a drop set, even when every working set is one.
        "dropSet": not warm_up and _mode(exercise, "drop_set", "dropSet", at),
        "weightPercentage": WARM_UP_WEIGHT_PERCENTAGE if warm_up else 100,
        "description": "",
    }
    if movement.get("countReps") is False:
        row["prescribedDuration"] = target
        row["prescribedResistanceLevel"] = DURATION_RESISTANCE_LEVEL
    elif _is_timed(exercise, movement, at):
        # A lift done for time, at the usual weight: Tonal's own workouts give these a duration and no reps.
        row["prescribedDuration"] = target
    else:
        # Tonal counts both sides of an alternating movement; callers give reps per side.
        row["prescribedReps"] = target * 2 if movement.get("isAlternating") else target
    return row


def _positive_or(value: Any, fallback: int) -> Any:
    """Tonal rejects zero or negative targets with HTTP 400."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else fallback
