import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
os.environ["LOCUST_SKIP_MONKEY_PATCH"] = "1"

from locust.exception import StopUser

from backend.performance.locustfile import GenerationUser


@pytest.mark.parametrize(
    ("host", "settings"),
    [
        ("http://127.0.0.1:8019", {}),
        (
            "https://production.example.com",
            {"SKILLFORGE_LOAD_TEST": "1"},
        ),
        (
            "https://production.example.com",
            {
                "SKILLFORGE_LOAD_TEST": "1",
                "SKILLFORGE_LOAD_TEST_HOST":
                    "https://production.example.com",
            },
        ),
        (
            "http://127.0.0.1:8000",
            {"SKILLFORGE_LOAD_TEST": "1"},
        ),
    ],
)
def test_unsafe_target_rejected(host, settings):
    user = SimpleNamespace(
        host=host,
        client=Mock(),
        request_json=Mock(),
    )

    with patch.dict(os.environ, settings, clear=True):
        from unittest.mock import Mock as SafetyMock
        from types import SimpleNamespace as SafetyNamespace
        _safety_fire = SafetyMock()
        user.environment = SafetyNamespace(
            process_exit_code=None,
            events=SafetyNamespace(
                request=SafetyNamespace(fire=_safety_fire),
            ),
        )
        user.reject_unsafe_start = (
            GenerationUser.reject_unsafe_start.__get__(user)
        )
        with pytest.raises(StopUser):
            GenerationUser.on_start(user)
        assert user.environment.process_exit_code == 1
        _safety_fire.assert_called_once()
        _event = _safety_fire.call_args.kwargs
        assert _event["request_type"] == "SAFETY"
        assert _event["name"] == "Load Test / Startup"
        assert isinstance(_event["exception"], RuntimeError)

    user.request_json.assert_not_called()


def test_local_target_accepted():
    client = Mock()
    client.get.return_value.status_code = 200
    client.get.return_value.json.return_value = {
        "load_test": True,
        "fake_ai": True,
    }


    user = SimpleNamespace(
        host="http://127.0.0.1:8019",
        client=client,
        request_json=Mock(
            side_effect=[
                {},
                {"token": {"access_token": "test-token"}},
            ]
        ),
    )

    with patch.dict(
        os.environ,
        {"SKILLFORGE_LOAD_TEST": "1"},
        clear=True,
    ):
        GenerationUser.on_start(user)

    assert user.request_json.call_count == 2
    assert client.trust_env is False

    assert client.headers.update.call_count == 2

    client.headers.update.assert_any_call(
        {"X-SkillForge-Load-Test": "1"}
    )

    client.headers.update.assert_any_call(
        {"Authorization": "Bearer test-token"}
    )


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (404, {}),
        (503, {}),
        (302, {}),
        (200, {}),
        (200, {"load_test": True, "fake_ai": False}),
        (200, {"load_test": False, "fake_ai": True}),
    ],
)
def test_unverified_server_rejected(status, payload):
    client = Mock()
    client.get.return_value.status_code = status
    client.get.return_value.json.return_value = payload

    user = SimpleNamespace(
        host="http://127.0.0.1:8019",
        client=client,
        request_json=Mock(),
    )

    with patch.dict(
        os.environ,
        {"SKILLFORGE_LOAD_TEST": "1"},
        clear=True,
    ):
        from unittest.mock import Mock as SafetyMock
        from types import SimpleNamespace as SafetyNamespace
        _safety_fire = SafetyMock()
        user.environment = SafetyNamespace(
            process_exit_code=None,
            events=SafetyNamespace(
                request=SafetyNamespace(fire=_safety_fire),
            ),
        )
        user.reject_unsafe_start = (
            GenerationUser.reject_unsafe_start.__get__(user)
        )
        with pytest.raises(StopUser):
            GenerationUser.on_start(user)
        assert user.environment.process_exit_code == 1
        _safety_fire.assert_called_once()
        _event = _safety_fire.call_args.kwargs
        assert _event["request_type"] == "SAFETY"
        assert _event["name"] == "Load Test / Startup"
        assert isinstance(_event["exception"], RuntimeError)

    user.request_json.assert_not_called()

    client.get.assert_called_once_with(
        "/internal/load-test-safety",
        name="Safety / Fake AI",
        timeout=5,
        allow_redirects=False,
    )
