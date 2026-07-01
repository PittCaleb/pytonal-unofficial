from typing import Dict, Any, Optional
from collections import defaultdict
from datetime import datetime
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class TonalData:
    """
    A class to parse, store, and format raw Tonal API data payloads.
    """

    def __init__(self):
        # Profile specific attributes
        self.first_name: Optional[str] = None
        self.username: Optional[str] = None
        self.total_workouts: int = 0
        self.total_volume: int = 0

        # Data storage
        self.strength_data: Dict[str, Any] = {}
        self.workouts: list = []
        self.movement_map: Dict[str, Dict[str, Any]] = {}

    def load_profile(self, profile_payload: Dict[str, Any]) -> None:
        """Extracts and stores key profile information from the raw JSON."""
        self.first_name = profile_payload.get("firstName", "Unknown")
        self.username = profile_payload.get("username", "Unknown")
        self.total_workouts = profile_payload.get("totalWorkouts") or profile_payload.get("workoutCount") or 0
        self.total_volume = profile_payload.get("totalVolume") or profile_payload.get("volume") or 0

    def print_header(self) -> None:
        """Prints a formatted header using the extracted profile data."""
        if self.username and self.first_name:
            header_text = f"Tonal Data for {self.username} ({self.first_name})"
            print("\n" + "=" * len(header_text))
            print(header_text)

            if self.total_workouts > 0 or self.total_volume > 0:
                print(f"Workouts: {self.total_workouts} | Lifetime Volume: {self.total_volume:,} lbs")

            print("=" * len(header_text) + "\n")
        else:
            print("Profile data not loaded yet.\n")

    def load_strength_scores(self, strength_payload: list) -> None:
        """Extracts and stores strength scores into a structured dictionary."""
        self.strength_data = {}

        for region_data in strength_payload:
            region_name = region_data.get("strengthBodyRegion", "Unknown")
            region_score = region_data.get("score", 0)

            families = {}
            if "familyActivity" in region_data:
                for family in region_data["familyActivity"]:
                    family_name = family.get("strengthFamily", "Unknown")
                    family_score = family.get("score", 0)
                    families[family_name] = round(family_score)

            self.strength_data[region_name] = {
                "score": round(region_score),
                "families": families
            }

    def print_strength_scores(self) -> None:
        """Prints the strength scores in a clean, indented format."""
        if not self.strength_data:
            print("Strength data not loaded yet.\n")
            return

        print("=== Strength Scores ===")
        if "Overall" in self.strength_data:
            print(f"Overall: {self.strength_data['Overall']['score']}")
            print("-" * 23)

        for region, data in self.strength_data.items():
            if region == "Overall":
                continue
            print(f"{region}: {data['score']}")
            for family, score in sorted(data["families"].items()):
                print(f"  - {family}: {score}")
        print("-" * 23 + "\n")

    def load_workouts(self, workouts_payload: list) -> None:
        """Stores workouts in reverse chronological order using the workout's specific timezone."""
        processed_workouts = []

        for workout in workouts_payload:
            # 1. Get the timezone string from the workout, default to NY if missing
            tz_str = workout.get("timezone", "America/New_York")

            try:
                local_tz = ZoneInfo(tz_str)
            except ZoneInfoNotFoundError:
                local_tz = ZoneInfo("America/New_York")

            # 2. Parse the UTC timestamp
            utc_str = workout.get("beginTime", "").replace("Z", "")
            if utc_str:
                # Use 'fromisoformat' which handles the 'Z' (UTC) if present,
                # or we manually ensure UTC context
                dt_utc = datetime.fromisoformat(utc_str).replace(tzinfo=ZoneInfo("UTC"))

                # 3. Convert to the specific timezone of that workout
                dt_local = dt_utc.astimezone(local_tz)

                # Store the localized date and a human-readable local time string
                workout["local_date"] = dt_local.strftime("%Y-%m-%d")
                workout["local_time"] = dt_local.strftime("%H:%M:%S")

            processed_workouts.append(workout)

        # Store reversed for Newest -> Oldest
        self.workouts = processed_workouts[::-1]

    def print_recent_workouts(self, count: int = 5) -> None:
        """Prints a clean summary of the most recent workouts."""
        if not self.workouts:
            print("No workout data loaded.\n")
            return

        print(f"=== Last {count} Workouts ===")
        # Now self.workouts[0] is guaranteed to be the latest
        recent = self.workouts[:count]

        for i, workout in enumerate(recent, 1):
            raw_time = workout.get("beginTime", "")
            date_str = raw_time[:10] if raw_time else "Unknown Date"
            time_str = raw_time[11:19] if raw_time else "Unknown Time"

            volume = workout.get("totalVolume", 0)
            duration = workout.get("totalDuration", 0)

            print(f"{i}. Date: {date_str} | Time: {time_str} | Volume: {volume:,} lbs | Duration: {duration}s")

        print("-" * 23 + "\n")

    def display_workout_details(self, workout_dict: Dict[str, Any]) -> None:
        """Groups and displays workout details by Block and Movement with compact metrics."""

        print("\n=== Workout Summary ===")
        print(f"Recovery Mode:    {workout_dict.get('recoveryWeight')}")
        print(f"Total Duration:   {workout_dict.get('totalDuration', 0)} seconds")
        print(f"Total Volume:     {workout_dict.get('totalVolume', 0):,} lbs")
        print("-" * 75)

        grouped_data = defaultdict(lambda: defaultdict(list))
        for set_act in workout_dict.get("workoutSetActivity", []):
            b_num = set_act.get("blockNumber", 0)
            full_m_id = set_act.get("movementId", "Unknown")
            grouped_data[b_num][full_m_id].append(set_act)

        for block_num in sorted(grouped_data.keys()):
            print(f"\n[Block {block_num}]")
            for movement_id, sets in grouped_data[block_num].items():

                movement_data = self.movement_map.get(movement_id, {})
                movement_name = movement_data.get("name", f"ID: {movement_id[:8]}")
                print(f"  Movement: {movement_name}")

                for s in sets:
                    # Flags (Compact)
                    modes = []
                    if s.get("warmUp"): modes.append("W")
                    if s.get("dropSet"): modes.append("D")
                    if s.get("flex"): modes.append("F")
                    if s.get("chains"): modes.append("C")
                    if s.get("eccentric"): modes.append("E")
                    mode_str = f"[{''.join(modes)}]" if modes else ""

                    # Weights
                    max_wt = s.get("maxWeight", 0)
                    extra_wt = (s.get("romWeight") or s.get("chainsWeight") or s.get("eccentricWeight") or 0)
                    weight_str = f"{max_wt:.1f}" + (f"({extra_wt:.1f})" if extra_wt > 0 else "")

                    # Metrics: formatted to 1 decimal, max 999.9
                    rir = min(s.get("repsInReserve", 0), 999.9)
                    orm = min(s.get("oneRepMax", 0), 999.9)
                    sug_wt = min(s.get("suggestedWeight", 0), 999.9)

                    # Compact Output
                    print(f"    R{s.get('round', 0)}/S{s.get('setGroup', 0)} "
                          f"{mode_str:<8} | Wt:{weight_str:>8} | "
                          f"Reps: {s.get('repCount', 0):<2} | "
                          f"Vol: {s.get('totalVolume', 0):>6,} | "
                          f"RIR:{rir:>5.1f} | "
                          f"1RM:{orm:>5.1f} | "
                          f"Sug:{sug_wt:>5.1f}")
        print("\n" + "-" * 75 + "\n")

    def load_movement_catalog(self, catalog_list: list) -> None:
        """Stores the full movement objects for deep-dive lookup."""
        for m in catalog_list:
            m_id = m.get("id")
            if m_id:
                # Store the entire dictionary 'm' as the value
                self.movement_map[m_id] = m

    def workout_analysis(self, last_workouts: Optional[int] = None, since_workouts: Optional[str] = None) -> tuple[list, int]:
        """
        Analyzes workouts and returns movement metrics (Count, Max 1RM, Last 1RM, and Date).
        """
        target_workouts = self.workouts

        if last_workouts:
            target_workouts = target_workouts[:last_workouts]
        elif since_workouts:
            target_workouts = [w for w in target_workouts if w.get("local_date", "") >= since_workouts]

        workout_count = len(target_workouts)  # Capture this for the header

        movement_stats = {}

        for workout in target_workouts:
            workout_date = workout.get("local_date", "0000-00-00")

            # Track stats for movements within this specific workout (de-duplication)
            workout_movements = {}
            for set_act in workout.get("workoutSetActivity", []):
                m_id = set_act.get("movementId")
                if not m_id: continue

                if m_id not in workout_movements:
                    workout_movements[m_id] = {"vol": 0, "max_1rm": 0}

                workout_movements[m_id]["vol"] += set_act.get("totalVolume", 0)
                workout_movements[m_id]["max_1rm"] = max(workout_movements[m_id]["max_1rm"],
                                                         set_act.get("oneRepMax", 0))

            # Aggregate into master stats
            for m_id, stats in workout_movements.items():
                if m_id not in movement_stats:
                    movement_stats[m_id] = {
                        "id": m_id,
                        "name": self.movement_map.get(m_id, {}).get("name", m_id[:8]),
                        "count": 0,
                        "total_vol": 0,  # Ensure this key is initialized
                        "total_reps": 0,
                        "max_1rm": 0,
                        "last_1rm": 0,
                        "last_date": "0000-00-00"
                    }

                movement_stats[m_id]["count"] += 1
                # Add this line to update the volume
                movement_stats[m_id]["total_vol"] += stats["vol"]

                movement_stats[m_id]["max_1rm"] = max(movement_stats[m_id]["max_1rm"], stats["max_1rm"])

                # Keep track of the most recent 1RM
                if workout_date >= movement_stats[m_id]["last_date"]:
                    movement_stats[m_id]["last_date"] = workout_date
                    movement_stats[m_id]["last_1rm"] = stats["max_1rm"]

        return sorted(movement_stats.values(), key=lambda x: x["count"], reverse=True), workout_count