import base64
import json
import time

import pytest
import requests
import responses
from responses import matchers

from pytonal_unofficial import NO_COACH_ID, TonalApiError, TonalAuthError, TonalClient

API = TonalClient.BASE_API_URL
USER = "user-123"


def make_jwt(exp: float) -> str:
    def seg(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    return f"{seg({'alg': 'none'})}.{seg({'exp': exp})}.sig"


TOKEN = make_jwt(time.time() + 3600)


@pytest.fixture
def client():
    c = TonalClient(email="a@example.com", password="pw", client_id="cid")
    c._sleep = lambda _s: None
    c.id_token = TOKEN
    c.token_expires_at = time.time() + 3600
    c.session.headers["Authorization"] = f"Bearer {TOKEN}"
    c.user_id = USER
    return c


@pytest.fixture
def mocked():
    with responses.RequestsMock() as rsps:
        yield rsps


def test_login_stores_refresh_token_and_expiry(mocked):
    mocked.post(TonalClient.AUTH_URL, json={"id_token": TOKEN, "refresh_token": "r1"})
    c = TonalClient(email="a@example.com", password="pw", client_id="cid")
    c.login()
    assert c.refresh_token == "r1"
    assert c.session.headers["Authorization"] == f"Bearer {TOKEN}"
    assert c.token_expires_at > time.time()


def test_login_bad_password_raises_auth_error(mocked):
    mocked.post(TonalClient.AUTH_URL, status=403,
                json={"error": "invalid_grant", "error_description": "Wrong email or password."})
    c = TonalClient(email="a@example.com", password="bad", client_id="cid")
    with pytest.raises(TonalAuthError):
        c.login()


@pytest.mark.parametrize("status", [429, 500, 503])
def test_login_when_tonal_is_busy_is_not_a_rejected_password(mocked, status):
    mocked.post(TonalClient.AUTH_URL, status=status, json={"error": "too_many_requests"})
    c = TonalClient(email="a@example.com", password="pw", client_id="cid")
    with pytest.raises(TonalApiError) as raised:
        c.login()
    assert raised.value.status == status


def test_401_uses_refresh_token_then_retries(client, mocked):
    client.refresh_token = "r1"
    new_token = make_jwt(time.time() + 7200)
    mocked.get(f"{API}/v6/users/{USER}/statistics", status=401)
    mocked.post(TonalClient.AUTH_URL, json={"id_token": new_token},
                match=[matchers.json_params_matcher(
                    {"grant_type": "refresh_token", "client_id": "cid", "refresh_token": "r1"})])
    mocked.get(f"{API}/v6/users/{USER}/statistics", json={"workouts": {"total": 3}})
    assert client.get_statistics() == {"workouts": {"total": 3}}
    assert client.id_token == new_token
    assert client.refresh_token == "r1"  # kept when Auth0 does not send a new one


def test_refresh_falls_back_to_password_login(client, mocked):
    client.refresh_token = "stale"
    mocked.post(TonalClient.AUTH_URL, status=403, json={"error": "invalid_grant"})
    mocked.post(TonalClient.AUTH_URL, json={"id_token": TOKEN, "refresh_token": "r2"})
    client.refresh()
    assert client.refresh_token == "r2"


def test_expired_token_refreshes_before_request(client, mocked):
    client.refresh_token = "r1"
    client.token_expires_at = time.time() - 10
    mocked.post(TonalClient.AUTH_URL, json={"id_token": TOKEN})
    mocked.get(f"{API}/v6/goals", json=[])
    assert client.get_goals() == []
    assert len(mocked.calls) == 2


def test_get_retries_transient_errors(client, mocked):
    mocked.get(f"{API}/v6/coaches", status=503)
    mocked.get(f"{API}/v6/coaches", status=429)
    mocked.get(f"{API}/v6/coaches", json=[{"id": "c1", "name": "Coach"}])
    assert client.get_coaches() == [{"id": "c1", "name": "Coach"}]


def test_get_gives_up_after_retries(client, mocked):
    for _ in range(3):
        mocked.get(f"{API}/v6/coaches", status=500, body="boom")
    with pytest.raises(TonalApiError) as info:
        client.get_coaches()
    assert info.value.status == 500
    assert isinstance(info.value, requests.HTTPError)


def test_create_is_not_retried(client, mocked):
    mocked.post(f"{API}/v6/user-workouts", status=503)
    with pytest.raises(TonalApiError):
        client.create_custom_workout("Push", [{"movementId": "m1"}])
    assert len(mocked.calls) == 1


def test_client_errors_are_not_retried(client, mocked):
    mocked.get(f"{API}/v6/coaches", status=404)
    with pytest.raises(TonalApiError):
        client.get_coaches()
    assert len(mocked.calls) == 1


def test_requests_have_timeouts(client, mocked):
    seen = {}
    original = client.session.request

    def spy(method, url, **kwargs):
        seen[method] = kwargs.get("timeout")
        return original(method, url, **kwargs)

    client.session.request = spy
    mocked.get(f"{API}/v6/goals", json=[])
    mocked.delete(f"{API}/v6/user-workouts/w1", status=204)
    client.get_goals()
    client.delete_custom_workout("w1")
    assert seen == {"GET": TonalClient.GET_TIMEOUT, "DELETE": TonalClient.WRITE_TIMEOUT}


@pytest.mark.parametrize("method_name,path,payload", [
    ("get_user", f"/v6/users/{USER}", {"id": USER}),
    ("get_statistics", f"/v6/users/{USER}/statistics", {}),
    ("get_current_streak", f"/v6/users/{USER}/streaks/current", {"currentStreak": 4}),
    ("get_goals", "/v6/goals", []),
    ("get_goal_metrics", "/v6/goal-metrics", []),
    ("get_metric_scores", f"/v6/users/{USER}/metric-scores", {}),
    ("get_target_scores", f"/v6/users/{USER}/target-scores", {}),
    ("get_library_workouts", "/v6/workouts", []),
    ("get_coaches", "/v6/coaches", []),
    ("get_training_types", "/v6/training-types", []),
])
def test_simple_read_endpoints(client, mocked, method_name, path, payload):
    mocked.get(f"{API}{path}", json=payload)
    assert getattr(client, method_name)() == payload


def test_daily_metrics_passes_days(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/metrics/daily",
               match=[matchers.query_param_matcher({"days": "14"})], json=[{"date": "2026-12-01"}])
    assert client.get_daily_metrics(14) == [{"date": "2026-12-01"}]


def test_id_endpoints_encode_ids(client, mocked):
    mocked.get(f"{API}/v6/workouts/a%2Fb", json={"id": "a/b"})
    assert client.get_library_workout("a/b") == {"id": "a/b"}


def test_paged_endpoints_send_pg_headers(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-summaries",
               match=[matchers.header_matcher({"pg-offset": "20", "pg-limit": "10"})],
               json=[{"id": "s1"}], headers={"pg-total": "21"})
    assert client.get_workout_summaries(offset=20, limit=10) == [{"id": "s1"}]


def test_user_endpoints_need_profile_first(client):
    client.user_id = None
    with pytest.raises(ValueError, match="get_profile"):
        client.get_statistics()


def test_calendar_clamps_past_dates_to_today(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/calendar", match=[matchers.query_param_matcher({
        "upcomingStartDate": "2026-12-19", "upcomingEndDate": "2026-12-26",
        "includeRecentActivities": "true", "includeRecommendations": "true", "includeDailyLift": "true",
    })], json={"days": []})
    assert client.get_calendar("2026-12-01", "2026-12-26") == {"days": []}


