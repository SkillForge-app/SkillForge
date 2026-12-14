from fastapi.routing import APIRoute

from backend.app.api.routes import design_runs


def test_design_routes_do_not_initialize_pipeline():
    expected = {
        "create_design_run",
        "answer_design_run",
    }

    checked = set()

    for route in design_runs.router.routes:
        if not isinstance(route, APIRoute):
            continue

        name = route.endpoint.__name__

        if name not in expected:
            continue

        assert "POST" in route.methods

        dependencies = list(route.dependant.dependencies)

        while dependencies:
            dependency = dependencies.pop()

            assert dependency.call is not design_runs.pipeline_dependency

            dependencies.extend(dependency.dependencies)

        checked.add(name)

    assert checked == expected
