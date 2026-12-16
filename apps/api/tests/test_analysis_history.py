"""Named AI analysis history — save, list, read, delete, and access control."""

from fastapi.testclient import TestClient

from tests.helpers import login, login_as, login_owner

HISTORY_URL = "/api/v1/ai/analysis/history"


def _payload(**overrides: object) -> dict[str, object]:
    return {
        "scope": "dashboard",
        "name": "۷ روز گذشته",
        "content": "تحلیل کامل داشبورد",
        "model_id": "test-model",
        "generated_at": "2026-12-16T08:30:00+00:00",
        **overrides,
    }


def test_analysis_history_save_list_read_and_delete(client: TestClient) -> None:
    assert client.get(HISTORY_URL, params={"scope": "dashboard"}).status_code == 401
    assert client.post(HISTORY_URL, json=_payload()).status_code == 401

    login(client)
    saved = client.post(HISTORY_URL, json=_payload())
    assert saved.status_code == 201, saved.text
    entry = saved.json()
    assert entry["id"] > 0
    assert entry["scope"] == "dashboard"
    assert entry["name"] == "۷ روز گذشته"
    assert entry["content"] == "تحلیل کامل داشبورد"
    assert entry["model_id"] == "test-model"
    assert entry["generated_at"].startswith("2026-12-16T08:30:00")
    assert entry["created_at"]

    # A second save keeps both named snapshots, newest first, even with the
    # same name — history is append-only rather than an upsert.
    second = client.post(
        HISTORY_URL,
        json=_payload(name="  گزارش مدیریتی  ", content="متن دوم", generated_at=None),
    )
    assert second.status_code == 201, second.text
    assert second.json()["name"] == "گزارش مدیریتی"

    listed = client.get(HISTORY_URL, params={"scope": "dashboard"})
    assert listed.status_code == 200, listed.text
    items = listed.json()
    assert [item["id"] for item in items] == [second.json()["id"], entry["id"]]
    assert all("content" not in item for item in items)

    # Other scopes do not leak into the dashboard history.
    assert client.get(HISTORY_URL, params={"scope": "report:sale"}).json() == []
    report_entry = client.post(HISTORY_URL, json=_payload(scope="report:sale", name="فروش"))
    assert report_entry.status_code == 201, report_entry.text
    assert client.get(HISTORY_URL, params={"scope": "report:purchase"}).json() == []

    detail = client.get(f"{HISTORY_URL}/{entry['id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["content"] == "تحلیل کامل داشبورد"

    renamed = client.patch(f"{HISTORY_URL}/{entry['id']}", json={"name": "  نام تازه  "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "نام تازه"
    assert renamed.json()["content"] == "تحلیل کامل داشبورد"
    assert client.patch(f"{HISTORY_URL}/999999", json={"name": "x"}).status_code == 404
    assert client.patch(f"{HISTORY_URL}/{entry['id']}", json={"name": "   "}).status_code == 422
    assert (
        client.patch(
            f"{HISTORY_URL}/{entry['id']}", json={"name": "x", "scope": "dashboard"}
        ).status_code
        == 422
    )

    assert client.get(f"{HISTORY_URL}/999999").status_code == 404
    deleted = client.delete(f"{HISTORY_URL}/{entry['id']}")
    assert deleted.status_code == 204
    assert client.get(f"{HISTORY_URL}/{entry['id']}").status_code == 404
    # Delete is idempotent.
    assert client.delete(f"{HISTORY_URL}/{entry['id']}").status_code == 204


def test_analysis_history_validation(client: TestClient) -> None:
    login(client)
    assert client.post(HISTORY_URL, json=_payload(scope="unknown")).status_code == 422
    assert client.post(HISTORY_URL, json=_payload(name="   ")).status_code == 422
    assert client.post(HISTORY_URL, json=_payload(content="   ")).status_code == 422
    assert client.get(HISTORY_URL, params={"scope": "unknown"}).status_code == 422


def test_analysis_history_roles(client: TestClient) -> None:
    login(client)
    saved = client.post(HISTORY_URL, json=_payload()).json()

    created = client.post(
        "/api/v1/users",
        json={"username": "history-viewer", "password": "viewer-pass-123", "role": "viewer"},
    )
    assert created.status_code == 201, created.text
    login_as(client, "history-viewer", "viewer-pass-123")

    # Viewers can read history but cannot save or delete.
    assert client.get(HISTORY_URL, params={"scope": "dashboard"}).status_code == 200
    assert client.get(f"{HISTORY_URL}/{saved['id']}").status_code == 200
    assert client.post(HISTORY_URL, json=_payload()).status_code == 403
    assert client.patch(f"{HISTORY_URL}/{saved['id']}", json={"name": "تغییر"}).status_code == 403
    assert client.delete(f"{HISTORY_URL}/{saved['id']}").status_code == 403

    # The owner has full write access.
    login_owner(client)
    assert client.delete(f"{HISTORY_URL}/{saved['id']}").status_code == 204
