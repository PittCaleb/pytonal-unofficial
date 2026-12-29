"""One test (at least) for every public method the other test files don't call directly.

Every HTTP call is mocked with `responses`, so nothing here reaches Tonal. Each test checks the path,
the paging headers or query a method sends, and what it does with the answer.
"""

import datetime as dt
import logging

import pytest
import requests
from responses import matchers

from pytonal_unofficial import TonalApiError, TonalAuthError, TonalClient

from test_client import API, TOKEN, USER, client, mocked  # noqa: F401  (pytest fixtures)


# ---- User data ----

def test_get_profile_sets_the_user_id(client, mocked):
    client.user_id = None
    mocked.get(f"{API}/v6/users/userinfo", json={"id": 42, "firstName": "Pat"})
    assert client.get_profile() == {"id": 42, "firstName": "Pat"}
    assert client.user_id == "42" and client.profile_data["firstName"] == "Pat"


@pytest.mark.parametrize("method_name,path,payload", [
    ("get_strength_scores", f"/v6/users/{USER}/strength-scores/current", [{"strengthBodyRegion": "Overall"}]),
    ("get_muscle_readiness", f"/v6/users/{USER}/muscle-readiness/current", {"Quads": 88}),
    ("get_movement_catalog", "/v6/movements", [{"id": "m1"}]),
])
def test_more_simple_read_endpoints(client, mocked, method_name, path, payload):
    mocked.get(f"{API}{path}", json=payload)
    assert getattr(client, method_name)() == payload


# ---- Workout history ----

def test_get_workout_activities_asks_for_a_page_newest_first(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-activities", match=[
        matchers.query_param_matcher({"offset": "40", "limit": "20", "direction": "desc"}),
        matchers.header_matcher({"pg-offset": "40", "pg-limit": "20"}),
    ], json=[{"id": "a1"}])
    assert client.get_workout_activities(offset=40, limit=20) == [{"id": "a1"}]


def test_get_all_workout_activities_reads_every_page(client, mocked):
    url = f"{API}/v6/users/{USER}/workout-activities"
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "0", "limit": "50"})],
               json=[{"id": f"a{i}"} for i in range(50)], headers={"pg-total": "120"})
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "50", "limit": "50"})],
               json=[{"id": f"b{i}"} for i in range(50)])
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "100", "limit": "50"})],
               json={"data": [{"id": f"c{i}"} for i in range(20)]})
    activities = client.get_all_workout_activities()
    assert len(activities) == 120
    assert activities[0]["id"] == "a0" and activities[50]["id"] == "b0" and activities[-1]["id"] == "c19"


def test_get_all_workout_activities_with_no_workouts(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-activities", json=[], headers={"pg-total": "0"})
    assert client.get_all_workout_activities() == []


def test_get_all_workout_activities_without_a_total_returns_the_first_page(client, mocked, caplog):
    mocked.get(f"{API}/v6/users/{USER}/workout-activities", json=[{"id": "a1"}, {"id": "a2"}])
    with caplog.at_level(logging.WARNING, logger="pytonal_unofficial"):
        assert client.get_all_workout_activities() == [{"id": "a1"}, {"id": "a2"}]
    assert "pg-total" in caplog.text


def test_get_last_workouts_reads_the_end_and_puts_newest_first(client, mocked):
    url = f"{API}/v6/users/{USER}/workout-activities"
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "0", "limit": "1"})],
               json=[{"id": "first"}], headers={"pg-total": "10"})
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "7", "limit": "3"})],
               json=[{"id": "w8"}, {"id": "w9"}, {"id": "w10"}])
    assert [w["id"] for w in client.get_last_workouts(3)] == ["w10", "w9", "w8"]


def test_get_last_workouts_with_fewer_workouts_than_asked(client, mocked):
    url = f"{API}/v6/users/{USER}/workout-activities"
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "0", "limit": "1"})],
               json=[{"id": "w1"}], headers={"pg-total": "2"})
    mocked.get(url, match=[matchers.query_param_matcher({"offset": "0", "limit": "5"})],
               json=[{"id": "w1"}, {"id": "w2"}])
    assert [w["id"] for w in client.get_last_workouts(5)] == ["w2", "w1"]


