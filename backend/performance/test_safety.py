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
        with pytest.raises(StopUser):
            GenerationUser.on_start(user)

    user.request_json.assert_not_called()


def test_local_target_accepted():
    client = Mock()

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

    client.headers.update.assert_called_once_with(
        {"Authorization": "Bearer test-token"}
    )
