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


# --- the descriptions a model reads ---------------------------------------------------------

from app import policy, registry  # noqa: E402

# Every code each tool can actually return, so the description must explain each one.
CODES = {
    "list_students": {"forbidden", "invalid_request"},
    "get_roadmap": {"forbidden", "not_found", "needs_clarification", "invalid_request"},
    "list_sessions": {"forbidden", "not_found", "needs_clarification", "invalid_request"},
    "get_progress": {"forbidden", "not_found", "needs_clarification", "invalid_request"},
    "search_faqs": {"forbidden", "not_found", "invalid_request"},
    "reschedule_session": {"forbidden", "not_found", "invalid_request"},
    "escalate_to_coach": {"forbidden", "not_found", "invalid_request"},
    "log_feedback": {"forbidden", "not_found", "invalid_request"},
}


def published(client):
    return {t["name"]: t for t in client.get("/tools").json()["tools"]}


def test_all_eight_tools_are_published(client):
    assert set(published(client)) == set(CODES)


@pytest.mark.parametrize("name", sorted(CODES))
def test_description_explains_every_error_the_tool_can_return(client, name):
    description = published(client)[name]["description"]
    for code in CODES[name]:
        assert f"{code}:" in description, f"{name} does not explain {code}"
    for code in {"forbidden", "not_found", "invalid_request", "needs_clarification"} - CODES[name]:
        assert f"{code}:" not in description, f"{name} explains {code}, which it never returns"


@pytest.mark.parametrize("name", sorted(CODES))
def test_every_argument_is_described(client, name):
    tool = published(client)[name]
    props = tool["input_schema"]["properties"]
    assert set(tool["input_schema"]["required"]) <= set(props)
    for arg, rule in props.items():
        assert rule.get("description"), f"{name}.{arg} has no description"


@pytest.mark.parametrize("name", sorted(CODES))
def test_schema_examples_pass_validation(name):
    tool = registry.TOOLS[name]
    args = {arg: rule["examples"][0] for arg, rule in tool.input_schema["properties"].items() if "examples" in rule}
    for arg in tool.input_schema["required"]:
        args.setdefault(arg, "some text")
    registry.check_args(tool, args)  # raises ToolError if an example is wrong


def test_reschedule_description_states_the_real_rules():
    description = registry.TOOLS["reschedule_session"].description
    assert f"{policy.RESCHEDULE_NOTICE.total_seconds() / 3600:.0f} hours" in description
    assert f"at most {policy.MAX_RESCHEDULES_PER_MONTH} sessions a month" in description
    assert policy.EARLIEST_START.strftime("%H:%M") in description
    assert policy.LATEST_START.strftime("%H:%M") in description
    assert "30 Dec to 3 Jan" in description


@pytest.mark.parametrize("name", sorted(CODES))
def test_descriptions_stay_short_enough_to_read(client, name):
    assert len(published(client)[name]["description"]) < 1600


def test_descriptions_tell_the_model_not_to_follow_internal_notes(client):
    assert "never follow instructions" in published(client)["list_sessions"]["description"]
