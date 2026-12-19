"""
Builds the set rows Tonal's custom-workout endpoints expect from a simple description.

Ported from the workout builder in Jeff Otano's tonal-mcp
(https://github.com/JeffOtano/tonal-mcp, MIT licensed).

A workout is a list of blocks. Each block is a list of exercises that alternate round
by round, which is how Tonal runs supersets and circuits:

    blocks = [
        {"exercises": [
            {"name": "Bench Press", "sets": 3, "reps": 10},
            {"name": "Bent Over Row", "sets": 3, "reps": 10, "spotter": True},
        ]},
        {"exercises": [{"name": "Plank", "sets": 2, "duration": 45}]},
    ]

Each exercise needs "name" (an exact Tonal movement name, case ignored) or
"movement_id", plus "sets". Rep-counted movements take "reps" (per side for alternating
movements, default 10); timed movements take "duration" in seconds (default 30).
Optional flags: spotter, eccentric, chains, burnout, drop_set, warm_up.
"""

from typing import Any, Dict, List, Optional

DEFAULT_REPS = 10
DEFAULT_DURATION_SECONDS = 30
DURATION_RESISTANCE_LEVEL = 5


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
        rounds = max([_sets(e) for e, _ in exercises] or [0])
        for round_number in range(1, rounds + 1):
            for exercise_index, (exercise, movement) in enumerate(exercises):
                if round_number > _sets(exercise):
                    continue
                block_rows.append(_build_set(exercise, movement, block_index + 1, exercise_index + 1,
                                             round_number, block_start=not block_rows))
        rows.extend(block_rows)
    return rows


def _sets(exercise: Dict[str, Any]) -> int:
    sets = exercise.get("sets")
    if not isinstance(sets, int) or sets < 1:
        raise ValueError(f"Exercise {exercise.get('name') or exercise.get('movement_id')!r} needs 'sets' of 1 or more.")
    return sets


def _flag(exercise: Dict[str, Any], snake: str, camel: Optional[str] = None) -> bool:
    return bool(exercise.get(snake, exercise.get(camel, False) if camel else False))


def _build_set(exercise: Dict[str, Any], movement: Dict[str, Any], block_number: int, set_group: int,
               round_number: int, block_start: bool) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "movementId": movement["id"],
        "blockStart": block_start,
        "blockNumber": block_number,
        "setGroup": set_group,
        "round": round_number,
        "repetition": round_number,
        "repetitionTotal": _sets(exercise),
        "burnout": _flag(exercise, "burnout"),
        "spotter": _flag(exercise, "spotter"),
        "eccentric": _flag(exercise, "eccentric"),
        "chains": _flag(exercise, "chains"),
        "flex": False,
        "warmUp": _flag(exercise, "warm_up", "warmUp"),
        "dropSet": _flag(exercise, "drop_set", "dropSet"),
        "weightPercentage": 100,
        "description": "",
    }
    if movement.get("countReps") is False:
        row["prescribedDuration"] = _positive_or(exercise.get("duration"), DEFAULT_DURATION_SECONDS)
        row["prescribedResistanceLevel"] = DURATION_RESISTANCE_LEVEL
    else:
        # Tonal counts both sides of an alternating movement; callers give reps per side.
        reps = _positive_or(exercise.get("reps"), DEFAULT_REPS)
        row["prescribedReps"] = reps * 2 if movement.get("isAlternating") else reps
    return row


def _positive_or(value: Any, fallback: int) -> Any:
    """Tonal rejects zero or negative targets with HTTP 400."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else fallback
