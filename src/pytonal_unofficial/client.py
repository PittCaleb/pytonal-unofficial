"""
TonalClient is a Python based Client to access Tonal data.
It is based on the work of Jeff Otano and their roni AI Application
found at https://github.com/JeffOtano/roni


"""

import os
import requests
import sys
import logging
from typing import Dict, Any, Optional, Tuple, Union, List


class TonalClient:
    AUTH_URL = "https://tonal.auth0.com/oauth/token"
    BASE_API_URL = "https://api.tonal.com"

    ENDPOINTS = {
        "profile": "/v6/users/userinfo",
        "strength_current": "/v6/users/{user_id}/strength-scores/current",
        "strength_dist": "/v6/users/{user_id}/strength-scores/distribution",
        "strength_history": "/v6/users/{user_id}/strength-scores/history",
        "muscle_readiness": "/v6/users/{user_id}/muscle-readiness/current",
        "workout_activities": "/v6/users/{user_id}/workout-activities",
        "workout_detail": "/v6/users/{user_id}/workout-activities/{activity_id}",
        "custom_workouts": "/v6/user-workouts",
        "external_activities": "/v6/users/{user_id}/external-activities",
        "formatted_summary": "/v6/formatted/users/{user_id}/workout-summaries/{summary_id}",
        "movements": "/v6/movements",
        "asset_detail": "/v6/assets/{asset_id}",
        "workout_estimate": "/v6/user-workouts/estimate",
        "training_types": "/v6/training-types",
        "explore_workouts": "/v6/explore/workouts"
    }

    def __init__(
            self,
            email: Optional[str] = None,
            password: Optional[str] = None,
            client_id: Optional[str] = None,
            debug: bool = False
    ):
        """
        Initializes the Tonal API client. Credentials can be passed directly or
        picked up automatically from environment variables.
        """
        self.debug = debug

        self.logger = logging.getLogger(__name__)
        self.logger.handlers.clear()

        if self.debug:
            self.logger.setLevel(logging.DEBUG)
            handler = logging.StreamHandler(sys.stdout)
            formatter = logging.Formatter('%(levelname)s - %(message)s')
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)
        else:
            self.logger.setLevel(logging.WARNING)
            self.logger.addHandler(logging.NullHandler())

        self.email = email or os.getenv("TONAL_EMAIL")
        self.password = password or os.getenv("TONAL_PASSWORD")
        self.client_id = client_id or os.getenv("TONAL_CLIENT_ID")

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
        self.session = requests.Session()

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
        self.id_token = data.get("id_token")

        self.session.headers.update({
            "Authorization": f"Bearer {self.id_token}",
            "Content-Type": "application/json"
        })

        self.logger.debug("✓ Successfully authenticated with Auth0.")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.session.close()

    def _execute_get(self, path: str, params: Optional[Dict[str, Any]] = None, return_headers: bool = False,
                     _is_retry: bool = False) -> Union[Dict[str, Any], Tuple[Dict[str, Any], Any]]:
        """Core GET executor. Handles pagination headers, auto-retries on 401s, and returns response."""
        url = f"{self.BASE_API_URL}{path}"

        request_headers = {}
        if params:
            if "offset" in params:
                request_headers["pg-offset"] = str(params["offset"])
            if "limit" in params:
                request_headers["pg-limit"] = str(params["limit"])

        response = self.session.get(url, headers=request_headers, params=params)
        self.logger.debug(f"Actual URL requested: {response.url}")

        if response.status_code == 401 and not _is_retry:
            self.logger.info("Auth token expired. Refreshing token and retrying request...")
            self.login()
            return self._execute_get(path, params=params, return_headers=return_headers, _is_retry=True)

        response.raise_for_status()

        if return_headers:
            return response.json(), response.headers
        return response.json()

    def _fetch_endpoint(self, endpoint_key: str, path_kwargs: Optional[Dict[str, str]] = None,
                        query_params: Optional[Dict[str, Any]] = None, return_headers: bool = False) -> Any:
        """The Facade engine that builds paths and executes requests."""
        path_template = self.ENDPOINTS.get(endpoint_key)
        if not path_template:
            raise ValueError(f"Unknown endpoint key: {endpoint_key}")

        path_kwargs = path_kwargs or {}

        if "{user_id}" in path_template and "user_id" not in path_kwargs:
            if not self.user_id:
                raise ValueError("User ID not set. Call get_profile() first to establish user_id.")
            path_kwargs["user_id"] = self.user_id

        try:
            path = path_template.format(**path_kwargs)
        except KeyError as e:
            raise ValueError(f"Missing required path parameter for endpoint '{endpoint_key}': {e}")

        return self._execute_get(path, params=query_params, return_headers=return_headers)

    @staticmethod
    def _extract_entries(payload: Any) -> list:
        """Safely extracts lists of entries regardless of API payload structure."""
        if isinstance(payload, dict):
            return payload.get("data") or payload.get("entries") or [payload]
        if isinstance(payload, list):
            return payload
        return []

    # --- API Endpoint Methods ---

    def get_profile(self) -> Dict[str, Any]:
        """Fetches user profile via the userinfo endpoint and extracts the real User ID."""
        profile = self._fetch_endpoint("profile")

        self.profile_data = profile
        self.user_id = str(profile.get("id", ""))

        self.logger.debug(f"✓ Retrieved real Tonal User ID: {self.user_id}")
        return profile

    def get_strength_scores(self) -> Dict[str, Any]:
        """Fetches the users detailed strength score."""
        return self._fetch_endpoint("strength_current")

    def get_strength_distribution(self) -> Dict[str, Any]:
        """Fetches the global Strength Score Distribution."""
        return self._fetch_endpoint("strength_dist")

    def get_strength_history(self, **kwargs) -> Dict[str, Any]:
        """Fetches the users strength score history. Accepts kwargs like limit=200"""
        params = {"limit": 200}
        params.update(kwargs)
        return self._fetch_endpoint("strength_history", query_params=params)

    def get_muscle_readiness(self) -> Dict[str, Any]:
        """Fetches the users muscle readiness."""
        return self._fetch_endpoint("muscle_readiness")

    def get_workout_activities(self, offset: int = 0, limit: int = 20) -> Dict[str, Any]:
        """Fetches the users workout activities."""
        params = {"offset": offset, "limit": limit, "direction": "desc"}
        return self._fetch_endpoint("workout_activities", query_params=params)

    def get_all_workout_activities(self) -> List[Dict[str, Any]]:
        """Fetches all workout activities and logs progress."""
        all_activities = []
        limit = 50

        page_data, headers = self._fetch_endpoint("workout_activities", query_params={"offset": 0, "limit": limit},
                                                  return_headers=True)

        entries = self._extract_entries(page_data)
        if not entries:
            return all_activities
        all_activities.extend(entries)

        pg_total_str = headers.get('pg-total')
        if not pg_total_str:
            self.logger.warning("Server did not return a 'pg-total' header. Cannot calculate progress.")
            return all_activities

        pg_total = int(pg_total_str)
        total_pages = (pg_total + limit - 1) // limit

        self.logger.info(f"Discovered {pg_total} total workouts across {total_pages} pages.")

        for current_page in range(2, total_pages + 1):
            offset = (current_page - 1) * limit
            self.logger.info(f"Page {current_page}/{total_pages} retrieved.")

            page_data, _ = self._fetch_endpoint("workout_activities", query_params={"offset": offset, "limit": limit},
                                                return_headers=True)
            entries = self._extract_entries(page_data)
            if entries:
                all_activities.extend(entries)

        self.logger.debug("✓ Finished fetching all activities.")
        return all_activities

    def get_custom_workouts(self) -> Any:
        """Fetches your custom programmed workouts layout."""
        return self._fetch_endpoint("custom_workouts")

    def get_external_activities(self, limit: int = 20) -> Any:
        """Fetches linked external workouts (e.g., Strava/Apple Watch synced metrics)."""
        # ToDo: May have pagination similar to workout_actitivies
        return self._fetch_endpoint("external_activities", query_params={"limit": limit})

    def get_formatted_summary(self, summary_id: str) -> Any:
        """Fetches a cleanly structured overview summary of an activity."""
        return self._fetch_endpoint("formatted_summary", path_kwargs={"summary_id": summary_id})

    def get_last_workouts(self, num: int = 5) -> List[Dict[str, Any]]:
        """Fetches the last N workouts and ensures they are newest-first."""
        _, headers = self._fetch_endpoint("workout_activities", query_params={"offset": 0, "limit": 1}, return_headers=True)
        pg_total = int(headers.get('pg-total', 0))

        if pg_total == 0:
            return []

        offset = max(0, pg_total - num)
        page_data, _ = self._fetch_endpoint("workout_activities", query_params={"offset": offset, "limit": num}, return_headers=True)
        results = self._extract_entries(page_data)

        return results[::-1]

    def get_workout_detail(self, activity_id: str) -> Dict[str, Any]:
        """Fetches highly specific details for a target workout activity."""
        return self._fetch_endpoint("workout_detail", path_kwargs={"activity_id": activity_id})

    def get_movement_catalog(self) -> List[Dict[str, Any]]:
        """Fetches the master exercise/movement catalog from Tonal."""
        return self._fetch_endpoint("movements")

    def get_asset_detail(self, asset_id: str) -> Dict[str, Any]:
        """Fetches metadata for a specific Tonal asset (e.g., video clips, thumbnails)."""
        return self._fetch_endpoint("asset_detail", path_kwargs={"asset_id": asset_id})

    def get_workout_estimate(self, **kwargs) -> Any:
        """
        Fetches estimates (likely duration, volume, or stress) for user workouts.
        Pass parameters like block IDs or movement data as kwargs if required by the API.
        ToDo: Change from Any once tested and know expected output
        """
        return self._fetch_endpoint("workout_estimate", query_params=kwargs)

    def get_training_types(self) -> Any:
        """
        Fetches the master list of available training types and modalities (e.g., 'Strength', 'Yoga', 'Cardio').
        ToDo: Change from Any once tested and know expected output
        """
        return self._fetch_endpoint("training_types")

    def explore_workouts(self, **kwargs) -> Any:
        """
        Explores the master Tonal workout catalog.  Untested
        Likely to support pagination and filtering via kwargs (e.g., limit=20, offset=0, muscle_group="chest").
        ToDo: Change from Any once tested and know expected output
        """
        return self._fetch_endpoint("explore_workouts", query_params=kwargs)
