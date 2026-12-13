from backend.app.queues import redis_connection, skills_queue


def test_skills_queue_configuration():
    assert skills_queue.name == "skills"
    assert skills_queue.connection is redis_connection
    from redis import Redis
    from backend.app.core.config import settings

    with Redis.from_url(settings.REDIS_URL) as expected:
        assert (
            redis_connection.connection_pool.connection_kwargs["db"]
            == expected.connection_pool.connection_kwargs["db"]
        )
