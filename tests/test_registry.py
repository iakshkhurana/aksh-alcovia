"""Argument validation is driven by the same schemas GET /tools publishes."""
import pytest

from conftest import error


def test_get_tools_lists_each_tool_with_a_schema(client):
    tools = client.get("/tools").json()["tools"]
    assert {"list_students", "get_roadmap", "list_sessions", "get_progress", "search_faqs"} <= {t["name"] for t in tools}
    for t in tools:
        assert t["description"]
        assert t["input_schema"]["type"] == "object"
        assert t["input_schema"]["additionalProperties"] is False


def test_unknown_argument_is_rejected_and_named(call):
    resp = call("list_sessions", "ST001", "teen", student_id="ST001", limit="5")
    assert error(resp) == "invalid_request" and "limit" in resp["error"]["message"]


def test_null_counts_as_omitted(call):
    assert call("list_sessions", "ST001", "teen", student_id=None, status=None)["ok"] is True


@pytest.mark.parametrize("value", [1, True, ["ST001"], {"id": "ST001"}])
def test_non_string_argument_is_rejected(call, value):
    assert error(call("get_roadmap", "ST001", "teen", student_id=value)) == "invalid_request"


def test_identity_is_checked_before_arguments(call):
    # an unknown caller learns nothing about argument rules
    assert error(call("list_sessions", "X1", "teen", bogus="1")) == "forbidden"
