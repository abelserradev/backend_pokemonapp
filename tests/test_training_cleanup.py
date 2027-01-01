"""B2: training EVs do not survive the removal of a Pokémon."""

import pytest

from app.models.database import PokemonTeamMember, TrainingSession, UserPokemon
from conftest import (
    INT_PARSING_ERROR,
    INTERNAL_ERROR,
    MAX_EV_POINTS,
    MISSING_ID,
    OTHER_POKEMON_ID,
    POKEMON_ID,
    POKEMON_NAME,
    POKEMON_NOT_FOUND,
    build_stats,
    invalid,
    outcome,
    read_all_state,
    read_row,
    read_rows,
    validation_errors,
)

TEAM = "/team"
TRAINING = "/training"
REMOVED = (200, {"message": "Pokémon eliminado del equipo"})
BASE_STATS = build_stats(60)
TRAINED_EVS = build_stats(attack=100)
SAVED_EVS = build_stats(hp=4, speed=252)
WITH_STATS = {"base_stats": BASE_STATS}
WITHOUT_STATS = [
    pytest.param({}, id="omitted"),
    pytest.param({"base_stats": None}, id="null"),
    pytest.param({"base_stats": {}}, id="empty"),
]
ANY_STATS = [pytest.param(WITH_STATS, id="with-stats"), *WITHOUT_STATS]
SESSION_KINDS = [
    pytest.param([False], id="active"),
    pytest.param([True], id="completed"),
    pytest.param([False, True, False], id="duplicates"),
]
MEMBERS_TABLE = UserPokemon.__tablename__
SESSIONS_TABLE = TrainingSession.__tablename__


def member_path(member_id):
    return f"{TEAM}/{member_id}"


def payload(extra=None):
    return {"pokemon_id": POKEMON_ID, "pokemon_name": POKEMON_NAME, **(extra or {})}


def remove(user, member):
    return outcome(user.call("DELETE", member_path(member["id"])))


def add(user, extra=None):
    return user.call("POST", TEAM, payload(extra))


def sessions_of(owner, pokemon_id=POKEMON_ID):
    return read_rows(TrainingSession, user_id=owner.id, pokemon_id=pokemon_id)


def members_of(owner):
    return read_rows(UserPokemon, user_id=owner.id)


FRESH_PROGRESS = {
    "current_evs": build_stats(),
    "total_ev_points": 0,
    "remaining_points": MAX_EV_POINTS,
    "is_completed": False,
    "base_stats": BASE_STATS,
}


def progress(session):
    return {key: session[key] for key in FRESH_PROGRESS}


def owned_by(owner, rows):
    return [row for row in rows if row["user_id"] == owner.id]


@pytest.fixture
def make_sessions(make_session):
    return lambda kinds=(False, True): [make_session(is_completed=done) for done in kinds]


@pytest.fixture
def load_for_training(user, monkeypatch):
    monkeypatch.setattr("app.service.pokemon._obtener_base_stats_pokeapi", lambda *_: dict(BASE_STATS))

    def load(team):
        response = user.call("POST", f"/teams/{team['id']}/load-for-training")
        assert response.status_code == 200, response.text
        return response.json()

    return load


@pytest.fixture
def bystanders(other_user, make_member, make_session):
    """Sessions that must survive: another species and another user with the same species."""
    make_member(owner=other_user)
    return [
        make_session(pokemon_id=OTHER_POKEMON_ID),
        make_session(owner=other_user),
        make_session(owner=other_user, pokemon_id=OTHER_POKEMON_ID),
    ]


def reread(sessions):
    return [read_row(TrainingSession, session["id"]) for session in sessions]


@pytest.mark.parametrize("kinds", SESSION_KINDS)
def test_b2_1_should_delete_every_session_of_the_removed_member(user, make_member, make_sessions, kinds):
    member = make_member()
    make_sessions(kinds)

    assert remove(user, member) == REMOVED
    assert user.fetch(TRAINING) == []
    assert sessions_of(user) == []
    assert members_of(user) == []


def test_b2_2_should_delete_member_and_sessions_in_a_single_commit(
    user, make_member, make_sessions, commit_log
):
    member = make_member()
    make_sessions()
    commits = commit_log()

    assert remove(user, member) == REMOVED
    assert len(commits) == 1
    assert owned_by(user, commits[0][MEMBERS_TABLE]) == []
    assert owned_by(user, commits[0][SESSIONS_TABLE]) == []


