"""B1: clearing a move of a saved team member is persisted."""

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models.database import PokemonTeam, PokemonTeamMember
from app.models.pokemon import PokemonTeamMemberResponse
from app.routes import pokemon as pokemon_routes
from conftest import (
    COMMIT_ERRORS,
    INITIAL_MOVES,
    INT_PARSING_ERROR,
    INTERNAL_ERROR,
    MISSING_ID,
    MOVE_SLOTS,
    OTHER_POKEMON_ID,
    STALE_TIMESTAMP,
    STRING_TYPE_ERROR,
    find_by_id,
    invalid,
    outcome,
    read_all_state,
    read_row,
    too_long,
    validation_errors,
)

MOVE_1, MOVE_2, MOVE_3, MOVE_4 = MOVE_SLOTS
NEW_MOVE = "surf"
MAX_MOVE_LENGTH = 30
TEAM_NOT_FOUND = "Equipo no encontrado"
MEMBER_NOT_FOUND = "Miembro del equipo no encontrado"
CLEAR_FIRST = {MOVE_1: None}
FORBIDDEN_CHARS = ("value_error", "Value error, El movimiento contiene caracteres no permitidos")


def moves_path(team_id, member_id):
    return f"/teams/{team_id}/members/{member_id}/moves"


def moves_of(member):
    return {slot: member[slot] for slot in MOVE_SLOTS}


def without_moves(member):
    return {key: value for key, value in member.items() if key not in MOVE_SLOTS}


def fetch_team(user, team):
    return user.fetch(f"/teams/{team['id']}")


@pytest.fixture
def team(make_saved_team):
    return make_saved_team(members=[{}, {"pokemon_id": OTHER_POKEMON_ID, "pokemon_name": "charizard"}])


@pytest.fixture
def member(team):
    return team["members"][0]


@pytest.fixture
def patch_moves(user, team, member):
    return lambda body: user.call("PATCH", moves_path(team["id"], member["id"]), body)


@pytest.fixture
def apply_moves(user, team, member, patch_moves):
    """Apply a successful update and check that response, GET and storage agree."""

    def apply(body):
        response = patch_moves(body)
        assert response.status_code == 200, response.text
        returned = moves_of(response.json())
        fetched = find_by_id(fetch_team(user, team)["team_members"], member["id"])
        assert moves_of(fetched) == returned
        assert moves_of(read_row(PokemonTeamMember, member["id"])) == returned
        return returned

    return apply


@pytest.mark.parametrize(
    "body, expected_changes",
    [
        pytest.param({MOVE_2: NEW_MOVE}, {MOVE_2: NEW_MOVE}, id="B1.1-omitted-kept"),
        pytest.param({MOVE_2: f"  {NEW_MOVE} "}, {MOVE_2: NEW_MOVE}, id="B1.1-trimmed"),
        pytest.param({MOVE_3: "a" * MAX_MOVE_LENGTH}, {MOVE_3: "a" * MAX_MOVE_LENGTH}, id="B1.1-max-length"),
        pytest.param(
            {MOVE_1: NEW_MOVE, MOVE_2: None, MOVE_3: ""},
            {MOVE_1: NEW_MOVE, MOVE_2: None, MOVE_3: None},
            id="B1.4-mixed",
        ),
        pytest.param(CLEAR_FIRST, CLEAR_FIRST, id="B1.5-no-shift"),
        pytest.param({MOVE_2: None, MOVE_3: None}, {MOVE_2: None, MOVE_3: None}, id="B1.5-gap-in-middle"),
        pytest.param(dict.fromkeys(MOVE_SLOTS), dict.fromkeys(MOVE_SLOTS), id="B1.6-clear-all"),
        pytest.param(dict.fromkeys(MOVE_SLOTS, ""), dict.fromkeys(MOVE_SLOTS), id="B1.6-clear-all-blank"),
        pytest.param({}, {}, id="B1.7-empty-body"),
        pytest.param({"unknown": NEW_MOVE}, {}, id="B1.7-unknown-field-ignored"),
    ],
)
def test_should_apply_each_slot_rule_independently(apply_moves, body, expected_changes):
    """B1.1, B1.4, B1.5, B1.6, B1.7: each slot follows its own rule."""
    assert apply_moves(body) == {**INITIAL_MOVES, **expected_changes}


