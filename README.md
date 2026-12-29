# pytonal-unofficial

> **⚠️ Disclaimer:** This is an unofficial, reverse-engineered Python client for Tonal. It is not affiliated with, endorsed by, or connected to Tonal in any way. 
>
> **🙏 Acknowledgments:** This project was made possible by, and is heavily based on, the reverse-engineering work of [Jeff Otano](https://github.com/JeffOtano), first in their roni AI application and now in [tonal-mcp](https://github.com/JeffOtano/tonal-mcp) (MIT licensed), whose workout builder this package ports to Python.

`pytonal-unofficial` is a lightweight Python wrapper around Tonal's internal API. It allows users to authenticate, retrieve their workout history, analyze strength scores, and explore the movement catalog programmatically.

---

## Installation

Requires Python 3.11 or newer. You can install the package via pip:

```bash
pip install pytonal-unofficial
```

## Authentication & Setup
To use this client, you need your Tonal login credentials and the public Auth0 client_id used by the Tonal application ecosystem. For security and liability reasons, this client_id is not distributed with this package.
It is highly recommended to set these as environment variables rather than hardcoding them into your scripts:
```bash
export TONAL_EMAIL="your_email@example.com"
export TONAL_PASSWORD="your_password"
export TONAL_CLIENT_ID="the_public_auth0_client_id"
```

## Quick Start
Here is a basic example of how to authenticate and fetch your most recent workout data.
```python 
from pytonal_unofficial import TonalClient

# Initialize the client 
# (It will automatically pick up credentials from the environment variables)
client = TonalClient()

# Authenticate with Auth0 and establish the session
client.login()

# You MUST call get_profile() first. This fetches your internal Tonal User ID 
# which is required for almost all other endpoint calls.
profile = client.get_profile()
print(f"Logged in successfully. User ID: {client.user_id}")

# Fetch your current Strength Scores
scores = client.get_strength_scores()
print(scores)

# Fetch your 5 most recent workouts
recent_workouts = client.get_last_workouts(num=5)
```

## Signing In Without Keeping Credentials (Web Apps)
By default, `login()` also asks Tonal for a refresh token, so a long-running script can renew its session without the password. A web app that signs in other people usually shouldn't hold anything that outlives the user's session. Two options support that:

```python
from pytonal_unofficial import TonalClient, TonalAuthError

# At sign-in: use the password once and ask for no refresh token.
client = TonalClient(email=email, password=password, client_id=CLIENT_ID, offline_access=False)
client.login()
profile = client.get_profile()
session["tonal_token"], session["tonal_user_id"] = client.id_token, client.user_id
# Don't keep `client` (it holds the password) past this request.

# On later requests: rebuild a client from the token alone.
client = TonalClient.from_token(session["tonal_token"], user_id=session["tonal_user_id"])
try:
    workouts = client.get_last_workouts(5)
except TonalAuthError:
    ...  # the token expired or was rejected: send the user back to sign in
```

A `from_token()` client has no email or password (environment credentials are ignored), so it never signs in on its own. Once the ID token expires, requests raise `TonalAuthError` without contacting Tonal's login.

## Available Methods
Once authenticated and initialized via get_profile(), the following methods are available.

### Session
- login(): Signs in with email and password and stores the ID token, plus a refresh token unless the client was created with `offline_access=False`.
- TonalClient.from_token(id_token, user_id=None): Creates a client from an existing ID token, with no email or password. It never signs in on its own.
- refresh(): Gets a new ID token from the refresh token (falls back to login()). Called automatically when the token expires or the API answers 401.
- logout(): Revokes the refresh token with Auth0 and clears the session.
- close(): Closes the HTTP session (also done by `with TonalClient() as client:`).

GET and DELETE requests are retried on 5xx, 429 and network errors. Creates are never retried automatically, so a workout is never saved twice. Every request has a timeout. API errors raise `TonalApiError` (a `requests.HTTPError` with `.status` and `.body`); rejected credentials raise `TonalAuthError`. A sign-in Tonal turns away because it's busy (429) or down (5xx) raises `TonalApiError`, since the password may be fine.

### Core User Data
- get_profile(): Fetches the user profile and internal User ID.
- get_user(): Fetches the full user record (height, weight, workout preferences).
- get_strength_scores(): Fetches the user's current detailed strength score breakdown.
- get_strength_distribution(gender=None): Fetches the Strength Score distribution and your percentile, among all members or only "Male" or "Female" members.
- get_strength_history(limit=36500): Fetches the user's whole Strength Score history (overall, upper, lower, core per workout), newest first. Tonal reads `limit` as roughly days to look back, not a row count, so the default covers everything.
- get_muscle_readiness(): Fetches current muscle readiness/fatigue levels.
- get_daily_metrics(days=30): Per-day volume, workouts, duration and time under tension.
- get_statistics(): Lifetime totals for volume, workouts, movements and programs.
- get_current_streak(): Current and longest weekly streaks.
- get_goals() / get_goal_metrics(): Tonal's training goals and the metrics that score them.
- get_metric_scores() / get_target_scores(): The user's weekly goal-metric scores and target ranges.

### Workout History
- get_last_workouts(num=5): Retrieves the N most recent workouts.
- get_all_workout_activities(): Paginates through and retrieves the user's entire workout history.
- get_workout_activities(offset=0, limit=20): Fetches a specific page of workout activities.
- get_workout_detail(activity_id): Fetches highly granular details for a specific workout.
- get_workout_summaries(offset=0, limit=20): Tonal workout summaries, newest first.
- get_activities(): The activity feed, newest first. Each workout's `workoutPreview` names its program, coach, title, level and target area. Tonal sends only the newest 50 entries.
- get_all_activities(): Every entry the feed will give (today, the newest 50).
- get_formatted_summary(summary_id): Fetches a structured overview of a completed activity.
- get_external_activities(limit=20): Fetches synced external workouts (e.g., Apple Watch, Strava).

### Calendar
- get_calendar(start_date, end_date): The Tonal calendar between two dates (upcoming days only).
- get_workout_signups(): Workouts on the calendar, one entry per workout and day, from tomorrow (UTC) on: Tonal leaves out today's, which get_calendar() shows.
- schedule_workout(workout_id, date): Adds a workout to the calendar (won't double-book).
- unschedule_workout(workout_id, date=None): Removes it from one date, or from every upcoming date.
- delete_workout_signup(signup_id): Removes one calendar entry.

### Custom Workouts
- get_custom_workouts(offset=0, limit=100): One page of the user's custom workouts, newest first.
- get_custom_workout(workout_id): One custom workout, with its sets.
- build_workout_sets(blocks): Turns a simple block description into Tonal's set rows (see below).
- get_workout_estimate(sets): How long a workout would take, without saving it.
- create_custom_workout(title, sets): Saves a new custom workout.
- get_all_custom_workouts(): Every custom workout, newest first, paging past the first 100.
- update_custom_workout(workout_id, sets, title=None): Replaces a custom workout's sets, keeping its ID.
- delete_custom_workout(workout_id): Permanently deletes a custom workout.
- share_custom_workout(workout_id): Returns a deep link that opens the workout in the Tonal app.

```python
blocks = [
    {"exercises": [  # a superset: exercises alternate round by round
        {"name": "Bench Press", "sets": 3, "reps": [12, 10, 8], "warm_up": True},  # reps per set
        {"name": "Bent Over Row", "sets": 3, "reps": 10, "spotter": True, "flex": True},  # Smart Flex
    ]},
    {"exercises": [{"name": "Plank", "sets": 2, "duration": 45}]},  # timed movement, seconds
    {"exercises": [{"name": "Goblet Squat", "sets": 2, "timed": True, "duration": 30}]},  # a lift done for time
]
# Modes: spotter, eccentric, chains, flex (Smart Flex), burnout, drop_set, warm_up.
# A warm-up is an extra set at 60% before the first working set, as in Tonal's own builder.
# Any mode can also be a list, one value per set: "drop_set": [False, True] is a regular set, then a drop set.
# "timed" works the same way: True (or one True/False per set) runs a rep-counted lift for "duration" seconds.
sets = client.build_workout_sets(blocks)          # names must match Tonal's movement catalog
print(client.get_workout_estimate(sets))           # {"duration": seconds}
workout = client.create_custom_workout("Push Day", sets)
client.schedule_workout(workout["id"], "2027-01-04")
```

### Catalog & Explore
- get_movement_catalog(): Retrieves the master catalog of all Tonal exercises and movements.
- get_library_workouts() / get_library_workout(workout_id): Tonal's guided workout library.
- get_program(program_id): One program, with its name and coach IDs.
- get_coaches(): The list of Tonal coaches.
- get_training_types(): Fetches the list of available training modalities (Strength, Yoga, etc.).
- get_asset_detail(asset_id): Fetches metadata for specific Tonal assets like video clips (untested).
- explore_workouts(**kwargs): Explores the Tonal workout catalog (untested).

## Running the Tests
The tests mock every HTTP call, so they never touch a real Tonal account.
```bash
pip install -e ".[test]"
pytest
```

## Logging
The client logs through Python's standard `logging` module, to the `pytonal_unofficial` logger: each request's URL
and status, retries, token refreshes and pagination progress. It prints nothing on its own. To see it:
```python
import logging
logging.basicConfig(level=logging.DEBUG)                                # everything, including requests' own logs
logging.getLogger("pytonal_unofficial").setLevel(logging.INFO)          # or just pytonal's retries and refreshes
```

## License
This project is licensed under the MIT License. See the LICENSE file for details.