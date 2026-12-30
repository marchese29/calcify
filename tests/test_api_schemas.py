from fastapi import status
from fastapi.testclient import TestClient


def test_due_time_without_a_timezone_is_rejected(signed_in: TestClient):
    # Not midnight, which Pydantic would read as a plain date.
    response = signed_in.patch(
        '/lists/home/tasks/abc-123', json={'due': '2026-12-31T09:00:00'}, headers={'If-Match': '"etag-1"'}
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
