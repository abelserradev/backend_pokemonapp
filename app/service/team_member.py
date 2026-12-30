from sqlalchemy.orm import Session

from app.models.database import PokemonTeamMember
from app.models.pokemon import UpdateMovesRequest
from app.service.ownership import get_owned_team_member
from app.service.transactions import transaction
from app.utils.dates import utc_now


def update_member_moves(
    user_id: int, team_id: int, member_id: int, request: UpdateMovesRequest, db: Session
) -> PokemonTeamMember:
    team, member = get_owned_team_member(user_id, team_id, member_id, db)

    # Un hueco omitido se conserva; uno enviado como None se vacía.
    sent_moves = request.model_dump(exclude_unset=True)
    with transaction(db):
        for slot, move in sent_moves.items():
            setattr(member, slot, move)
        team.updated_at = utc_now()

    db.refresh(member)
    return member
