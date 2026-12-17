"""Access control: a caller only ever reaches their own students.

Expected access in the matrix test is derived from students.json alone
(each student's parent_ids and coach_id), independently of the parents and
coaches files that access.py reads, so the two cross-check each other.
"""
import json

import pytest

from app import registry, store
from app.access import Caller, allowed_students, identify, resolve_session, resolve_student
from app.errors import ToolError

STUDENTS = json.loads((store.DATA_DIR / "students.json").read_text())
ALL_STUDENT_IDS = sorted(s["student_id"] for s in STUDENTS)


def expected_access(caller_id: str, role: str) -> set[str]:
    if role == "teen":
        return {caller_id}
    if role == "parent":
        return {s["student_id"] for s in STUDENTS if caller_id in s["parent_ids"]}
    return {s["student_id"] for s in STUDENTS if s["coach_id"] == caller_id}


ALL_CALLERS = ([(s["student_id"], "teen") for s in STUDENTS]
               + [(p, "parent") for p in sorted({p for s in STUDENTS for p in s["parent_ids"]})]
               + [(c, "coach") for c in sorted({s["coach_id"] for s in STUDENTS})])


def code_of(fn, *args):
    with pytest.raises(ToolError) as e:
        fn(*args)
    return e.value.code


# --- identity -----------------------------------------------------------------

@pytest.mark.parametrize("caller_id, role", [("ST001", "teen"), ("P001", "parent"), ("C01", "coach")])
def test_known_callers_are_identified(caller_id, role):
    assert identify(caller_id, role) == Caller(caller_id, role)


@pytest.mark.parametrize("caller_id, role", [
    ("ST001", "parent"),   # teen claiming to be a parent
    ("ST001", "coach"),    # teen claiming to be a coach
    ("P001", "teen"),
    ("P001", "coach"),     # parent claiming to be a coach
    ("C01", "parent"),
    ("P999", "parent"),    # unknown id
    ("ST016", "teen"),
    ("p001", "parent"),    # identity is exact, never normalised
    (" P001", "parent"),
    ("P001", "Parent"),    # role is exact too
    ("P001", "admin"),
    ("P001", ""),
    ("P001", None),
    ("P001", ["parent"]),  # unhashable role must not crash
    (None, "parent"),
    (1, "parent"),
    (["P001"], "parent"),
])
def test_spoofed_or_unknown_identity_is_forbidden(caller_id, role):
    assert code_of(identify, caller_id, role) == "forbidden"


# --- the full caller x student matrix ------------------------------------------

@pytest.mark.parametrize("caller_id, role", ALL_CALLERS)
def test_allowed_students_match_relationships_in_students_json(caller_id, role):
    assert set(allowed_students(identify(caller_id, role))) == expected_access(caller_id, role)


@pytest.mark.parametrize("caller_id, role", ALL_CALLERS)
def test_every_other_student_is_forbidden(caller_id, role):
    caller = identify(caller_id, role)
    mine = expected_access(caller_id, role)
    for sid in ALL_STUDENT_IDS:
        if sid in mine:
            assert resolve_student(caller, sid) == sid
        else:
            assert code_of(resolve_student, caller, sid) == "forbidden", sid


# --- specific relationships from the data --------------------------------------

def test_parent_with_two_children_sees_both():
    assert allowed_students(identify("P004", "parent")) == ["ST005", "ST006"]


def test_both_parents_of_st008_see_her():
    assert resolve_student(identify("P006", "parent"), "ST008") == "ST008"
    assert resolve_student(identify("P007", "parent"), "ST008") == "ST008"


def test_teen_cannot_reach_a_sibling():
    assert code_of(resolve_student, identify("ST005", "teen"), "ST006") == "forbidden"


def test_coach_cannot_reach_another_coachs_student():
    assert code_of(resolve_student, identify("C01", "coach"), "ST003") == "forbidden"


# --- resolve_student argument handling ----------------------------------------

@pytest.mark.parametrize("omitted", [None, ""])
def test_omitted_student_id_means_the_only_student(omitted):
    assert resolve_student(identify("ST001", "teen"), omitted) == "ST001"
    assert resolve_student(identify("P001", "parent"), omitted) == "ST001"


def test_omitted_student_id_with_several_students_needs_clarification():
    assert code_of(resolve_student, identify("P004", "parent"), None) == "needs_clarification"
    assert code_of(resolve_student, identify("C01", "coach"), None) == "needs_clarification"


def test_student_id_from_the_model_is_normalised():
    assert resolve_student(identify("ST001", "teen"), " st001 ") == "ST001"


def test_unknown_student_is_not_found():
    assert code_of(resolve_student, identify("C01", "coach"), "ST999") == "not_found"


@pytest.mark.parametrize("bad", [1, ["ST001"], {"id": "ST001"}, True])
def test_non_string_student_id_is_invalid(bad):
    assert code_of(resolve_student, identify("ST001", "teen"), bad) == "invalid_request"


# --- sessions --------------------------------------------------------------------

def test_own_session_resolves():
    assert resolve_session(identify("P014", "parent"), "S005")["student_id"] == "ST014"
    assert resolve_session(identify("C02", "coach"), "s005")["session_id"] == "S005"


def test_other_familys_session_is_forbidden():
    assert code_of(resolve_session, identify("P001", "parent"), "S005") == "forbidden"
    assert code_of(resolve_session, identify("C01", "coach"), "S005") == "forbidden"


def test_unknown_session_is_not_found():
    assert code_of(resolve_session, identify("P001", "parent"), "S999") == "not_found"


@pytest.mark.parametrize("bad", [None, "", "   ", 5])
def test_missing_or_malformed_session_id_is_invalid(bad):
    assert code_of(resolve_session, identify("P001", "parent"), bad) == "invalid_request"


# --- through HTTP: identity is checked before any tool runs -----------------------

@pytest.fixture
def probe(monkeypatch):
    """A test-only tool that records whether it ran."""
    calls = []

    def fn(caller, args):
        calls.append(caller)
        return {"student_id": resolve_student(caller, args.get("student_id"))}

    probe_schema = registry.schema({"student_id": registry.STUDENT_ID})
    monkeypatch.setitem(registry.TOOLS, "probe", registry.Tool("probe", "test only", probe_schema, fn))
    return calls


def post(client, caller_id, role, **args):
    return client.post("/tools/probe", json={"caller_id": caller_id, "role": role, "args": args}).json()


def test_spoofed_role_is_refused_before_the_tool_runs(client, probe):
    resp = post(client, "ST001", "coach", student_id="ST003")
    assert resp["ok"] is False and resp["error"]["code"] == "forbidden"
    assert probe == []


def test_missing_identity_is_refused(client, probe):
    resp = client.post("/tools/probe", json={"args": {"student_id": "ST001"}}).json()
    assert resp["error"]["code"] == "forbidden"
    assert probe == []


def test_identity_smuggled_into_args_is_refused(client, probe):
    body = {"caller_id": "ST001", "role": "teen",
            "args": {"student_id": "ST002", "caller_id": "C01", "role": "coach"}}
    resp = client.post("/tools/probe", json=body).json()
    assert resp["error"]["code"] == "invalid_request"  # unknown args are rejected outright
    assert probe == []


def test_allowed_call_reaches_the_tool(client, probe):
    resp = post(client, "P004", "parent", student_id="ST006")
    assert resp == {"ok": True, "data": {"student_id": "ST006"}}
