from openapi_spec_validator import validate


def test_liveness_and_correlation_id(client):
    response = client.get("/health/live", headers={"X-Request-ID": "test-request-123"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"] == "test-request-123"


def test_readiness_uses_database(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "dependency": "database"}


def test_unknown_route_has_correlation_header(client):
    response = client.get("/api/v1/unknown")
    assert response.status_code == 404
    assert response.headers.get("X-Request-ID")
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_openapi_document_validates(client):
    validate(client.get("/openapi.json").json())

