from sqlalchemy.orm import Session

from app.models.database import UserPokemon
from app.models.pokemon import UpdateAbilityRequest
from app.service.ownership import get_owned_user_pokemon
from app.service.transactions import transaction


def update_selected_ability(
    user_id: int, team_pokemon_id: int, request: UpdateAbilityRequest, db: Session
) -> UserPokemon:
    member = get_owned_user_pokemon(user_id, team_pokemon_id, db)
    with transaction(db):
        member.selected_ability = request.selected_ability

    db.refresh(member)
    return member