@pytest.mark.parametrize("slot", MOVE_SLOTS)
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="B1.2-null"),
        pytest.param("", id="B1.3-empty"),
        pytest.param("   ", id="B1.3-spaces"),
    ],
)
def test_should_clear_only_the_given_slot(apply_moves, slot, value):
    """B1.2, B1.3: null, empty and blank values are stored as NULL in any slot."""
    assert apply_moves({slot: value}) == {**INITIAL_MOVES, slot: None}


def test_should_accept_clearing_an_already_empty_slot(user, make_saved_team):
    """B1.2: clearing an empty slot is a no-op and the slot can be filled again."""
    team = make_saved_team(members=[CLEAR_FIRST])
    member = team["members"][0]
    path = moves_path(team["id"], member["id"])

    cleared = user.call("PATCH", path, CLEAR_FIRST)
    refilled = user.call("PATCH", path, {MOVE_1: NEW_MOVE})

    assert (cleared.status_code, refilled.status_code) == (200, 200)
    assert moves_of(cleared.json()) == {**INITIAL_MOVES, **CLEAR_FIRST}
    assert moves_of(refilled.json()) == {**INITIAL_MOVES, MOVE_1: NEW_MOVE}


@pytest.mark.parametrize("body", [{}, {MOVE_1: NEW_MOVE}, CLEAR_FIRST], ids=["empty", "assign", "clear"])
def test_b1_7_should_refresh_team_updated_at_on_success(team, apply_moves, body):
    apply_moves(body)

    assert read_row(PokemonTeam, team["id"])["updated_at"] > STALE_TIMESTAMP


def test_b1_8_should_keep_other_fields_and_members_untouched(user, team, member, patch_moves):
    before = fetch_team(user, team)["team_members"]
    teammate = team["members"][1]
    body = {MOVE_1: None, MOVE_2: NEW_MOVE, "level": 1, "nickname": "Hacked"}

    response = patch_moves(body)

    assert response.status_code == 200
    returned = response.json()
    assert set(returned) == set(PokemonTeamMemberResponse.model_fields)
    assert returned == {**find_by_id(before, member["id"]), MOVE_1: None, MOVE_2: NEW_MOVE}
    assert without_moves(read_row(PokemonTeamMember, member["id"])) == without_moves(member)
    after = fetch_team(user, team)["team_members"]
    assert find_by_id(after, teammate["id"]) == find_by_id(before, teammate["id"])
    assert read_row(PokemonTeamMember, teammate["id"]) == teammate


@pytest.mark.parametrize(
    "team_key, member_key, detail",
    [
        ("missing", "own", TEAM_NOT_FOUND),
        ("foreign", "foreign", TEAM_NOT_FOUND),
        ("foreign", "own", TEAM_NOT_FOUND),
        ("missing", "missing", TEAM_NOT_FOUND),
        ("own", "missing", MEMBER_NOT_FOUND),
        ("own", "sibling", MEMBER_NOT_FOUND),
        ("own", "foreign", MEMBER_NOT_FOUND),
    ],
)
def test_b1_9_should_return_404_and_change_nothing(
    user, other_user, team, make_saved_team, team_key, member_key, detail
):
    teams = {"own": team, "sibling": make_saved_team(), "foreign": make_saved_team(owner=other_user)}
    team_ids = {"missing": MISSING_ID, **{key: value["id"] for key, value in teams.items()}}
    member_ids = {"missing": MISSING_ID, **{key: value["members"][0]["id"] for key, value in teams.items()}}
    before = read_all_state()

    path = moves_path(team_ids[team_key], member_ids[member_key])
    response = user.call("PATCH", path, {MOVE_1: None, MOVE_2: NEW_MOVE})

    assert outcome(response) == (404, {"detail": detail})
    assert read_all_state() == before