def test_b2_2_should_keep_member_and_sessions_when_commit_fails(
    lenient_user, make_member, make_sessions, fail_commit
):
    member = make_member()
    make_sessions()
    before = read_all_state()
    fail_commit()

    response = lenient_user.call("DELETE", member_path(member["id"]))

    assert response.status_code == 500
    assert read_all_state() == before


@pytest.mark.parametrize("first_index", [0, 1], ids=["first-removed", "last-removed"])
def test_b2_3_should_keep_sessions_until_last_duplicate_is_removed(
    user, make_saved_team, load_for_training, first_index
):
    load_for_training(make_saved_team(members=[{}, {}]))
    members = members_of(user)
    sessions = sessions_of(user)

    assert remove(user, members[first_index]) == REMOVED
    assert members_of(user) == [members[1 - first_index]]
    assert sessions_of(user) == sessions

    assert remove(user, members[1 - first_index]) == REMOVED
    assert sessions_of(user) == []


def test_b2_4_should_remove_member_without_session(user, make_member):
    member = make_member()

    assert remove(user, member) == REMOVED
    assert user.fetch(TEAM) == []


def test_b2_5_should_only_delete_sessions_of_that_user_and_species(
    user, make_member, make_session, make_saved_team, bystanders
):
    member = make_member()
    make_member(pokemon_id=OTHER_POKEMON_ID)
    make_session()
    saved = make_saved_team()["members"][0]

    assert remove(user, member) == REMOVED
    assert sessions_of(user) == []
    assert reread(bystanders) == bystanders
    assert read_row(PokemonTeamMember, saved["id"]) == saved


@pytest.mark.parametrize("target", ["missing", "foreign"])
def test_b2_6_should_keep_sessions_when_removal_returns_404(
    user, other_user, make_member, make_session, target
):
    foreign = make_member(owner=other_user)
    make_session(owner=other_user)
    make_session()
    before = read_all_state()
    target_id = foreign["id"] if target == "foreign" else MISSING_ID

    assert remove(user, {"id": target_id}) == POKEMON_NOT_FOUND
    assert read_all_state() == before


def test_b2_6_should_reject_non_integer_id(user):
    response = user.call("DELETE", member_path("abc"))

    assert validation_errors(response) == invalid(["path", "team_pokemon_id"], INT_PARSING_ERROR)


@pytest.mark.parametrize("method", ["DELETE", "POST"])
def test_b2_6_should_require_authentication(
    make_member, make_session, unauthenticated, anonymous_call, method
):
    """B2.6, B2.10 / common contract: unauthenticated calls change nothing."""
    headers, expected = unauthenticated
    member = make_member()
    make_session()
    make_session(pokemon_id=OTHER_POKEMON_ID)
    before = read_all_state()
    calls = {"DELETE": (member_path(member["id"]), None), "POST": (TEAM, payload({"pokemon_id": OTHER_POKEMON_ID}))}
    path, body = calls[method]

    assert outcome(anonymous_call(method, path, headers, body)) == expected
    assert read_all_state() == before


@pytest.mark.parametrize("kinds", SESSION_KINDS)
def test_b2_7_should_replace_orphans_with_one_fresh_session(user, make_sessions, kinds):
    make_sessions(kinds)

    response = add(user, WITH_STATS)

    assert response.status_code == 200
    assert [progress(session) for session in user.fetch(TRAINING)] == [FRESH_PROGRESS]


@pytest.mark.parametrize("extra", WITHOUT_STATS)
def test_b2_8_should_discard_orphans_without_creating_a_session(user, make_sessions, extra):
    make_sessions()

    response = add(user, extra)

    assert response.status_code == 200
    assert [member["id"] for member in user.fetch(TEAM)] == [response.json()["id"]]
    assert sessions_of(user) == []


@pytest.mark.parametrize("extra", ANY_STATS)
def test_b2_9_should_restore_orphans_when_commit_fails(user, make_sessions, fail_commit, extra):
    make_sessions()
    before = read_all_state()
    fail_commit()

    assert outcome(add(user, extra)) == INTERNAL_ERROR
    assert read_all_state() == before


@pytest.mark.parametrize("extra", ANY_STATS)
def test_b2_9_should_discard_orphans_in_the_same_commit_as_the_insert(user, make_sessions, commit_log, extra):
    make_sessions()
    before = read_all_state()
    commits = commit_log()

    assert add(user, extra).status_code == 200
    first_commit = next(state for state in commits if state != before)
    assert len(owned_by(user, first_commit[MEMBERS_TABLE])) == 1
    assert [s for s in owned_by(user, first_commit[SESSIONS_TABLE]) if s["total_ev_points"]] == []


