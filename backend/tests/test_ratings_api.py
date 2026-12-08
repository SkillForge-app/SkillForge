from backend.tests.test_registry_api import setup as setup
import pytest

from backend.app.core.auth_dependencies import get_current_user
from backend.app.main import app
from backend.tests.test_registry_api import (
    BASE,
    create,
    payload,
    publish,
)


@pytest.fixture
def rating_setup(setup):
    client, db, owner, other = setup

    skill = create(client)
    publish(client, skill["id"])

    versions = client.get(
        f"{BASE}/{skill['id']}/versions"
    )

    assert versions.status_code == 200
    version = versions.json()[0]

    url = (
        f"{BASE}/{skill['id']}"
        f"/versions/{version['id']}/ratings"
    )

    return client, owner, other, skill, url


def test_create_rating(rating_setup):
    client, _, _, _, url = rating_setup

    response = client.post(
        url, json={"score": 5, "feedback": "Excellent"}
    )

    assert response.status_code == 201
    assert response.json()["score"] == 5
    assert response.json()["feedback"] == "Excellent"


def test_duplicate_rating(rating_setup):
    client, _, _, _, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    assert client.post(
        url, json={"score": 4}
    ).status_code == 409

    assert client.get(
        url + "/summary"
    ).json()["rating_count"] == 1


def test_different_users(rating_setup):
    client, _, other, _, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    app.dependency_overrides[get_current_user] = lambda: other

    assert client.post(
        url, json={"score": 3}
    ).status_code == 201

    summary = client.get(url + "/summary").json()

    assert summary["rating_count"] == 2
    assert summary["average_score"] == 4.0


def test_different_versions(rating_setup):
    client, _, _, skill, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    response = client.post(
        f"{BASE}/{skill['id']}/versions",
        json=payload(skill["name"], "2.0"),
    )

    assert response.status_code == 201

    version_id = response.json()["id"]

    url2 = (
        f"{BASE}/{skill['id']}"
        f"/versions/{version_id}/ratings"
    )

    assert client.post(
        url2, json={"score": 4}
    ).status_code == 201


@pytest.mark.parametrize(
    "score", [0, 6, -1, 2.5, "5", True, None]
)
def test_invalid_score(rating_setup, score):
    client, _, _, _, url = rating_setup

    assert client.post(
        url, json={"score": score}
    ).status_code == 422


def test_feedback_length(rating_setup):
    client, _, _, _, url = rating_setup

    assert client.post(
        url,
        json={"score": 5, "feedback": "x" * 2001},
    ).status_code == 422


def test_authentication(rating_setup):
    client, _, _, _, url = rating_setup

    app.dependency_overrides.pop(get_current_user)

    assert client.post(
        url, json={"score": 5}
    ).status_code == 401

    assert client.get(url + "/mine").status_code == 401

    assert client.patch(
        url + "/mine", json={"score": 4}
    ).status_code == 401

    assert client.delete(url + "/mine").status_code == 401


def test_update_rating(rating_setup):
    client, _, _, _, url = rating_setup

    assert client.post(
        url, json={"score": 3}
    ).status_code == 201

    response = client.patch(
        url + "/mine",
        json={"score": 5, "feedback": "Updated"},
    )

    assert response.status_code == 200
    assert response.json()["score"] == 5


def test_clear_feedback(rating_setup):
    client, _, _, _, url = rating_setup

    assert client.post(
        url, json={"score": 5, "feedback": "Good"}
    ).status_code == 201

    response = client.patch(
        url + "/mine", json={"feedback": None}
    )

    assert response.status_code == 200
    assert response.json()["feedback"] is None


def test_invalid_patch(rating_setup):
    client, _, _, _, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    assert client.patch(
        url + "/mine", json={}
    ).status_code == 422

    assert client.patch(
        url + "/mine", json={"score": None}
    ).status_code == 422


def test_other_user_cannot_modify(rating_setup):
    client, owner, other, _, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    app.dependency_overrides[get_current_user] = lambda: other

    assert client.patch(
        url + "/mine", json={"score": 1}
    ).status_code == 404

    assert client.delete(url + "/mine").status_code == 404

    app.dependency_overrides[get_current_user] = lambda: owner

    assert client.get(
        url + "/mine"
    ).json()["score"] == 5


def test_delete_rating(rating_setup):
    client, _, _, _, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    assert client.delete(url + "/mine").status_code == 204

    assert client.get(url + "/mine").status_code == 404

    summary = client.get(url + "/summary").json()

    assert summary["rating_count"] == 0
    assert summary["average_score"] is None


def test_empty_summary(rating_setup):
    client, _, _, _, url = rating_setup

    summary = client.get(url + "/summary").json()

    assert summary["rating_count"] == 0
    assert summary["average_score"] is None


def test_private_skill(setup):
    client, _, _, _ = setup

    skill = create(client)

    version = client.get(
        f"{BASE}/{skill['id']}/versions"
    ).json()[0]

    url = (
        f"{BASE}/{skill['id']}"
        f"/versions/{version['id']}/ratings"
    )

    assert client.post(
        url, json={"score": 5}
    ).status_code == 404

    assert client.get(url).status_code == 404
    assert client.get(url + "/summary").status_code == 404


def test_wrong_version(rating_setup):
    client, _, _, skill, url = rating_setup

    other = create(client)
    publish(client, other["id"])

    wrong_url = url.replace(skill["id"], other["id"], 1)

    assert client.post(
        wrong_url, json={"score": 5}
    ).status_code == 404


def test_pagination(rating_setup):
    client, _, other, _, url = rating_setup

    assert client.post(
        url, json={"score": 5}
    ).status_code == 201

    app.dependency_overrides[get_current_user] = lambda: other

    assert client.post(
        url, json={"score": 3}
    ).status_code == 201

    app.dependency_overrides.pop(get_current_user)

    first = client.get(
        url, params={"limit": 1}
    ).json()

    second = client.get(
        url, params={"limit": 1, "offset": 1}
    ).json()

    assert len(first) == len(second) == 1
    assert first[0]["id"] != second[0]["id"]
    assert "user_id" not in first[0]