def test_estimate_is_a_post_of_the_sets(client, mocked):
    sets = [{"movementId": "m1", "prescribedReps": 10}]
    mocked.post(f"{API}/v6/user-workouts/estimate", match=[matchers.json_params_matcher(sets)],
                json={"duration": 600})
    assert client.get_workout_estimate(sets) == {"duration": 600}


def test_create_custom_workout(client, mocked):
    sets = [{"movementId": "m1"}]
    mocked.post(f"{API}/v6/user-workouts", match=[matchers.json_params_matcher(
        {"title": "Push", "sets": sets, "createdSource": "WorkoutBuilder"})], json={"id": "w1"})
    assert client.create_custom_workout("Push", sets) == {"id": "w1"}


def test_update_custom_workout_keeps_existing_fields(client, mocked):
    sets = [{"movementId": "m2"}]
    mocked.get(f"{API}/v6/user-workouts", json=[{"id": "w1"}])
    mocked.get(f"{API}/v6/user-workouts/w1", json={"id": "w1", "title": "Old", "assetId": "a1"})
    mocked.put(f"{API}/v6/user-workouts/w1", match=[matchers.json_params_matcher({
        "title": "Old", "description": "", "coachId": NO_COACH_ID, "level": "", "assetId": "a1",
        "sets": sets, "createdSource": "WorkoutBuilder",
    })], json={"id": "w1"})
    client.update_custom_workout("w1", sets)


def test_update_missing_workout_raises(client, mocked):
    mocked.get(f"{API}/v6/user-workouts", json=[{"id": "other"}])
    with pytest.raises(ValueError, match="No custom workout"):
        client.update_custom_workout("w1", [])


