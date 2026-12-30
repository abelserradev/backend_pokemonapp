"""B4: the selected ability of an active team member is persisted."""

import pytest

from app.models.database import UserPokemon
from app.models.pokemon import UserPokemonResponse
from conftest import (
    ARTWORK_URL,
    COMMIT_ERRORS,
    INT_PARSING_ERROR,
    INTERNAL_ERROR,
    MISSING_ID,
    OTHER_POKEMON_ID,
    POKEMON_ID,
    POKEMON_NAME,
    POKEMON_NOT_FOUND,
    SPRITE_URL,
    STRING_TYPE_ERROR,
    find_by_id,
    invalid,
    outcome,
    read_all_state,
    read_row,
    too_long,
    validation_errors,
)

TEAM = "/team"
ABILITY = "selected_ability"
NEW_ABILITY = "lightning-rod"
BODY = {ABILITY: NEW_ABILITY}
MAX_LENGTH = 100
LONGEST = "a" * MAX_LENGTH
LOC = ["body", ABILITY]
TOO_SHORT = ("string_too_short", "String should have at least 1 character")
LEGACY_VALUES = [pytest.param(None, id="null"), pytest.param("", id="empty")]


def ability_path(member_id):
    return f"{TEAM}/{member_id}/ability"


def stored_ability(member):
    return read_row(UserPokemon, member["id"])[ABILITY]


@pytest.fixture
def member(make_member):
    return make_member()


@pytest.fixture
def patch_ability(user, member):
    return lambda body=BODY: user.call("PATCH", ability_path(member["id"]), body)


def test_b4_1_should_return_the_full_updated_member(user, member, patch_ability):
    before = find_by_id(user.fetch(TEAM), member["id"])

    response = patch_ability()

    assert response.status_code == 200
    returned = response.json()
    assert set(returned) == set(UserPokemonResponse.model_fields)
    assert returned == {**before, ABILITY: NEW_ABILITY}
    assert returned["sprites"]["front_default"] == SPRITE_URL
    assert returned["card_presentation"]["artwork_url"] == ARTWORK_URL


def test_b4_2_should_persist_the_new_ability(user, member, patch_ability):
    patch_ability()

    assert find_by_id(user.fetch(TEAM), member["id"])[ABILITY] == NEW_ABILITY
    assert stored_ability(member) == NEW_ABILITY


@pytest.mark.parametrize(
    "sent, expected",
    [
        pytest.param("a", "a", id="min-length"),
        pytest.param(LONGEST, LONGEST, id="max-length"),
        pytest.param("  static ", "static", id="trimmed"),
        pytest.param(f"  {LONGEST}  ", LONGEST, id="length-after-trim"),
        pytest.param("As One (Glastrier) #1", "As One (Glastrier) #1", id="unrestricted-charset"),
    ],
)
def test_b4_3_should_store_the_trimmed_ability(user, make_member, sent, expected):
    member = make_member(selected_ability=NEW_ABILITY)

    response = user.call("PATCH", ability_path(member["id"]), {ABILITY: sent})

    assert response.status_code == 200
    assert response.json()[ABILITY] == expected
    assert stored_ability(member) == expected


@pytest.mark.parametrize(
    "body, error",
    [
        pytest.param({}, ("missing", "Field required"), id="missing"),
        pytest.param({ABILITY: None}, STRING_TYPE_ERROR, id="null"),
        pytest.param({ABILITY: 7}, STRING_TYPE_ERROR, id="integer"),
        pytest.param({ABILITY: [NEW_ABILITY]}, STRING_TYPE_ERROR, id="list"),
        pytest.param({ABILITY: ""}, TOO_SHORT, id="empty"),
        pytest.param({ABILITY: "   "}, TOO_SHORT, id="spaces"),
        pytest.param({ABILITY: LONGEST + "a"}, too_long(MAX_LENGTH), id="too-long"),
    ],
)
def test_b4_4_should_reject_invalid_ability(patch_ability, body, error):
    before = read_all_state()

    response = patch_ability(body)

    assert validation_errors(response) == invalid(LOC, error)
    assert read_all_state() == before