@pytest.mark.parametrize("slot", MOVE_SLOTS)
@pytest.mark.parametrize(
    "value, error",
    [
        pytest.param("a" * (MAX_MOVE_LENGTH + 1), too_long(MAX_MOVE_LENGTH), id="too-long"),
        pytest.param(f" {'a' * MAX_MOVE_LENGTH}", too_long(MAX_MOVE_LENGTH), id="length-before-trim"),
        pytest.param("<script>", FORBIDDEN_CHARS, id="forbidden-chars"),
        pytest.param(42, STRING_TYPE_ERROR, id="not-a-string"),
    ],
)
def test_b1_10_should_reject_whole_body_when_one_slot_is_invalid(patch_moves, slot, value, error):
    before = read_all_state()
    body = {MOVE_1: None, MOVE_2: NEW_MOVE, MOVE_3: "", slot: value}

    response = patch_moves(body)

    assert validation_errors(response) == invalid(["body", slot], error)
    assert read_all_state() == before


@pytest.mark.parametrize(
    "team_id, member_id, field",
    [("abc", 1, "team_id"), (1, "abc", "member_id")],
)
def test_b1_10_should_reject_non_integer_path_ids(user, team_id, member_id, field):
    response = user.call("PATCH", moves_path(team_id, member_id), CLEAR_FIRST)

    assert validation_errors(response) == invalid(["path", field], INT_PARSING_ERROR)


def test_b1_10_should_validate_before_looking_up_the_team(user):
    response = user.call("PATCH", moves_path(MISSING_ID, MISSING_ID), {MOVE_1: 42})

    assert validation_errors(response) == invalid(["body", MOVE_1], STRING_TYPE_ERROR)


@pytest.mark.parametrize("body", [CLEAR_FIRST, {MOVE_1: 42}], ids=["valid-body", "invalid-body"])
def test_b1_9_should_require_authentication(team, member, unauthenticated, anonymous_call, body):
    """B1.9 / common contract: authentication runs before validation and lookup."""
    headers, expected = unauthenticated
    before = read_all_state()

    response = anonymous_call("PATCH", moves_path(team["id"], member["id"]), headers, body)

    assert outcome(response) == expected
    assert read_all_state() == before


@pytest.mark.parametrize("error", COMMIT_ERRORS)
def test_b1_11_should_roll_back_when_commit_fails(patch_moves, fail_commit, error):
    before = read_all_state()
    rolled_back = fail_commit(error)

    response = patch_moves({MOVE_1: None, MOVE_2: NEW_MOVE})

    assert outcome(response) == INTERNAL_ERROR
    assert rolled_back
    assert read_all_state() == before


@pytest.fixture
def team_queries():
    """ORM statements touching saved teams; authentication only reads users."""
    tables = (PokemonTeam.__tablename__, PokemonTeamMember.__tablename__)
    statements = []

    def record(execution):
        statement = str(execution.statement)
        if any(table in statement for table in tables):
            statements.append(statement)

    event.listen(Session, "do_orm_execute", record)
    yield statements
    event.remove(Session, "do_orm_execute", record)


def test_b1_12_route_should_delegate_persistence_to_a_service(user, team, monkeypatch, team_queries):
    """B1.12: the route forwards the request to the service and returns its result untouched."""
    member = team["members"][1]
    body = {MOVE_1: None, MOVE_2: NEW_MOVE}
    # Differs from the request, so any assignment made by the route would show.
    delegated = PokemonTeamMember(**{**member, MOVE_4: "delegated"})
    expected = PokemonTeamMemberResponse.model_validate(delegated).model_dump(mode="json")
    calls = []

    def fake_update(user_id, team_id, member_id, request, db):
        sent_moves = request.model_dump(exclude_unset=True)
        calls.append((user_id, team_id, member_id, sent_moves, isinstance(db, Session)))
        return delegated

    monkeypatch.setattr(pokemon_routes, "update_member_moves", fake_update)
    before = read_all_state()

    response = user.call("PATCH", moves_path(team["id"], member["id"]), body)

    assert calls == [(user.id, team["id"], member["id"], body, True)]
    assert outcome(response) == (200, expected)
    assert team_queries == []
    assert read_all_state() == before