def test_get_all_custom_workouts_pages_until_a_short_page(client, mocked):
    first = [{"id": f"w{i}"} for i in range(100)]
    mocked.get(f"{API}/v6/user-workouts", match=[matchers.header_matcher({"pg-offset": "0"})], json=first)
    mocked.get(f"{API}/v6/user-workouts", match=[matchers.header_matcher({"pg-offset": "100"})], json=[{"id": "old"}])
    found = client.get_all_custom_workouts()
    assert len(found) == 101 and found[-1]["id"] == "old"


def test_update_finds_a_custom_past_the_first_page(client, mocked):
    mocked.get(f"{API}/v6/user-workouts", match=[matchers.header_matcher({"pg-offset": "0"})],
               json=[{"id": f"w{i}"} for i in range(100)])
    mocked.get(f"{API}/v6/user-workouts", match=[matchers.header_matcher({"pg-offset": "100"})], json=[{"id": "old"}])
    mocked.get(f"{API}/v6/user-workouts/old", json={"id": "old", "title": "Old"})
    mocked.put(f"{API}/v6/user-workouts/old", json={"id": "old"})
    client.update_custom_workout("old", [{"movementId": "m"}], title="New")


def test_share_returns_deep_link(client, mocked):
    mocked.post(f"{API}/v6/users/{USER}/user-workouts/w1/share", json={"deepLinkUrl": "https://link"})
    assert client.share_custom_workout("w1") == "https://link"