@pytest.mark.parametrize("extra", ANY_STATS)
@pytest.mark.parametrize(
    "active_ids, detail",
    [
        pytest.param([POKEMON_ID], f"{POKEMON_NAME} ya está en tu equipo", id="duplicate"),
        pytest.param(range(100, 106), "El equipo ya tiene 6 pokémon", id="full-team"),
    ],
)
def test_b2_10_should_keep_sessions_when_addition_is_rejected(
    user, make_member, make_sessions, active_ids, detail, extra
):
    for pokemon_id in active_ids:
        make_member(pokemon_id=pokemon_id)
    make_sessions()
    before = read_all_state()

    assert outcome(add(user, extra)) == (400, {"detail": detail})
    assert read_all_state() == before


@pytest.mark.parametrize("extra", ANY_STATS)
def test_b2_11_should_only_discard_orphans_of_that_user_and_species(user, make_session, bystanders, extra):
    make_session()

    assert add(user, extra).status_code == 200
    assert [s for s in sessions_of(user) if s["total_ev_points"]] == []
    assert reread(bystanders) == bystanders


def test_b2_12_should_start_from_zero_after_readding_a_trained_member(user):
    member = add(user, WITH_STATS).json()
    (session,) = user.fetch(TRAINING)
    trained = user.call("PUT", f"{TRAINING}/{session['id']}", {"current_evs": TRAINED_EVS})
    assert trained.json()["total_ev_points"] == 100

    assert remove(user, member) == REMOVED
    assert add(user, WITH_STATS).status_code == 200

    assert [progress(s) for s in user.fetch(TRAINING)] == [FRESH_PROGRESS]


@pytest.mark.parametrize("has_active_member", [False, True], ids=["orphan", "active"])
def test_b2_13_load_for_training_should_keep_saved_evs(
    user, make_member, make_session, make_saved_team, load_for_training, has_active_member
):
    if has_active_member:
        make_member()
    make_session()
    team = make_saved_team(members=[{"evs": SAVED_EVS}, {"evs": TRAINED_EVS}])

    loaded = load_for_training(team)

    assert [s["current_evs"] for s in loaded["sessions_created"]] == [SAVED_EVS, TRAINED_EVS]
    assert [s["current_evs"] for s in sessions_of(user)] == [SAVED_EVS, TRAINED_EVS]
    assert len(members_of(user)) == 2


def test_b2_14_training_crud_should_keep_working_without_a_member(user):
    created = user.call("POST", TRAINING, payload(WITH_STATS))
    assert created.status_code == 200
    path = f"{TRAINING}/{created.json()['id']}"

    updated = user.call("PUT", path, {"current_evs": TRAINED_EVS, "is_completed": True})
    assert progress(updated.json()) == {
        **FRESH_PROGRESS,
        "current_evs": TRAINED_EVS,
        "total_ev_points": 100,
        "remaining_points": MAX_EV_POINTS - 100,
        "is_completed": True,
    }

    assert outcome(user.call("DELETE", path)) == (200, {"message": "Sesión de entrenamiento eliminada"})
    assert sessions_of(user) == []


def test_b2_14_deleting_a_session_should_keep_its_member(user, make_member, make_session):
    member = make_member()
    session = make_session()

    assert user.call("DELETE", f"{TRAINING}/{session['id']}").status_code == 200
    assert members_of(user) == [member]


@pytest.mark.parametrize(
    "path, message, members_left, sessions_left",
    [
        (f"{TEAM}/clear-all", "Equipo actual limpiado exitosamente", 0, 1),
        (f"{TRAINING}/clear-all", "Sesiones de training limpiadas exitosamente", 1, 0),
    ],
    ids=["team", "training"],
)
def test_b2_14_clear_all_should_keep_its_scope(
    user, make_member, make_session, path, message, members_left, sessions_left
):
    make_member()
    make_session()

    assert outcome(user.call("DELETE", path)) == (200, {"message": message, "deleted_count": 1})
    assert len(members_of(user)) == members_left
    assert len(sessions_of(user)) == sessions_left


def test_b2_14_saving_a_team_should_clear_members_and_keep_sessions(user, make_member, make_session):
    make_member()
    session = make_session()
    body = {"team_name": "Kanto", "team_members": [payload({"position": 1, "evs": SAVED_EVS})]}

    response = user.call("POST", "/teams", body)

    assert response.status_code == 201
    assert response.json()["team_members"][0]["evs"] == SAVED_EVS
    assert members_of(user) == []
    assert sessions_of(user) == [session]
