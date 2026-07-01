import os
import requests
import sys
from typing import Dict, Any, Optional


class TonalClient:
    AUTH_URL = "https://tonal.auth0.com/oauth/token"
    BASE_API_URL = "https://api.tonal.com"

    def __init__(self, email: Optional[str] = None, password: Optional[str] = None, client_id: Optional[str] = None):
        """
        Initializes the Tonal API client. Credentials can be passed directly or
        picked up automatically from environment variables.
        """

        self.email = email or os.getenv("TONAL_EMAIL")
        self.password = password or os.getenv("TONAL_PASSWORD")


        self.client_id = client_id or os.getenv("TONAL_CLIENT_ID", None)

        if not self.email or not self.password:
            raise ValueError(
                "Tonal credentials missing. Provide 'email' and 'password' as arguments, "
                "or set TONAL_EMAIL and TONAL_PASSWORD environment variables."
            )
        
        if not self.client_id:
            raise ValueError(
                "Auth0 Client ID missing. Provide 'client_id' as an argument, "
                "or set the TONAL_CLIENT_ID environment variable."
            )

        self.id_token: Optional[str] = None
        self.user_id: Optional[str] = None
        self.profile_data: Optional[Dict[str, Any]] = None

    def login(self) -> None:
        """Authenticates with Auth0 to get the ID token."""
        payload = {
            "client_id": self.client_id,
            "grant_type": "http://auth0.com/oauth/grant-type/password-realm",
            "username": self.email,
            "password": self.password,
            "realm": "Username-Password-Authentication",
            "scope": "openid profile email offline_access"
        }
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0"
        }

        response = requests.post(self.AUTH_URL, json=payload, headers=headers)
        response.raise_for_status()

        data = response.json()

        # The JS code explicitly uses the id_token for the API requests
        self.id_token = data.get("id_token")
        # print("✓ Successfully authenticated with Auth0.")

    def _get_headers(self) -> Dict[str, str]:
        """Constructs headers using the ID token."""
        if not self.id_token:
            raise ValueError("Not authenticated. Call login() first.")

        return {
            "Authorization": f"Bearer {self.id_token}",
            "Content-Type": "application/json"
        }

    def _execute_get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Helper to execute GET requests."""
        url = f"{self.BASE_API_URL}{path}"
        response = requests.get(url, headers=self._get_headers(), params=params)
        response.raise_for_status()
        return response.json()

    def _execute_get_with_headers(self, path: str, params: Optional[Dict[str, Any]] = None):
        """Helper to execute GET requests, inject pagination headers, and return both JSON and headers."""
        url = f"{self.BASE_API_URL}{path}"

        # Grab our standard auth headers
        request_headers = self._get_headers()

        # Sledgehammer: Inject pagination directly into the headers for the Envoy proxy
        if params:
            if "offset" in params:
                request_headers["pg-offset"] = str(params["offset"])
            if "limit" in params:
                request_headers["pg-limit"] = str(params["limit"])

        response = requests.get(url, headers=request_headers, params=params)

        # DEBUG: This tells us the final URL after any hidden redirects
        # print(f"\n[Debug] Actual URL requested: {response.url}")

        response.raise_for_status()
        return response.json(), response.headers

    # --- API Endpoint Methods ---

    def get_profile(self) -> Dict[str, Any]:
        """Fetches user profile via the userinfo endpoint and extracts the real User ID."""
        path = "/v6/users/userinfo"
        profile = self._execute_get(path)

        self.profile_data = profile

        # The profile JSON will contain your actual internal Tonal ID
        # It is usually under 'id' or 'userId'
        self.user_id = str(profile.get("id", ""))
        # print(f"✓ Retrieved real Tonal User ID: {self.user_id}")

        return profile

    def get_strength_scores(self) -> Dict[str, Any]:
        return self._execute_get(f"/v6/users/{self.user_id}/strength-scores/current")

    def get_strength_distribution(self) -> Dict[str, Any]:
        return self._execute_get(f"/v6/users/{self.user_id}/strength-scores/distribution")

    def get_strength_history(self) -> Dict[str, Any]:
        return self._execute_get(f"/v6/users/{self.user_id}/strength-scores/history", params={"limit": 200})

    def get_muscle_readiness(self) -> Dict[str, Any]:
        return self._execute_get(f"/v6/users/{self.user_id}/muscle-readiness/current")

    def get_workout_activities(self, offset: int = 0, limit: int = 20) -> Dict[str, Any]:
        params = {"offset": offset, "limit": limit, "direction": "desc"}
        return self._execute_get(f"/v6/users/{self.user_id}/workout-activities", params=params)

    def get_all_workout_activities(self) -> list:
        """Fetches all workout activities with a dynamic terminal progress bar."""
        all_activities = []
        limit = 50
        path = f"/v6/users/{self.user_id}/workout-activities"

        # Pass params as a dict again so the helper can read them
        page_data, headers = self._execute_get_with_headers(path, params={"offset": 0, "limit": limit})

        if isinstance(page_data, dict):
            entries = page_data.get("data", []) or page_data.get("entries", [])
        else:
            entries = page_data

        if not entries:
            return all_activities

        all_activities.extend(entries)

        pg_total_str = headers.get('pg-total')

        if not pg_total_str:
            print("Warning: Server did not return a 'pg-total' header. Cannot calculate progress.")
            return all_activities

        pg_total = int(pg_total_str)
        total_pages = (pg_total + limit - 1) // limit

        print(f"Discovered {pg_total} total workouts")

        def draw_progress_bar(current, total, bar_length=40):
            percent = current / total
            filled_length = int(bar_length * percent)
            bar = '█' * filled_length + '-' * (bar_length - filled_length)
            sys.stdout.write(f'\rLoading: |{bar}| {percent:.1%} ({current}/{total} pages)')
            sys.stdout.flush()

        draw_progress_bar(1, total_pages)

        for current_page in range(2, total_pages + 1):
            offset = (current_page - 1) * limit

            # Send the updated offset in the params dict
            page_data, _ = self._execute_get_with_headers(path, params={"offset": offset, "limit": limit})

            if isinstance(page_data, dict):
                entries = page_data.get("data", []) or page_data.get("entries", [])
            else:
                entries = page_data

            if entries:
                all_activities.extend(entries)

            draw_progress_bar(current_page, total_pages)

        # print("\n✓ Finished fetching all activities.\n")

        return all_activities

    def get_workout_detail(self, activity_id: str) -> Dict[str, Any]:
        return self._execute_get(f"/v6/users/{self.user_id}/workout-activities/{activity_id}")

    def get_custom_workouts(self) -> Any:
        """Fetches your custom programmed workouts layout."""
        # Note: According to the JS repo, this endpoint does not require the user ID in the path
        return self._execute_get("/v6/user-workouts")

    def get_external_activities(self, limit: int = 20) -> Any:
        """Fetches linked external workouts (e.g., Strava/Apple Watch synced metrics)."""
        params = {"limit": limit}
        return self._execute_get(f"/v6/users/{self.user_id}/external-activities", params=params)

    def get_formatted_summary(self, summary_id: str) -> Any:
        """Fetches a cleanly structured overview summary of an activity."""
        # This requires passing in a specific summary ID (likely found inside the workout activities payload)
        return self._execute_get(f"/v6/formatted/users/{self.user_id}/workout-summaries/{summary_id}")

    def get_last_workouts(self, num: int = 5) -> list:
        """Fetches the last N workouts and ensures they are newest-first."""
        path = f"/v6/users/{self.user_id}/workout-activities"

        # 1. Peek at the first page to get the total count
        # Note: We still expect the header from this call
        _, headers = self._execute_get_with_headers(path, params={"offset": 0, "limit": 1})
        pg_total = int(headers.get('pg-total', 0))

        if pg_total == 0:
            return []

        # 2. Calculate offset (pg_total - num)
        offset = max(0, pg_total - num)

        # 3. Fetch the actual last N workouts
        page_data, _ = self._execute_get_with_headers(path, params={"offset": offset, "limit": num})

        # 4. Correctly extract the list regardless of the format
        if isinstance(page_data, dict):
            # If it's a dict, try standard keys, fallback to the dict itself
            results = page_data.get("data", []) or page_data.get("entries", []) or [page_data]
        elif isinstance(page_data, list):
            # If it's already a list, just use it
            results = page_data
        else:
            results = []

        # 5. Reverse the specific page results so the absolute latest is at index 0
        return results[::-1]

    def get_workout_detail(self, activity_id: str) -> Dict[str, Any]:
        """Fetches highly specific details for a target workout activity."""
        # Using the same path pattern from the JS repository
        return self._execute_get(f"/v6/users/{self.user_id}/workout-activities/{activity_id}")

    def get_movement_catalog(self) -> list:
        """Fetches the master exercise/movement catalog from Tonal."""
        # The code you found confirms the endpoint is /v6/movements
        return self._execute_get("/v6/movements")