def test_schedule_workout_posts_then_confirms(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    signups = f"{API}/v6/users/{USER}/workout-signups"
    mocked.get(signups, json=[])
    mocked.post(signups, match=[
        matchers.query_param_matcher({"forWorkoutScheduling": "true"}),
        matchers.json_params_matcher({"workoutId": "w1", "plannedDate": "2026-12-21T00:00:00.000Z"}),
    ], json={})
    mocked.get(signups, json=[{"id": "s1", "workoutId": "w1", "plannedDate": "2026-12-21T00:00:00.000Z"}])
    result = client.schedule_workout("w1", "2026-12-21")
    assert result == {"status": "scheduled", "workoutId": "w1", "date": "2026-12-21", "workoutSignupId": "s1"}


def test_schedule_workout_does_not_double_book(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/workout-signups",
               json=[{"id": "s1", "workoutId": "w1", "plannedDate": "2026-12-21T00:00:00.000Z"}])
    assert client.schedule_workout("w1", "2026-12-21")["status"] == "already_scheduled"
    assert len(mocked.calls) == 1


def test_schedule_rejects_past_dates(client, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    with pytest.raises(ValueError, match="cannot be scheduled"):
        client.schedule_workout("w1", "2026-12-18")


def test_unschedule_all_upcoming(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/workout-signups", json=[
        {"id": "old", "workoutId": "w1", "plannedDate": "2026-12-01T00:00:00.000Z"},
        {"id": "s1", "workoutId": "w1", "plannedDate": "2026-12-20T00:00:00.000Z"},
        {"id": "s2", "workoutId": "w1", "plannedDate": "2026-12-22T00:00:00.000Z"},
        {"id": "x", "workoutId": "w2", "plannedDate": "2026-12-22T00:00:00.000Z"},
    ])
    mocked.get(f"{API}/v6/users/{USER}/calendar", json={"dailySchedules": [{"date": "2026-12-19", "tiles": [
        {"type": "CUSTOM_WORKOUT", "workoutId": "w1", "workoutSignupId": "t1"}]}]})
    mocked.delete(f"{API}/v6/users/{USER}/workout-signups/s1", status=204)
    mocked.delete(f"{API}/v6/users/{USER}/workout-signups/s2", status=204)
    mocked.delete(f"{API}/v6/users/{USER}/workout-signups/t1", status=204)
    assert client.unschedule_workout("w1") == ["2026-12-19", "2026-12-20", "2026-12-22"]


def calendar_today(*tiles):
    return {"dailySchedules": [{"date": "2026-12-19", "tiles": list(tiles)}]}


def test_schedule_for_today_confirms_from_the_calendar(client, mocked, monkeypatch):
    # Tonal's signup list leaves out days that have started (UTC), so today's signups show only on the calendar.
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    signups = f"{API}/v6/users/{USER}/workout-signups"
    calendar = f"{API}/v6/users/{USER}/calendar"
    mocked.get(signups, json=[])
    mocked.get(calendar, match=[matchers.query_param_matcher({
        "upcomingStartDate": "2026-12-19", "upcomingEndDate": "2026-12-19", "includeRecentActivities": "false",
        "includeRecommendations": "false", "includeDailyLift": "false"})],
        json=calendar_today({"type": "PROGRAM_WORKOUT", "workoutId": "p1"}))
    mocked.post(signups, json={})
    mocked.get(signups, json=[])
    mocked.get(calendar, json=calendar_today({"type": "CUSTOM_WORKOUT", "workoutId": "w1", "workoutSignupId": "t1"}))
    result = client.schedule_workout("w1", "2026-12-19")
    assert result == {"status": "scheduled", "workoutId": "w1", "date": "2026-12-19", "workoutSignupId": "t1"}


def test_schedule_for_today_does_not_double_book(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/workout-signups", json=[])
    mocked.get(f"{API}/v6/users/{USER}/calendar",
               json=calendar_today({"type": "CUSTOM_WORKOUT", "workoutId": "w1", "workoutSignupId": "t1"}))
    assert client.schedule_workout("w1", "2026-12-19")["status"] == "already_scheduled"
    assert len(mocked.calls) == 2


def test_unschedule_today_finds_it_on_the_calendar(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/workout-signups", json=[])
    mocked.get(f"{API}/v6/users/{USER}/calendar", json=calendar_today(
        {"type": "CUSTOM_WORKOUT", "workoutId": "w1", "workoutSignupId": "t1"},
        {"type": "CUSTOM_WORKOUT", "workoutId": "w2", "workoutSignupId": "t2"}, "junk"))
    mocked.delete(f"{API}/v6/users/{USER}/workout-signups/t1", status=204)
    assert client.unschedule_workout("w1", "2026-12-19") == ["2026-12-19"]


def test_logout_revokes_refresh_token(client, mocked):
    client.refresh_token = "r1"
    mocked.post(TonalClient.REVOKE_URL, match=[matchers.urlencoded_params_matcher(
        {"client_id": "cid", "token": "r1"})])
    assert client.logout() is True
    assert client.id_token is None and client.refresh_token is None
    assert "Authorization" not in client.session.headers


# --- offline_access and token-only clients ---

def _scope_of(call):
    return json.loads(call.request.body)["scope"]


def test_login_requests_refresh_token_by_default(mocked):
    mocked.post(TonalClient.AUTH_URL, json={"id_token": TOKEN, "refresh_token": "r1"})
    c = TonalClient(email="a@example.com", password="pw", client_id="cid")
    c.login()
    assert _scope_of(mocked.calls[0]) == "openid profile email offline_access"


def test_login_without_offline_access_skips_refresh_token(mocked):
    mocked.post(TonalClient.AUTH_URL, json={"id_token": TOKEN})
    c = TonalClient(email="a@example.com", password="pw", client_id="cid", offline_access=False)
    c.login()
    assert _scope_of(mocked.calls[0]) == "openid profile email"
    assert c.refresh_token is None


def test_from_token_needs_no_credentials_and_ignores_env(mocked, monkeypatch):
    monkeypatch.setenv("TONAL_EMAIL", "env@example.com")
    monkeypatch.setenv("TONAL_PASSWORD", "env-pw")
    c = TonalClient.from_token(TOKEN, user_id=USER)
    assert c.email is None and c.password is None and c.refresh_token is None
    assert c.user_id == USER
    mocked.get(f"{API}/v6/users/{USER}/statistics", json={"ok": True})
    assert c.get_statistics() == {"ok": True}
    assert mocked.calls[0].request.headers["Authorization"] == f"Bearer {TOKEN}"


def test_from_token_without_user_id_still_needs_profile():
    c = TonalClient.from_token(TOKEN)
    with pytest.raises(ValueError, match="get_profile"):
        c.get_statistics()


def test_from_token_rejects_empty_token():
    with pytest.raises(TonalAuthError):
        TonalClient.from_token("")


def test_expired_token_client_raises_without_contacting_tonal(mocked):
    # The mocked fixture fails the test if any request is sent.
    c = TonalClient.from_token(make_jwt(time.time() - 10), user_id=USER)
    with pytest.raises(TonalAuthError, match="Sign in again"):
        c.get_statistics()
    assert len(mocked.calls) == 0


def test_rejected_token_client_raises_without_trying_login(mocked):
    c = TonalClient.from_token(TOKEN, user_id=USER)
    mocked.get(f"{API}/v6/users/{USER}/statistics", status=401)
    with pytest.raises(TonalAuthError):
        c.get_statistics()
    assert [call.request.url for call in mocked.calls] == [f"{API}/v6/users/{USER}/statistics"]


def test_token_client_cannot_log_in_after_logout(mocked):
    c = TonalClient.from_token(TOKEN, user_id=USER)
    assert c.logout() is False  # nothing to revoke
    with pytest.raises(TonalAuthError):
        c.get_statistics()
    assert len(mocked.calls) == 0


def test_get_activities_pages_with_query_params(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/activities",
               match=[matchers.query_param_matcher({"offset": "200", "limit": "50"})],
               json=[{"activityId": "a1", "workoutPreview": {"programName": "Blueprint"}}, "junk"])
    assert client.get_activities(offset=200, limit=50) == [
        {"activityId": "a1", "workoutPreview": {"programName": "Blueprint"}}]


def test_get_all_activities_keeps_paging_past_short_pages(client, mocked):
    for offset, ids in [(0, ["a1", "a2"]), (2, ["a3"]), (3, [])]:
        mocked.get(f"{API}/v6/users/{USER}/activities",
                   match=[matchers.query_param_matcher({"offset": str(offset), "limit": "5"})],
                   json=[{"activityId": i} for i in ids])
    assert [a["activityId"] for a in client.get_all_activities(page_size=5)] == ["a1", "a2", "a3"]


def test_get_all_activities_stops_when_a_page_repeats(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/activities", json=[{"activityId": "a1"}, {"activityId": "a2"}])
    assert [a["activityId"] for a in client.get_all_activities(page_size=2)] == ["a1", "a2"]
    assert len(mocked.calls) == 2


def test_get_program(client, mocked):
    mocked.get(f"{API}/v6/programs/p%201", json={"id": "p 1", "name": "Built to Last"})
    assert client.get_program("p 1")["name"] == "Built to Last"


def test_strength_history_asks_for_the_whole_history_by_default(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/strength-scores/history",
               match=[matchers.query_param_matcher({"limit": "36500"})], json=[{"overall": 1377}])
    assert client.get_strength_history() == [{"overall": 1377}]


def test_strength_history_passes_a_custom_limit(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/strength-scores/history",
               match=[matchers.query_param_matcher({"limit": "30"})], json=[])
    assert client.get_strength_history(limit=30) == []


def test_strength_distribution_for_everyone_sends_no_filter(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/strength-scores/distribution",
               match=[matchers.query_param_matcher({})], json={"percentile": 99})
    assert client.get_strength_distribution() == {"percentile": 99}


@pytest.mark.parametrize("given,sent", [("male", "Male"), ("FEMALE", "Female"), (" Male ", "Male")])
def test_strength_distribution_normalizes_gender(client, mocked, given, sent):
    mocked.get(f"{API}/v6/users/{USER}/strength-scores/distribution",
               match=[matchers.query_param_matcher({"gender": sent})], json={"percentile": 98})
    assert client.get_strength_distribution(gender=given) == {"percentile": 98}


def test_strength_distribution_rejects_other_genders(client):
    with pytest.raises(ValueError, match="gender must be one of Male, Female"):
        client.get_strength_distribution(gender="other")


def test_clients_leave_logging_to_the_application():
    import logging
    shared = logging.getLogger("pytonal_unofficial")
    app_handler = logging.StreamHandler()
    shared.addHandler(app_handler)
    shared.setLevel(logging.ERROR)
    try:
        client = TonalClient.from_token("tok")
        TonalClient.from_token("tok")
        assert client.logger.name == "pytonal_unofficial.client" and client.logger.propagate
        assert client.logger.level == logging.NOTSET                              # never sets its own level
        assert [type(h) for h in client.logger.handlers] == [logging.NullHandler]  # never adds output
        assert app_handler in shared.handlers and shared.level == logging.ERROR   # the app's setup is untouched
    finally:
        shared.removeHandler(app_handler)
        shared.setLevel(logging.NOTSET)



@pytest.mark.parametrize("title, sets, message", [
    ("", [{"movementId": "m1"}], "name"),
    ("   ", [{"movementId": "m1"}], "name"),
    (None, [{"movementId": "m1"}], "name"),
    ("Push", [], "at least one set"),
])
def test_create_custom_workout_refuses_a_blank_name_or_no_sets(client, mocked, title, sets, message):
    with pytest.raises(ValueError, match=message):
        client.create_custom_workout(title, sets)
    assert not mocked.calls


def test_create_custom_workout_trims_the_name(client, mocked):
    mocked.post(f"{API}/v6/user-workouts", json={"id": "w1"})
    client.create_custom_workout("  Push  ", [{"movementId": "m1"}])
    assert json.loads(mocked.calls[-1].request.body)["title"] == "Push"
