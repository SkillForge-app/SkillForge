import logging

from backend.app.services.worker_runtime import run_queue_worker


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def main() -> None:
    run_queue_worker()


if __name__ == "__main__":
    main()