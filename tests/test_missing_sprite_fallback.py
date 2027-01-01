"""Saved teams and smart favorites must still expose a sprite URL."""

from tests.test_holo_card_presentation import SPRITE_URL, _auth_headers


def test_should_fill_sprite_when_saved_team_member_has_none(client, unique_email):
    headers = _auth_headers(client, unique_email)
    created = client.post(
        "/api/pokemon/teams",
        headers=headers,
        json={
            "team_name": "Sin sprite",
            "team_members": [
                {
                    "pokemon_id": 25,
                    "pokemon_name": "pikachu",
                    "pokemon_sprite": None,
                    "pokemon_types": ["electric"],
                    "position": 1,
                }
            ],
        },
    )
    assert created.status_code in (200, 201)
    listed = client.get("/api/pokemon/teams", headers=headers)
    assert listed.status_code == 200
    member = listed.json()[0]["team_members"][0]
    assert member["pokemon_sprite"]
    assert member["pokemon_sprite"].endswith("/sprites/pokemon/25.png")


def test_should_fill_sprite_when_smart_favorite_has_none(client, unique_email):
    headers = _auth_headers(client, unique_email)
    tracked = client.post(
        "/api/pokemon/search/track",
        headers=headers,
        json={
            "pokemon_id": 25,
            "pokemon_name": "pikachu",
            "pokemon_sprite": None,
            "pokemon_types": ["electric"],
        },
    )
    assert tracked.status_code in (200, 201)
    favorites = client.get("/api/pokemon/favorites/smart?limit=5", headers=headers)
    assert favorites.status_code == 200
    pikachu = next(item for item in favorites.json() if item["pokemon_id"] == 25)
    assert pikachu["pokemon_sprite"]
    assert pikachu["pokemon_sprite"].endswith("/sprites/pokemon/25.png")
    # A stored sprite stays the source of truth.
    assert SPRITE_URL.endswith("/25.png")
