"""Unexpected failures keep the shared error envelope and hide internals."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_unhandled_errors_use_the_error_envelope() -> None:
    app = create_app()

    @app.get("/boom-test", include_in_schema=False)
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom-test")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "خطای داخلی سرور؛ لطفاً دوباره تلاش کنید.",
        }
    }
    assert "secret internal detail" not in response.text
