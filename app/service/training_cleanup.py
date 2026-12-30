"""Limpieza de sesiones de entrenamiento ligadas al equipo activo.

Ninguna función confirma: quien llama agrupa la limpieza con su propio cambio.
"""

from sqlalchemy.orm import Session

from app.models.database import TrainingSession, UserPokemon


def discard_training_sessions(user_id: int, pokemon_id: int, db: Session) -> None:
    # (user_id, pokemon_id) no es único en training_sessions, así que se borran todas.
    db.query(TrainingSession).filter(
        TrainingSession.user_id == user_id,
        TrainingSession.pokemon_id == pokemon_id,
    ).delete()


def discard_training_sessions_if_unused(member: UserPokemon, db: Session) -> None:
    # load_team_for_training admite especies repetidas, que comparten las sesiones.
    # Se excluye al propio miembro porque con autoflush=False su baja aún no es visible.
    other_member = db.query(UserPokemon.id).filter(
        UserPokemon.user_id == member.user_id,
        UserPokemon.pokemon_id == member.pokemon_id,
        UserPokemon.id != member.id,
    ).first()
    if other_member is None:
        discard_training_sessions(member.user_id, member.pokemon_id, db)