def test_b4_4_should_reject_non_integer_id(user):
    response = user.call("PATCH", ability_path("abc"), BODY)

    assert validation_errors(response) == invalid(["path", "team_pokemon_id"], INT_PARSING_ERROR)


def test_b4_4_should_validate_before_looking_up_the_member(user):
    response = user.call("PATCH", ability_path(MISSING_ID), {ABILITY: ""})

    assert validation_errors(response) == invalid(LOC, TOO_SHORT)


@pytest.mark.parametrize("target", ["missing", "foreign", "species-id"])
def test_b4_5_should_return_404_for_members_the_user_does_not_own(user, other_user, make_member, target):
    """B4.5: the path takes user_pokemon.id, never the PokeAPI species id."""
    species_id = MISSING_ID - 1
    make_member(pokemon_id=species_id)
    foreign = make_member(owner=other_user, pokemon_id=species_id)
    target_id = {"missing": MISSING_ID, "foreign": foreign["id"], "species-id": species_id}[target]
    before = read_all_state()

    response = user.call("PATCH", ability_path(target_id), BODY)

    assert outcome(response) == POKEMON_NOT_FOUND
    assert read_all_state() == before


@pytest.mark.parametrize("body", [BODY, {}], ids=["valid-body", "invalid-body"])
def test_b4_6_should_require_authentication(member, unauthenticated, anonymous_call, body):
    headers, expected = unauthenticated
    before = read_all_state()

    response = anonymous_call("PATCH", ability_path(member["id"]), headers, body)

    assert outcome(response) == expected
    assert read_all_state() == before


def test_b4_7_should_change_only_the_ability(
    other_user, member, make_member, make_session, make_saved_team, patch_ability
):
    make_member(pokemon_id=OTHER_POKEMON_ID)
    make_session()
    make_saved_team()
    expected = read_all_state()
    find_by_id(expected[UserPokemon.__tablename__], member["id"])[ABILITY] = NEW_ABILITY
    extras = {"id": MISSING_ID, "user_id": other_user.id, "pokemon_id": OTHER_POKEMON_ID, "level": 99, "nickname": "X"}

    response = patch_ability({**BODY, **extras})

    assert response.status_code == 200
    assert read_all_state() == expected


def test_b4_8_should_be_idempotent(member, patch_ability):
    first = patch_ability()
    second = patch_ability()

    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json() == first.json()
    assert stored_ability(member) == NEW_ABILITY


@pytest.mark.parametrize("legacy", LEGACY_VALUES)
def test_b4_9_should_update_legacy_rows(user, make_member, legacy):
    member = make_member(selected_ability=legacy)

    response = user.call("PATCH", ability_path(member["id"]), BODY)

    assert response.status_code == 200
    assert response.json()[ABILITY] == NEW_ABILITY
    assert stored_ability(member) == NEW_ABILITY


@pytest.mark.parametrize("error", COMMIT_ERRORS)
def test_b4_10_should_roll_back_when_commit_fails(patch_ability, fail_commit, error):
    before = read_all_state()
    rolled_back = fail_commit(error)

    response = patch_ability()

    assert outcome(response) == INTERNAL_ERROR
    assert rolled_back
    assert read_all_state() == before


@pytest.mark.parametrize("legacy", LEGACY_VALUES)
def test_b4_11_creation_should_still_accept_empty_ability(user, legacy):
    body = {"pokemon_id": POKEMON_ID, "pokemon_name": POKEMON_NAME, ABILITY: legacy}

    response = user.call("POST", TEAM, body)

    assert response.status_code == 200
    assert response.json()[ABILITY] == legacy
    assert user.fetch(TEAM)[0][ABILITY] == legacy
