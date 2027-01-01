from typing import TypeVar

from sqlalchemy.orm import Session

from app.models.database import PokemonTeam, PokemonTeamMember, UserPokemon

MSG_POKEMON_NO_ENCONTRADO = "Pokémon no encontrado"
MSG_EQUIPO_NO_ENCONTRADO = "Equipo no encontrado"
MSG_MIEMBRO_NO_ENCONTRADO = "Miembro del equipo no encontrado"

Resource = TypeVar("Resource", UserPokemon, PokemonTeam, PokemonTeamMember)


class NotFoundError(ValueError):
    """Recurso inexistente o ajeno; ambos casos son indistinguibles para el cliente.

    Hereda de ValueError porque las rutas existentes traducen ese error a 404.
    """


def _require(resource: Resource | None, message: str) -> Resource:
    if resource is None:
        raise NotFoundError(message)
    return resource


def get_owned_user_pokemon(user_id: int, team_pokemon_id: int, db: Session) -> UserPokemon:
    member = db.query(UserPokemon).filter(
        UserPokemon.id == team_pokemon_id,
        UserPokemon.user_id == user_id,
    ).first()
    return _require(member, MSG_POKEMON_NO_ENCONTRADO)


def get_owned_team(user_id: int, team_id: int, db: Session) -> PokemonTeam:
    team = db.query(PokemonTeam).filter(
        PokemonTeam.id == team_id,
        PokemonTeam.user_id == user_id,
    ).first()
    return _require(team, MSG_EQUIPO_NO_ENCONTRADO)


def get_owned_team_member(
    user_id: int, team_id: int, member_id: int, db: Session
) -> tuple[PokemonTeam, PokemonTeamMember]:
    # El equipo se comprueba primero: un equipo ajeno no debe revelar si el miembro existe.
    team = get_owned_team(user_id, team_id, db)
    member = db.query(PokemonTeamMember).filter(
        PokemonTeamMember.id == member_id,
        PokemonTeamMember.team_id == team.id,
    ).first()
    return team, _require(member, MSG_MIEMBRO_NO_ENCONTRADO)
