import logging
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))
from pytonal_unofficial import TonalClient
from tonal_analyzer import TonalData  # Import your new class


def print_analysis(analysis_list, examined_count, movement_map):
    header = f"{'Movement':<25} | {'Push/Pull':<10} | {'Body':<10} | {'ArmAng':<8} | {'Freq':<5} | {'Vol':<9} | {'Max 1RM':<8} | {'Last 1RM (% Diff)'}"
    print(f"\n=== Analyzing {examined_count} workouts ===")
    print(header)
    print("-" * 100)

    for m in analysis_list:
        m_data = movement_map.get(m['id'], {})

        body = m_data.get("bodyRegion") or "N/A"
        pp = m_data.get("pushPull") or "N/A"
        info = m_data.get("onMachineInfo", {})
        arm_angle = info.get("armAngle") or "N/A"

        vol = m["total_vol"]
        max_rm = m["max_1rm"]
        last_rm = m["last_1rm"]

        if max_rm > 0:
            pct_diff = ((max_rm - last_rm) / max_rm) * 100
            diff_str = "(PR!)" if pct_diff <= 0 else f"(-{pct_diff:.0f}%)"
        else:
            diff_str = ""

        print(f"{m['name']:<25} | {pp:<10} | {body:<10} | {arm_angle:<8} | "
              f"{m['count']:<5} | {vol:>9,} | {max_rm:>7.1f} | {last_rm:>7.1f} {diff_str:>6}")


def main():
    print("\n--- Initializing Tonal Client ---")

    logging.basicConfig(level=logging.DEBUG, format="%(levelname)s - %(message)s")
    tonal = TonalClient()

    # 1. Authenticate
    tonal.login()

    # 2. Instantiate our new data manager
    data_manager = TonalData()

    print("\n--- Fetching Data ---")

    # 3. Pull the raw profile
    raw_profile = tonal.get_profile()
    data_manager.load_profile(raw_profile)
    data_manager.print_header()

    # 4. Load the movement catalog
    catalog = tonal.get_movement_catalog()
    data_manager.load_movement_catalog(catalog)

    # 5. Pull and format Strength Scores
    raw_strength = tonal.get_strength_scores()
    data_manager.load_strength_scores(raw_strength)
    data_manager.print_strength_scores()

    # 6. Display the last 5 workouts efficiently
    last_five = tonal.get_last_workouts(5)
    data_manager.load_workouts(last_five)
    data_manager.print_recent_workouts(count=5)

    # 7. Display detailed last workout information
    if last_five:
        latest = last_five[0]
        display_time = f"{latest['local_date']} at {latest['local_time']}"
        print(f"Displaying details for latest workout: {display_time}")
        data_manager.display_workout_details(latest)

    # 8. Fetch all workouts
    all_activities = tonal.get_all_workout_activities()
    data_manager.load_workouts(all_activities)

    # 9. Print the results
    analysis, count = data_manager.workout_analysis()
    print_analysis(analysis, count, data_manager.movement_map)


if __name__ == "__main__":
    main()
