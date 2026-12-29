"""
TonalClient is a Python based Client to access Tonal data.

It is based on the reverse-engineering work of Jeff Otano, first in the roni AI
application and later in tonal-mcp (https://github.com/JeffOtano/tonal-mcp).
"""

import base64
import datetime as _dt
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import quote

import requests

from .workouts import build_workout_sets

# The package logs to "pytonal_unofficial.client" and leaves where that goes to the application, as libraries
# should: nothing is printed unless the app configures logging, e.g. logging.basicConfig(level=logging.DEBUG).
logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

# Tonal uses an all-zero UUID for "no coach" on custom workouts.
NO_COACH_ID = "00000000-0000-0000-0000-000000000000"


class TonalApiError(requests.HTTPError):
    """Raised when the Tonal API answers with an error status."""

    def __init__(self, status: int, method: str, path: str, body: str, response: Optional[requests.Response] = None):
        self.status = status
        self.method = method
        self.path = path
        self.body = body
        message = f"Tonal API returned HTTP {status} for {method} {path}"
        if body:
            message += f": {body}"
        super().__init__(message, response=response)


class TonalAuthError(Exception):
    """Raised when Tonal rejects the credentials or the session can no longer be refreshed."""


class TonalClient:
    AUTH_BASE_URL = "https://tonal.auth0.com"
    AUTH_URL = AUTH_BASE_URL + "/oauth/token"
    REVOKE_URL = AUTH_BASE_URL + "/oauth/revoke"
    BASE_API_URL = "https://api.tonal.com"

    GET_TIMEOUT = 20
    WRITE_TIMEOUT = 30
    AUTH_TIMEOUT = 15
    RETRY_DELAYS = (1, 3)
    MAX_ERROR_BODY_CHARS = 500
    # Refresh this many seconds before the ID token's own expiry.
    TOKEN_EXPIRY_MARGIN = 60

    ENDPOINTS = {
        # User
        "profile": "/v6/users/userinfo",
        "user": "/v6/users/{user_id}",
        "strength_current": "/v6/users/{user_id}/strength-scores/current",
        "strength_dist": "/v6/users/{user_id}/strength-scores/distribution",
        "strength_history": "/v6/users/{user_id}/strength-scores/history",
        "muscle_readiness": "/v6/users/{user_id}/muscle-readiness/current",
        "daily_metrics": "/v6/users/{user_id}/metrics/daily",
        "statistics": "/v6/users/{user_id}/statistics",
        "streak": "/v6/users/{user_id}/streaks/current",
        "metric_scores": "/v6/users/{user_id}/metric-scores",
        "target_scores": "/v6/users/{user_id}/target-scores",
        # Workout history
        "activities": "/v6/users/{user_id}/activities",
        "workout_activities": "/v6/users/{user_id}/workout-activities",
        "workout_detail": "/v6/users/{user_id}/workout-activities/{activity_id}",
        "workout_summaries": "/v6/users/{user_id}/workout-summaries",
        "external_activities": "/v6/users/{user_id}/external-activities",
        "formatted_summary": "/v6/formatted/users/{user_id}/workout-summaries/{summary_id}",
        # Calendar
        "calendar": "/v6/users/{user_id}/calendar",
        "workout_signups": "/v6/users/{user_id}/workout-signups",
        "workout_signup": "/v6/users/{user_id}/workout-signups/{signup_id}",
        # Custom workouts
        "custom_workouts": "/v6/user-workouts",
        "custom_workout": "/v6/user-workouts/{workout_id}",
        "workout_estimate": "/v6/user-workouts/estimate",
        "share_workout": "/v6/users/{user_id}/user-workouts/{workout_id}/share",
        # Catalog
        "movements": "/v6/movements",
        "library_workouts": "/v6/workouts",
        "library_workout": "/v6/workouts/{workout_id}",
        "coaches": "/v6/coaches",
        "program": "/v6/programs/{program_id}",
        "training_types": "/v6/training-types",
        "goals": "/v6/goals",
        "goal_metrics": "/v6/goal-metrics",
        "asset_detail": "/v6/assets/{asset_id}",
        "explore_workouts": "/v6/explore/workouts",
    }

    def __init__(
            self,
            email: Optional[str] = None,
            password: Optional[str] = None,
            client_id: Optional[str] = None,
            offline_access: bool = True,
    ):
        """
        Initializes the Tonal API client. Credentials can be passed directly or
        picked up automatically from environment variables.

        offline_access: when True (the default), login() also asks Tonal for a refresh
        token, so the session can be renewed without the password. Pass False to receive
        only a short-lived ID token, e.g. in a web app that must not hold anything that
        outlives the user's session.

        To use an ID token you already have, with no email or password, see from_token().
        """
        self._setup(offline_access)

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

    @classmethod
    def from_token(
            cls,
            id_token: str,
            user_id: Optional[str] = None,
            client_id: Optional[str] = None,
    ) -> "TonalClient":
        """
        Creates a client from an ID token you already have (for example one kept in a web
        session), with no email or password. Environment credentials are ignored.

        The client never signs in on its own: once the token expires or Tonal rejects it,
        requests raise TonalAuthError without contacting Tonal's login, and the user has to
        sign in again. Pass user_id (from an earlier get_profile()) to skip calling
        get_profile() before user endpoints.
        """
        client = cls.__new__(cls)
        client._setup(offline_access=False)
        client.email = None
        client.password = None
        client.client_id = client_id or os.getenv("TONAL_CLIENT_ID")
        client._store_tokens({"id_token": id_token})
        client.user_id = str(user_id) if user_id else None
        return client

    def _setup(self, offline_access: bool) -> None:
        """State shared by __init__ and from_token()."""
        self.offline_access = offline_access
        self.logger = logger

        self.id_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.token_expires_at: Optional[float] = None
        self.user_id: Optional[str] = None
        self.profile_data: Optional[Dict[str, Any]] = None
        self.session = requests.Session()
        self._sleep = time.sleep

    # --- Authentication ---

    def login(self) -> None:
        """
        Authenticates with Auth0 using email and password and stores the ID token, plus a
        refresh token when the client was created with offline_access=True.

        Raises TonalAuthError if Tonal rejects the email and password, and TonalApiError if it's
        limiting sign-ins (429) or down (5xx), when the same ones may work later.
        """
        if not self.email or not self.password:
            raise TonalAuthError("This client has no email and password, so it cannot sign in. Sign in again.")

        scope = "openid profile email offline_access" if self.offline_access else "openid profile email"
        payload = {
            "client_id": self.client_id,
            "grant_type": "http://auth0.com/oauth/grant-type/password-realm",
            "username": self.email,
            "password": self.password,
            "realm": "Username-Password-Authentication",
            "scope": scope,
        }
        response = self._auth_post(payload)
        if not response.ok:
            description = self._auth_error_description(response)
            if response.status_code in (401, 403) or "invalid_grant" in description or \
                    "wrong email or password" in description.lower():
                raise TonalAuthError("Tonal rejected that email or password.")
            if response.status_code == 429 or response.status_code >= 500:
                # Tonal is busy or down, which says nothing about the password.
                raise TonalApiError(response.status_code, "POST", "/oauth/token", description, response=response)
            raise TonalAuthError(f"Tonal sign-in failed (HTTP {response.status_code}): {description}")

        self._store_tokens(response.json())
        self.logger.debug("✓ Successfully authenticated with Auth0.")

    def refresh(self) -> None:
        """
        Gets a fresh ID token. Uses the refresh token when there is one and falls back
        to a full password login if Tonal no longer accepts it. A client without a
        password (see from_token()) raises TonalAuthError instead.
        """
        if not self.refresh_token:
            if not self.password:
                raise TonalAuthError("The Tonal session has expired. Sign in again.")
            self.login()
            return

        response = self._auth_post({
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "refresh_token": self.refresh_token,
        })
        if response.ok:
            self._store_tokens(response.json())
            self.logger.debug("✓ Refreshed the Tonal session token.")
            return

        self.logger.info(
            f"Token refresh failed (HTTP {response.status_code}: {self._auth_error_description(response)}). "
            "Signing in again."
        )
        self.refresh_token = None
        self.login()

    def logout(self) -> bool:
        """
        Revokes the refresh token with Auth0 (best effort) and forgets the session tokens.
        Returns True when Auth0 confirmed the revocation.
        """
        revoked = False
        if self.refresh_token:
            try:
                response = self.session.post(
                    self.REVOKE_URL,
                    data={"client_id": self.client_id, "token": self.refresh_token},
                    timeout=self.AUTH_TIMEOUT,
                )
                revoked = response.ok
            except requests.RequestException:
                revoked = False

        self.id_token = None
        self.refresh_token = None
        self.token_expires_at = None
        self.session.headers.pop("Authorization", None)
        return revoked

    def close(self) -> None:
        """Closes the underlying HTTP session."""
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def _auth_post(self, payload: Dict[str, Any]) -> requests.Response:
        return self.session.post(
            self.AUTH_URL,
            json=payload,
            headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
            timeout=self.AUTH_TIMEOUT,
        )

    def _store_tokens(self, data: Dict[str, Any]) -> None:
        id_token = data.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise TonalAuthError("Tonal sign-in response did not include an id_token.")

        self.id_token = id_token
        # Auth0 only sends a new refresh token sometimes; keep the old one otherwise.
        if isinstance(data.get("refresh_token"), str):
            self.refresh_token = data["refresh_token"]
        self.token_expires_at = self._jwt_expiry(id_token)
        self.session.headers["Authorization"] = f"Bearer {self.id_token}"

    @staticmethod
    def _jwt_expiry(token: str) -> float:
        """Reads the JWT 'exp' claim. Falls back to one hour so a strange token refreshes soon."""
        try:
            segment = token.split(".")[1]
            segment += "=" * (-len(segment) % 4)
            exp = json.loads(base64.urlsafe_b64decode(segment)).get("exp")
            if isinstance(exp, (int, float)):
                return float(exp)
        except (IndexError, ValueError, TypeError):
            pass
        return time.time() + 3600

    @staticmethod
    def _auth_error_description(response: requests.Response) -> str:
        try:
            body = response.json()
            return body.get("error_description") or body.get("error") or response.reason or ""
        except ValueError:
            return (response.text or "")[:200] or response.reason or ""

    def _ensure_token(self) -> None:
        if not self.id_token:
            self.login()
        elif self.token_expires_at and time.time() >= self.token_expires_at - self.TOKEN_EXPIRY_MARGIN:
            self.refresh()

    # --- Request plumbing ---

    def _request(
            self,
            method: str,
            path: str,
            params: Optional[Dict[str, Any]] = None,
            json_body: Any = None,
            headers: Optional[Dict[str, str]] = None,
            retry: Optional[bool] = None,
    ) -> requests.Response:
        """
        Sends one API request. Refreshes the token once on a 401. Retries 5xx, 429 and
        network failures for GET and DELETE by default; never for creates unless asked,
        so a retry cannot save the same workout twice.
        """
        if retry is None:
            retry = method in ("GET", "DELETE")
        delays: Sequence[float] = self.RETRY_DELAYS if retry else ()

        attempt = 0
        while True:
            try:
                return self._authorized_request(method, path, params, json_body, headers)
            except (TonalApiError, requests.ConnectionError, requests.Timeout) as error:
                transient = not isinstance(error, TonalApiError) or error.status >= 500 or error.status == 429
                if not transient or attempt >= len(delays):
                    raise
                self.logger.info(f"{method} {path} failed ({error}). Retrying in {delays[attempt]}s.")
                self._sleep(delays[attempt])
                attempt += 1

    def _authorized_request(self, method, path, params, json_body, headers) -> requests.Response:
        self._ensure_token()
        url = f"{self.BASE_API_URL}{path}"
        timeout = self.GET_TIMEOUT if method == "GET" else self.WRITE_TIMEOUT
        request_headers = {"Accept": "application/json"}
        request_headers.update(headers or {})

        def send() -> requests.Response:
            return self.session.request(
                method, url, params=params, json=json_body, headers=request_headers, timeout=timeout
            )

        response = send()
        self.logger.debug(f"{method} {response.url} -> {response.status_code}")

        if response.status_code == 401:
            self.logger.info("Auth token rejected. Refreshing token and retrying request...")
            self.refresh()
            response = send()

        if not response.ok:
            body = (response.text or "").strip()[:self.MAX_ERROR_BODY_CHARS]
            raise TonalApiError(response.status_code, method, path, body, response=response)
        return response

    @staticmethod
    def _json(response: requests.Response) -> Any:
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def _path(self, endpoint_key: str, path_kwargs: Optional[Dict[str, str]] = None) -> str:
        path_template = self.ENDPOINTS.get(endpoint_key)
        if not path_template:
            raise ValueError(f"Unknown endpoint key: {endpoint_key}")

        path_kwargs = dict(path_kwargs or {})

        if "{user_id}" in path_template and "user_id" not in path_kwargs:
            if not self.user_id:
                raise ValueError("User ID not set. Call get_profile() first to establish user_id.")
            path_kwargs["user_id"] = self.user_id

        try:
            return path_template.format(**{k: quote(str(v), safe="") for k, v in path_kwargs.items()})
        except KeyError as e:
            raise ValueError(f"Missing required path parameter for endpoint '{endpoint_key}': {e}")

    def _execute_get(self, path: str, params: Optional[Dict[str, Any]] = None, return_headers: bool = False
                     ) -> Union[Any, Tuple[Any, Any]]:
        """GET executor. Sends offset/limit params as Tonal's pg-offset/pg-limit paging headers too."""
        request_headers = {}
        if params:
            if "offset" in params:
                request_headers["pg-offset"] = str(params["offset"])
            if "limit" in params:
                request_headers["pg-limit"] = str(params["limit"])

        response = self._request("GET", path, params=params, headers=request_headers)
        data = self._json(response)
        if return_headers:
            return data, response.headers
        return data

    def _fetch_endpoint(self, endpoint_key: str, path_kwargs: Optional[Dict[str, str]] = None,
                        query_params: Optional[Dict[str, Any]] = None, return_headers: bool = False) -> Any:
        """The Facade engine that builds paths and executes GET requests."""
        return self._execute_get(self._path(endpoint_key, path_kwargs), params=query_params,
                                 return_headers=return_headers)

    def _send(self, method: str, endpoint_key: str, path_kwargs: Optional[Dict[str, str]] = None,
              json_body: Any = None, query_params: Optional[Dict[str, Any]] = None,
              retry: Optional[bool] = None) -> Any:
        response = self._request(method, self._path(endpoint_key, path_kwargs), params=query_params,
                                 json_body=json_body, retry=retry)
        return self._json(response)

    def _fetch_page(self, endpoint_key: str, offset: int, limit: int,
                    path_kwargs: Optional[Dict[str, str]] = None) -> Tuple[List[Any], Optional[int]]:
        """One page of a list Tonal pages with pg-offset/pg-limit headers, plus the total if Tonal sent a usable one."""
        response = self._request("GET", self._path(endpoint_key, path_kwargs),
                                 headers={"pg-offset": str(offset), "pg-limit": str(limit)})
        items = self._extract_entries(self._json(response))
        total: Optional[int] = None
        try:
            total = int(response.headers.get("pg-total", ""))
        except ValueError:
            pass
        # Some lists send pg-total: 0 alongside rows, so only a consistent total counts.
        if total is not None and (total < offset + len(items) or (total == 0 and items)):
            total = None
        return items, total

    @staticmethod
    def _extract_entries(payload: Any) -> list:
        """Safely extracts lists of entries regardless of API payload structure."""
        if isinstance(payload, dict):
            return payload.get("data") or payload.get("entries") or [payload]
        if isinstance(payload, list):
            return payload
        return []

    @staticmethod
    def _iso_date(value: Union[str, _dt.date]) -> str:
        if isinstance(value, _dt.datetime):
            value = value.date()
        if isinstance(value, _dt.date):
            return value.isoformat()
        try:
            return _dt.date.fromisoformat(value).isoformat()
        except (TypeError, ValueError):
            raise ValueError(f"Expected a date or a YYYY-MM-DD string, got {value!r}")

    @staticmethod
    def _utc_today() -> str:
        # Tonal's calendar follows UTC dates.
        return _dt.datetime.now(_dt.timezone.utc).date().isoformat()

    # --- User data ---

    def get_profile(self) -> Dict[str, Any]:
        """Fetches user profile via the userinfo endpoint and extracts the real User ID."""
        profile = self._fetch_endpoint("profile")

        self.profile_data = profile
        self.user_id = str(profile.get("id", ""))

        self.logger.debug(f"✓ Retrieved real Tonal User ID: {self.user_id}")
        return profile

    def get_user(self) -> Dict[str, Any]:
        """Fetches the full user record (height, weight, workout preferences, etc.)."""
        return self._fetch_endpoint("user")

    def get_strength_scores(self) -> Any:
        """Fetches the user's detailed strength score."""
        return self._fetch_endpoint("strength_current")

    STRENGTH_GENDERS = ("Male", "Female")

    def get_strength_distribution(self, gender: Optional[str] = None) -> Dict[str, Any]:
        """
        Fetches how Tonal members' Strength Scores are spread, with the user's overall score and percentile.

        gender narrows the comparison to "Male" or "Female" members (any case); None compares with everyone.
        """
        params = None
        if gender is not None:
            match = next((g for g in self.STRENGTH_GENDERS if g.lower() == str(gender).strip().lower()), None)
            if match is None:
                raise ValueError(f"gender must be one of {', '.join(self.STRENGTH_GENDERS)} or None, not {gender!r}")
            params = {"gender": match}
        return self._fetch_endpoint("strength_dist", query_params=params)

    def get_strength_history(self, limit: int = 36500, **kwargs) -> Any:
        """
        Fetches the user's Strength Score history, newest first: overall, upper, lower and core per workout.

        Tonal reads limit as a look-back of roughly that many days, not a row count (200 returns about the
        last six months), so the default reaches back far enough for the whole history. Extra kwargs are sent
        as query parameters.
        """
        params = {"limit": limit}
        params.update(kwargs)
        return self._fetch_endpoint("strength_history", query_params=params)

    def get_muscle_readiness(self) -> Dict[str, Any]:
        """Fetches the user's muscle readiness (muscle group -> 0-100)."""
        return self._fetch_endpoint("muscle_readiness")

    def get_daily_metrics(self, days: int = 30) -> List[Dict[str, Any]]:
        """
        Fetches per-day totals (volume, workouts, duration, time under tension, external
        activities) for the last N days, dated in the user's time zone.
        """
        return self._fetch_endpoint("daily_metrics", query_params={"days": days})

    def get_statistics(self) -> Dict[str, Any]:
        """Fetches lifetime statistics: total volume, workouts, movements and programs."""
        return self._fetch_endpoint("statistics")

    def get_current_streak(self) -> Dict[str, Any]:
        """Fetches the current and longest weekly workout streaks."""
        return self._fetch_endpoint("streak")

    def get_goals(self) -> List[Dict[str, Any]]:
        """Fetches the list of Tonal training goals."""
        return self._fetch_endpoint("goals")

    def get_goal_metrics(self) -> List[Dict[str, Any]]:
        """Fetches the metrics Tonal uses to score progress toward goals."""
        return self._fetch_endpoint("goal_metrics")

    def get_metric_scores(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetches the user's weekly goal-metric scores, keyed by goal metric ID.
        Each entry's weekNumber is the ISO week as YYYYWW.
        """
        return self._fetch_endpoint("metric_scores")

    def get_target_scores(self) -> Dict[str, List[Dict[str, Any]]]:
        """Fetches the user's weekly target ranges for each goal metric, keyed by goal metric ID."""
        return self._fetch_endpoint("target_scores")

    # --- Workout history ---

    def get_workout_activities(self, offset: int = 0, limit: int = 20) -> Any:
        """Fetches a page of the user's workout activities (Tonal lists them oldest first)."""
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

    def get_last_workouts(self, num: int = 5) -> List[Dict[str, Any]]:
        """Fetches the last N workouts and ensures they are newest-first."""
        _, headers = self._fetch_endpoint("workout_activities", query_params={"offset": 0, "limit": 1},
                                          return_headers=True)
        pg_total = int(headers.get('pg-total', 0))

        if pg_total == 0:
            return []

        offset = max(0, pg_total - num)
        page_data, _ = self._fetch_endpoint("workout_activities", query_params={"offset": offset, "limit": num},
                                            return_headers=True)
        results = self._extract_entries(page_data)

        return results[::-1]

    def get_workout_detail(self, activity_id: str) -> Dict[str, Any]:
        """Fetches highly specific details for a target workout activity, including per-set data."""
        return self._fetch_endpoint("workout_detail", path_kwargs={"activity_id": activity_id})

    def get_workout_summaries(self, offset: int = 0, limit: int = 20) -> List[Dict[str, Any]]:
        """Fetches a page of Tonal workout summaries (Tonal workouts only, newest first)."""
        items, _ = self._fetch_page("workout_summaries", offset, limit)
        return items

    def get_activities(self, offset: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        """Fetches the user's activity feed, newest first.

        Tonal sends only the newest 50 entries here, whatever ``offset`` and ``limit`` say, and
        those include outside activities (Apple Watch and the like). For older workouts, use
        get_library_workout(workoutId) for the coach and program IDs, then get_program() and
        get_coaches() for their names.

        Each Tonal workout entry has an ``activityId`` (the workout activity's ID) and a
        ``workoutPreview`` naming the workout (``workoutTitle``), its ``programName`` and
        ``coachName``, ``level``, ``targetArea``, ``workoutType`` and ``isGuidedWorkout``,
        which the workout-activities and workout-summaries lists don't carry.
        """
        payload = self._fetch_endpoint("activities", query_params={"offset": offset, "limit": limit})
        return [entry for entry in self._extract_entries(payload) if isinstance(entry, dict)]

    def get_all_activities(self, page_size: int = 100, max_pages: int = 500) -> List[Dict[str, Any]]:
        """Fetches every entry the activity feed will give, page by page.

        Today that is only the newest 50 (see get_activities). This stops at an empty page or at
        one with nothing new in it, so it costs one extra request when Tonal ignores paging.
        """
        activities: List[Dict[str, Any]] = []
        seen: set = set()
        offset = 0
        for _ in range(max_pages):
            page = self.get_activities(offset=offset, limit=page_size)
            if not page:
                break
            new = [a for a in page if self._activity_key(a) not in seen]
            if not new:
                break
            seen.update(self._activity_key(a) for a in new)
            activities.extend(new)
            offset += len(page)
        return activities

    @staticmethod
    def _activity_key(activity: Dict[str, Any]) -> Any:
        return activity.get("activityId") or activity.get("id") or repr(sorted(activity.items()))

    def get_external_activities(self, limit: int = 20) -> Any:
        """Fetches linked external workouts (e.g., Strava/Apple Watch synced metrics)."""
        return self._fetch_endpoint("external_activities", query_params={"limit": limit})

    def get_formatted_summary(self, summary_id: str) -> Any:
        """Fetches a cleanly structured overview summary of an activity."""
        return self._fetch_endpoint("formatted_summary", path_kwargs={"summary_id": summary_id})

    # --- Catalog ---

    def get_movement_catalog(self) -> List[Dict[str, Any]]:
        """Fetches the master exercise/movement catalog from Tonal."""
        return self._fetch_endpoint("movements")

    def get_library_workouts(self) -> List[Dict[str, Any]]:
        """Fetches Tonal's guided workout library (without per-set detail)."""
        return self._fetch_endpoint("library_workouts")

    def get_library_workout(self, workout_id: str) -> Dict[str, Any]:
        """Fetches one guided library workout, including its sets."""
        return self._fetch_endpoint("library_workout", path_kwargs={"workout_id": workout_id})

    def get_program(self, program_id: str) -> Dict[str, Any]:
        """Fetches one program: its ``name``, ``coachId`` and ``coachIds``, among other details."""
        return self._fetch_endpoint("program", path_kwargs={"program_id": program_id})

    def get_coaches(self) -> List[Dict[str, Any]]:
        """Fetches the list of Tonal coaches."""
        return self._fetch_endpoint("coaches")

    def get_training_types(self) -> List[Dict[str, Any]]:
        """Fetches the list of training types (e.g., 'Strength', 'Yoga') as id/name pairs."""
        return self._fetch_endpoint("training_types")

    def get_asset_detail(self, asset_id: str) -> Dict[str, Any]:
        """Fetches metadata for a specific Tonal asset (e.g., video clips, thumbnails). Untested."""
        return self._fetch_endpoint("asset_detail", path_kwargs={"asset_id": asset_id})

    def explore_workouts(self, **kwargs) -> Any:
        """
        Explores the Tonal workout catalog. Untested; get_library_workouts() is the
        endpoint tonal-mcp uses now.
        """
        return self._fetch_endpoint("explore_workouts", query_params=kwargs)

    # --- Calendar ---

    def get_calendar(
            self,
            start_date: Union[str, _dt.date],
            end_date: Union[str, _dt.date],
            include_recent_activities: bool = True,
            include_recommendations: bool = True,
            include_daily_lift: bool = True,
    ) -> Dict[str, Any]:
        """
        Fetches the user's Tonal calendar between two dates (YYYY-MM-DD or date objects).
        Tonal only shows upcoming days, so dates before today (UTC) are moved up to today.
        """
        today = self._utc_today()
        start, end = self._iso_date(start_date), self._iso_date(end_date)
        params = {
            "upcomingStartDate": max(start, today),
            "upcomingEndDate": max(end, today),
            "includeRecentActivities": str(include_recent_activities).lower(),
            "includeRecommendations": str(include_recommendations).lower(),
            "includeDailyLift": str(include_daily_lift).lower(),
        }
        return self._fetch_endpoint("calendar", query_params=params)

    def get_workout_signups(self, offset: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Fetches the workouts on the user's calendar: one entry (id, workoutId, plannedDate) per workout and day.
        Tonal leaves out days that have started (UTC), so a workout scheduled for today is not listed here;
        get_calendar() shows it.
        """
        items, _ = self._fetch_page("workout_signups", offset, limit)
        return items

    def _scheduled(self, day: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        The calendar's signups (id, workoutId, plannedDate), today's included.

        get_workout_signups() leaves out any signup whose plannedDate (midnight UTC) has already passed, so a
        workout scheduled for today (UTC) never appears there. Today's come from the calendar instead, whose
        tiles carry their workoutSignupId. The calendar is read only when `day` is today or not given.
        """
        signups = [s for s in self.get_workout_signups() if isinstance(s, dict)]
        today = self._utc_today()
        if day is not None and day != today:
            return signups
        seen = {s.get("id") for s in signups}
        calendar = self.get_calendar(today, today, include_recent_activities=False,
                                     include_recommendations=False, include_daily_lift=False)
        days = calendar.get("dailySchedules") if isinstance(calendar, dict) else None
        for entry in days or []:
            if not isinstance(entry, dict) or str(entry.get("date", ""))[:10] != today:
                continue
            for tile in entry.get("tiles") or []:
                signup_id = tile.get("workoutSignupId") if isinstance(tile, dict) else None
                if signup_id and signup_id not in seen:
                    seen.add(signup_id)
                    signups.append({"id": signup_id, "workoutId": tile.get("workoutId"),
                                    "plannedDate": f"{today}T00:00:00Z"})
        return signups

    def schedule_workout(self, workout_id: str, date: Union[str, _dt.date]) -> Dict[str, Any]:
        """
        Puts a workout (custom or library) on the Tonal calendar for a date.
        Checks the calendar first so calling it twice does not double-book.

        Returns {"status": "scheduled" | "already_scheduled", "workoutId", "date", "workoutSignupId"}.
        """
        day = self._iso_date(date)
        today = self._utc_today()
        if day < today:
            raise ValueError(f"Tonal's calendar starts at {today} (it follows UTC dates), so {day} cannot be scheduled.")

        def find_signup() -> Optional[Dict[str, Any]]:
            for signup in self._scheduled(day):
                if signup.get("workoutId") == workout_id and str(signup.get("plannedDate", ""))[:10] == day:
                    return signup
            return None

        existing = find_signup()
        if existing:
            return {"status": "already_scheduled", "workoutId": workout_id, "date": day,
                    "workoutSignupId": existing.get("id")}

        try:
            self._send("POST", "workout_signups", query_params={"forWorkoutScheduling": "true"},
                       json_body={"workoutId": workout_id, "plannedDate": f"{day}T00:00:00.000Z"})
        except (TonalApiError, requests.ConnectionError, requests.Timeout) as error:
            # When the outcome is unknown, look before reporting failure.
            if isinstance(error, TonalApiError) and error.status < 500 and error.status != 429:
                raise
            landed = find_signup()
            if not landed:
                raise
            return {"status": "scheduled", "workoutId": workout_id, "date": day, "workoutSignupId": landed.get("id")}

        landed = find_signup()
        if not landed:
            raise RuntimeError(
                f"Tonal accepted the request, but {workout_id} is not on the calendar for {day}. "
                "Check get_workout_signups() before retrying."
            )
        return {"status": "scheduled", "workoutId": workout_id, "date": day, "workoutSignupId": landed.get("id")}

    def unschedule_workout(self, workout_id: str, date: Optional[Union[str, _dt.date]] = None) -> List[str]:
        """
        Takes a workout off the calendar on a date, or on every upcoming day when no date
        is given. Returns the dates it was removed from (empty if it was not scheduled).
        """
        day = self._iso_date(date) if date is not None else None
        today = self._utc_today()
        removed = set()
        for signup in self._scheduled(day):
            planned = str(signup.get("plannedDate", ""))[:10]
            if signup.get("workoutId") != workout_id:
                continue
            if (day and planned == day) or (not day and planned >= today):
                self.delete_workout_signup(signup["id"])
                removed.add(planned)
        return sorted(removed)

    def delete_workout_signup(self, signup_id: str) -> None:
        """Removes one calendar entry by its signup ID."""
        self._send("DELETE", "workout_signup", path_kwargs={"signup_id": signup_id})

    # --- Custom workouts ---

    def get_custom_workouts(self, offset: int = 0, limit: int = 100) -> List[Dict[str, Any]]:
        """Fetches the user's custom workouts."""
        items, _ = self._fetch_page("custom_workouts", offset, limit)
        return items

    def get_all_custom_workouts(self, page_size: int = 100, max_pages: int = 50) -> List[Dict[str, Any]]:
        """Fetches every custom workout, newest first, one page of `page_size` at a time."""
        out: List[Dict[str, Any]] = []
        for page in range(max_pages):
            items, total = self._fetch_page("custom_workouts", page * page_size, page_size)
            items = [i for i in items if isinstance(i, dict)]
            out.extend(items)
            if len(items) < page_size or (total is not None and len(out) >= total):
                break
        return out

    def get_custom_workout(self, workout_id: str) -> Dict[str, Any]:
        """
        Fetches one custom workout with its sets. Note: Tonal still answers this for a
        deleted workout, so use get_all_custom_workouts() to check that one exists.
        """
        return self._fetch_endpoint("custom_workout", path_kwargs={"workout_id": workout_id})

    def build_workout_sets(self, blocks: List[Dict[str, Any]],
                           movements: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
        """
        Turns a simple block description into the set rows Tonal expects. See
        pytonal_unofficial.workouts.build_workout_sets for the input format. Fetches the
        movement catalog when one is not passed in.
        """
        return build_workout_sets(blocks, movements if movements is not None else self.get_movement_catalog())

    def get_workout_estimate(self, sets: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Asks Tonal how long a workout would take without saving it. Takes the set rows
        from build_workout_sets(). Returns {"duration": seconds}.
        """
        return self._send("POST", "workout_estimate", json_body=sets, retry=True)

    def create_custom_workout(self, title: str, sets: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Saves a new custom workout to the user's account and returns Tonal's response
        (including its "id"). Takes the set rows from build_workout_sets().
        Not retried automatically: each successful call creates another workout.
        Raises ValueError for a blank title or no sets, before asking Tonal.
        """
        if not isinstance(title, str) or not title.strip():
            raise ValueError("A custom workout needs a name.")
        if not sets:
            raise ValueError("A custom workout needs at least one set.")
        return self._send("POST", "custom_workouts", json_body={
            "title": title.strip(),
            "sets": sets,
            "createdSource": "WorkoutBuilder",
        }, retry=False)

    def update_custom_workout(self, workout_id: str, sets: List[Dict[str, Any]],
                              title: Optional[str] = None) -> Any:
        """
        Replaces the sets (and optionally the title) of an existing custom workout. It keeps
        its ID, so calendar entries and share links still point to it. Pass the full new
        list of sets, not just the changes.
        """
        if not any(w.get("id") == workout_id for w in self.get_all_custom_workouts()):
            raise ValueError(f"No custom workout {workout_id} on this account.")

        current = self.get_custom_workout(workout_id)
        return self._send("PUT", "custom_workout", path_kwargs={"workout_id": workout_id}, retry=True, json_body={
            "title": title or current.get("title"),
            "description": current.get("description") or "",
            "coachId": current.get("coachId") or NO_COACH_ID,
            "level": current.get("level") or "",
            "assetId": current.get("assetId"),
            "sets": sets,
            "createdSource": "WorkoutBuilder",
        })

    def delete_custom_workout(self, workout_id: str) -> None:
        """Permanently deletes a custom workout. Completed workout history is not affected."""
        self._send("DELETE", "custom_workout", path_kwargs={"workout_id": workout_id})

    def share_custom_workout(self, workout_id: str) -> str:
        """Returns a deep link that opens a custom workout in the Tonal app, for sharing with another member."""
        result = self._send("POST", "share_workout", path_kwargs={"workout_id": workout_id})
        return result["deepLinkUrl"]