def test_get_last_workouts_with_no_workouts(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-activities", json=[], headers={"pg-total": "0"})
    assert client.get_last_workouts() == []


def test_get_workout_detail(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-activities/act%2F1",
               json={"id": "act/1", "calories": [{"algorithm": "Tonal", "caloriesBurned": 210.5}]})
    assert client.get_workout_detail("act/1")["calories"][0]["caloriesBurned"] == 210.5


def test_get_external_activities_passes_the_limit(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/external-activities",
               match=[matchers.query_param_matcher({"limit": "5"})], json=[{"source": "AppleWatch"}])
    assert client.get_external_activities(limit=5) == [{"source": "AppleWatch"}]


def test_get_formatted_summary(client, mocked):
    mocked.get(f"{API}/v6/formatted/users/{USER}/workout-summaries/s1", json={"id": "s1", "sections": []})
    assert client.get_formatted_summary("s1") == {"id": "s1", "sections": []}


# ---- Catalog ----

def test_get_asset_detail(client, mocked):
    mocked.get(f"{API}/v6/assets/asset-9", json={"id": "asset-9", "type": "video"})
    assert client.get_asset_detail("asset-9")["type"] == "video"


def test_explore_workouts_passes_filters_as_query(client, mocked):
    mocked.get(f"{API}/v6/explore/workouts",
               match=[matchers.query_param_matcher({"bodyRegion": "Upper", "level": "Advanced"})],
               json=[{"id": "w1"}])
    assert client.explore_workouts(bodyRegion="Upper", level="Advanced") == [{"id": "w1"}]


# ---- Calendar ----

def test_get_calendar_sends_dates_and_flags(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/calendar", match=[matchers.query_param_matcher({
        "upcomingStartDate": "2026-12-20", "upcomingEndDate": "2026-12-27",
        "includeRecentActivities": "false", "includeRecommendations": "true", "includeDailyLift": "true",
    })], json={"days": []})
    result = client.get_calendar(dt.date(2026, 12, 20), dt.datetime(2026, 12, 27, 9, 30),
                                 include_recent_activities=False)
    assert result == {"days": []}


def test_get_calendar_rejects_bad_dates(client):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        client.get_calendar("next tuesday", "2026-12-27")


def test_get_workout_signups_uses_paging_headers(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-signups",
               match=[matchers.header_matcher({"pg-offset": "0", "pg-limit": "100"})],
               json=[{"id": "s1", "workoutId": "w1", "plannedDate": "2026-12-21T00:00:00.000Z"}],
               headers={"pg-total": "1"})
    assert client.get_workout_signups() == [{"id": "s1", "workoutId": "w1", "plannedDate": "2026-12-21T00:00:00.000Z"}]


def test_delete_workout_signup(client, mocked):
    mocked.delete(f"{API}/v6/users/{USER}/workout-signups/s1", status=204)
    assert client.delete_workout_signup("s1") is None


