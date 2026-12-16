import pytest


@pytest.mark.parametrize("path", ["/api/v1/health", "/api/v1/does-not-exist"])
def test_security_headers_present(client, path):
    response = client.get(path)

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
