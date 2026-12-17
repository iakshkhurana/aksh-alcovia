"""The HTTP envelope: every tool response is HTTP 200 with ok/data or ok/error."""
import pytest

from app.errors import ToolError


def assert_error(resp, code):
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


def test_get_tools_returns_a_tool_list(client):
    resp = client.get("/tools")
    assert resp.status_code == 200
    assert isinstance(resp.json()["tools"], list)


def test_unknown_tool_is_not_found(client):
    resp = client.post("/tools/delete_everything", json={"caller_id": "P001", "role": "parent", "args": {}})
    assert_error(resp, "not_found")


def test_body_that_is_not_json_is_invalid_request(client):
    resp = client.post("/tools/list_students", content=b"not json", headers={"content-type": "application/json"})
    assert_error(resp, "invalid_request")


@pytest.mark.parametrize("body", [[], "text", 42, None])
def test_body_that_is_not_an_object_is_invalid_request(client, body):
    resp = client.post("/tools/list_students", json=body)
    assert_error(resp, "invalid_request")


@pytest.mark.parametrize("args", [[], "ST001", 5])
def test_args_that_are_not_an_object_are_invalid_request(client, args):
    resp = client.post("/tools/list_students", json={"caller_id": "P001", "role": "parent", "args": args})
    assert_error(resp, "invalid_request")


def test_tool_error_rejects_codes_outside_the_contract():
    with pytest.raises(ValueError):
        ToolError("server_error", "not a valid code")


def test_null_args_count_as_no_args(client):
    resp = client.post("/tools/list_students", json={"caller_id": "P001", "role": "parent", "args": None}).json()
    assert resp["ok"] is True


def test_missing_args_count_as_no_args(client):
    resp = client.post("/tools/list_students", json={"caller_id": "P001", "role": "parent"}).json()
    assert resp["ok"] is True