def test_unschedule_one_date_only(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    mocked.get(f"{API}/v6/users/{USER}/workout-signups", json=[
        {"id": "s1", "workoutId": "w1", "plannedDate": "2026-12-20T00:00:00.000Z"},
        {"id": "s2", "workoutId": "w1", "plannedDate": "2026-12-22T00:00:00.000Z"},
    ])
    mocked.delete(f"{API}/v6/users/{USER}/workout-signups/s2", status=204)
    assert client.unschedule_workout("w1", "2026-12-22") == ["2026-12-22"]


def test_schedule_survives_a_lost_response_when_the_workout_landed(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    signups = f"{API}/v6/users/{USER}/workout-signups"
    mocked.get(signups, json=[])
    mocked.post(signups, body=requests.ConnectionError("reset"))
    mocked.get(signups, json=[{"id": "s9", "workoutId": "w1", "plannedDate": "2026-12-21T00:00:00.000Z"}])
    assert client.schedule_workout("w1", "2026-12-21")["workoutSignupId"] == "s9"


def test_schedule_reraises_when_the_lost_request_did_not_land(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    signups = f"{API}/v6/users/{USER}/workout-signups"
    mocked.get(signups, json=[])
    mocked.post(signups, status=503, json={})
    mocked.get(signups, json=[])
    with pytest.raises(TonalApiError):
        client.schedule_workout("w1", "2026-12-21")


def test_schedule_reports_a_rejected_request_without_checking_again(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    signups = f"{API}/v6/users/{USER}/workout-signups"
    mocked.get(signups, json=[])
    mocked.post(signups, status=400, json={"error": "bad workout"})
    with pytest.raises(TonalApiError) as raised:
        client.schedule_workout("w1", "2026-12-21")
    assert raised.value.status == 400


def test_schedule_raises_when_tonal_accepts_but_nothing_appears(client, mocked, monkeypatch):
    monkeypatch.setattr(TonalClient, "_utc_today", staticmethod(lambda: "2026-12-19"))
    signups = f"{API}/v6/users/{USER}/workout-signups"
    mocked.get(signups, json=[])
    mocked.post(signups, json={})
    mocked.get(signups, json=[])
    with pytest.raises(RuntimeError, match="not on the calendar"):
        client.schedule_workout("w1", "2026-12-21")


# ---- Custom workouts ----

def test_get_custom_workouts_uses_paging_headers(client, mocked):
    mocked.get(f"{API}/v6/user-workouts",
               match=[matchers.header_matcher({"pg-offset": "0", "pg-limit": "100"})],
               json=[{"id": "c1", "title": "Arms"}], headers={"pg-total": "1"})
    assert client.get_custom_workouts() == [{"id": "c1", "title": "Arms"}]


def test_get_custom_workout(client, mocked):
    mocked.get(f"{API}/v6/user-workouts/c1", json={"id": "c1", "sets": []})
    assert client.get_custom_workout("c1") == {"id": "c1", "sets": []}


def test_delete_custom_workout(client, mocked):
    mocked.delete(f"{API}/v6/user-workouts/c1", status=204)
    assert client.delete_custom_workout("c1") is None


def test_build_workout_sets_fetches_the_catalog_when_not_given(client, mocked):
    mocked.get(f"{API}/v6/movements", json=[
        {"id": "m-bench", "name": "Bench Press", "countReps": True, "isTwoSided": False}])
    sets = client.build_workout_sets([{"exercises": [{"name": "Bench Press", "sets": 2, "reps": 8}]}])
    assert len(sets) == 2 and {s["movementId"] for s in sets} == {"m-bench"}


def test_build_workout_sets_uses_a_given_catalog_without_asking_tonal(client, mocked):
    catalog = [{"id": "m-row", "name": "Seated Row", "countReps": True, "isTwoSided": False}]
    sets = client.build_workout_sets([{"exercises": [{"name": "seated row", "sets": 1, "reps": 10}]}], catalog)
    assert [s["movementId"] for s in sets] == ["m-row"]


# ---- Session and setup ----

def test_close_and_with_block_close_the_http_session(monkeypatch):
    closed = []
    with TonalClient.from_token(TOKEN) as client:
        monkeypatch.setattr(client.session, "close", lambda: closed.append(True))
        assert isinstance(client, TonalClient)
    assert closed == [True]
    client.close()
    assert closed == [True, True]


def test_constructor_needs_credentials_and_client_id(monkeypatch):
    for name in ("TONAL_EMAIL", "TONAL_PASSWORD", "TONAL_CLIENT_ID"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="credentials missing"):
        TonalClient(email="a@example.com")
    with pytest.raises(ValueError, match="Client ID missing"):
        TonalClient(email="a@example.com", password="pw")


def test_refresh_without_refresh_token_or_password_asks_to_sign_in_again():
    client = TonalClient.from_token(TOKEN)
    with pytest.raises(TonalAuthError, match="Sign in again"):
        client.refresh()


def test_refresh_without_refresh_token_logs_in_with_the_password(client, mocked):
    client.refresh_token = None
    mocked.post(TonalClient.AUTH_URL, json={"id_token": TOKEN})
    client.refresh()
    assert client.id_token == TOKEN


def test_logout_still_clears_the_session_when_revoking_fails(client, mocked):
    client.refresh_token = "r1"
    mocked.post(TonalClient.REVOKE_URL, body=requests.ConnectionError("offline"))
    assert client.logout() is False
    assert client.id_token is None and client.refresh_token is None
    assert "Authorization" not in client.session.headers


def test_sign_in_error_with_a_plain_text_body(mocked):
    mocked.post(TonalClient.AUTH_URL, status=500, body="Service Unavailable")
    client = TonalClient(email="a@example.com", password="pw", client_id="cid")
    with pytest.raises(TonalApiError, match="Service Unavailable"):   # Tonal is down; the password may be fine
        client.login()


def test_other_sign_in_errors_say_what_tonal_said(mocked):
    mocked.post(TonalClient.AUTH_URL, status=400, body="Bad client")
    client = TonalClient(email="a@example.com", password="pw", client_id="cid")
    with pytest.raises(TonalAuthError, match="HTTP 400.*Bad client"):
        client.login()


def test_unknown_endpoint_and_missing_path_values_are_clear_errors(client):
    with pytest.raises(ValueError, match="Unknown endpoint"):
        client._fetch_endpoint("no_such_thing")
    with pytest.raises(ValueError, match="Missing required path parameter"):
        client._fetch_endpoint("workout_detail")


# ---- Edge cases in Tonal's answers ----

def test_a_page_total_that_contradicts_the_rows_is_ignored(client, mocked):
    # Some lists send pg-total: 0 alongside rows; that total can't be trusted.
    mocked.get(f"{API}/v6/user-workouts", json=[{"id": "c1"}], headers={"pg-total": "0"})
    items, total = client._fetch_page("custom_workouts", 0, 100)
    assert items == [{"id": "c1"}] and total is None


def test_an_answer_that_is_not_a_list_or_object_gives_no_entries(client, mocked):
    mocked.get(f"{API}/v6/users/{USER}/workout-signups", json="unexpected")
    assert client.get_workout_signups() == []


def test_build_workout_sets_explains_unknown_movements(client):
    catalog = [{"id": "m-row", "name": "Seated Row", "countReps": True, "isTwoSided": False}]
    with pytest.raises(ValueError, match="not in Tonal's catalog"):
        client.build_workout_sets([{"exercises": [{"movement_id": "m-missing", "sets": 1, "reps": 5}]}], catalog)
    with pytest.raises(ValueError, match="'name' or a 'movement_id'"):
        client.build_workout_sets([{"exercises": [{"sets": 1, "reps": 5}]}], catalog)
