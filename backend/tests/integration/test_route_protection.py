from fastapi.routing import APIRoute

from app.main import app
from tests.helpers import API

_HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def _calls(dependant):
    yield dependant.call
    for sub in dependant.dependencies:
        yield from _calls(sub)


def _iter_api_routes(routes, seen=None):
    """Yield every APIRoute, descending into nested routers/mounts of any FastAPI version."""
    seen = set() if seen is None else seen
    for r in routes:
        if id(r) in seen:
            continue
        seen.add(id(r))
        if isinstance(r, APIRoute):
            yield r
            continue
        for attr in ("routes", "original_router", "router", "app"):
            child = getattr(r, attr, None)
            if child is None:
                continue
            sub = child if isinstance(child, list) else getattr(child, "routes", None)
            if sub:
                yield from _iter_api_routes(sub, seen)


def test_every_investigation_route_requires_membership():
    found = [r for r in _iter_api_routes(app.routes) if "{investigation_id}" in r.path]
    assert found, "route walk found no investigation routes; the walker needs updating"

    for route in found:
        assert any(getattr(c, "__tracepoint_membership__", False) for c in _calls(route.dependant)), (
            f"{sorted(route.methods)} {route.path} is not protected by require_membership"
        )

    # Cross-check against the OpenAPI schema so a walker gap cannot hide an unprotected route.
    spec_ops = sum(
        1
        for path, item in app.openapi()["paths"].items()
        if "{investigation_id}" in path
        for method in item
        if method in _HTTP_METHODS
    )
    found_ops = sum(len(r.methods - {"HEAD", "OPTIONS"}) for r in found)
    assert found_ops == spec_ops, f"walker saw {found_ops} operations, OpenAPI lists {spec_ops}"
    assert spec_ops >= 15


def test_health_is_public(make_client):
    r = make_client().get(f"{API}/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_error_envelope_and_security_headers(make_client):
    r = make_client().get(f"{API}/users/me")
    body = r.json()["error"]
    assert body["code"] == "UNAUTHENTICATED" and body["request_id"]
    assert r.headers["x-request-id"] == body["request_id"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_unknown_route_uses_error_envelope(make_client):
    r = make_client().get(f"{API}/does-not-exist")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"