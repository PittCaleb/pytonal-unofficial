# pytonal-unofficial

> **⚠️ Disclaimer:** This is an unofficial, reverse-engineered Python client for Tonal. It is not affiliated with, endorsed by, or connected to Tonal in any way. 
>
> **🙏 Acknowledgments:** This project was made possible by, and is heavily based on, the reverse-engineering work of [Jeff Otano](https://github.com/JeffOtano) and their [roni AI Application](https://github.com/JeffOtano/roni). 

`pytonal-unofficial` is a lightweight Python wrapper around Tonal's internal API. It allows users to authenticate, retrieve their workout history, analyze strength scores, and explore the movement catalog programmatically.

---

## Installation

You can install the package via pip:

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
client = TonalClient(debug=True)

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

## Available Methods
Once authenticated and initialized via get_profile(), the following methods are available to pull your data:

### Core User Data
- get_profile(): Fetches the user profile and internal User ID.
- get_strength_scores(): Fetches the user's current detailed strength score breakdown.
- get_strength_distribution(): Fetches the global Strength Score distribution.
- get_strength_history(limit=200): Fetches the user's historical strength score changes.
- get_muscle_readiness(): Fetches current muscle readiness/fatigue levels.

### Workout Data
- get_last_workouts(num=5): Retrieves the N most recent workouts.
- get_all_workout_activities(): Paginates through and retrieves the user's entire workout history.
- get_workout_activities(offset=0, limit=20): Fetches a specific page of workout activities.
- get_workout_detail(activity_id): Fetches highly granular details for a specific workout.
- get_formatted_summary(summary_id): Fetches a structured overview of a completed activity.
- get_custom_workouts(): Retrieves the user's programmed custom workouts.
- get_external_activities(limit=20): Fetches synced external workouts (e.g., Apple Watch, Strava).

### Catalog & Explore
- get_movement_catalog(): Retrieves the master catalog of all Tonal exercises and movements.
- get_training_types(): Fetches the list of available training modalities (Strength, Yoga, etc.).
- get_asset_detail(asset_id): Fetches metadata for specific Tonal assets like video clips.
- explore_workouts(**kwargs): Explores the master Tonal workout catalog.

## Debug Mode
If you want visibility into the API calls being made, instantiate the client with debug=True. This will utilize Python's logging module to output request URLs, pagination progress, and authentication status to the console.
```python
client = TonalClient(debug=True)
```

## License
This project is licensed under the MIT License. See the LICENSE file for details.