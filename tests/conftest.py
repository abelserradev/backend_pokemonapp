import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# Variables antes de importar app/database: el engine se crea en import-time
os.environ.setdefault("SECRET_KEY", "test-secret-key-pytest-only-32chars-min")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_pokemon_pytest.db")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.pop("DOCKER_CONTAINER", None)
os.environ.pop("PORT", None)

from app.main import app  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models.database import (  # noqa: E402
    PokemonTeam,
    PokemonTeamMember,
    TrainingSession,
    User,
    UserPokemon,
)
from app.service.auth import create_access_token  # noqa: E402
from app.utils.schema_compat import ensure_holo_presentation_columns  # noqa: E402


@pytest.fixture(scope="session")
def client() -> TestClient:
    # create_all does not ALTER existing SQLite tables; add nullable holo columns for tests
    ensure_holo_presentation_columns(engine)
    with TestClient(app) as test_client:
        yield test_client



@pytest.fixture
def unique_email() -> str:
    return f"test_{uuid.uuid4().hex[:12]}@example.com"


API_PREFIX = "/api/pokemon"
STATS = ("hp", "attack", "defense", "special-attack", "special-defense", "speed")
MOVE_SLOTS = ("move_1", "move_2", "move_3", "move_4")
INITIAL_MOVES = dict(zip(MOVE_SLOTS, ("thunderbolt", "quick-attack", "iron-tail", "agility")))
MAX_EV_POINTS = 510
MISSING_ID = 999_999
POKEMON_ID = 25
OTHER_POKEMON_ID = 6
POKEMON_NAME = "pikachu"
SPRITE_URL = "https://example.com/sprites/25.png"
ARTWORK_URL = "https://example.com/artwork/25.png"
STALE_TIMESTAMP = datetime(2020, 1, 1)
INVALID_CREDENTIALS = "No se pudieron validar las credenciales"
INTERNAL_ERROR = (500, {"detail": "Error interno del servidor"})
POKEMON_NOT_FOUND = (404, {"detail": "Pokémon no encontrado"})
STRING_TYPE_ERROR = ("string_type", "Input should be a valid string")
INT_PARSING_ERROR = (
    "int_parsing",
    "Input should be a valid integer, unable to parse string as an integer",
)
# A plain ValueError must not be mistaken for a domain error (NotFoundError subclasses it).
COMMIT_ERRORS = [
    pytest.param(SQLAlchemyError, id="database-error"),
    pytest.param(ValueError, id="unexpected-value-error"),
]

Row = dict[str, object]


def build_stats(default: int = 0, **overrides: int) -> dict[str, int]:
    return {**dict.fromkeys(STATS, default), **overrides}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def outcome(response: httpx.Response) -> tuple[int, object]:
    return response.status_code, response.json()


def validation_errors(response: httpx.Response) -> tuple[int, list[tuple[object, ...]]]:
    """Reduce a 422 response to the fields fixed by the contract."""
    detail = response.json().get("detail")
    if not isinstance(detail, list):
        return response.status_code, []
    return response.status_code, [(e["loc"], e["type"], e["msg"]) for e in detail]


def invalid(loc: list[str], error: tuple[str, str]) -> tuple[int, list[tuple[object, ...]]]:
    return 422, [(loc, *error)]


def too_long(limit: int) -> tuple[str, str]:
    return "string_too_long", f"String should have at most {limit} characters"


def read_rows(model: type[Base], **filters: object) -> list[Row]:
    """Snapshot committed rows through a fresh session, immune to stale ORM identity."""
    table = model.__table__
    query = select(table).filter_by(**filters).order_by(table.c.id)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query).mappings()]


def read_row(model: type[Base], row_id: object) -> Row:
    (row,) = read_rows(model, id=row_id)
    return row


def read_all_state() -> dict[str, list[Row]]:
    models = (UserPokemon, TrainingSession, PokemonTeam, PokemonTeamMember)
    return {model.__tablename__: read_rows(model) for model in models}


def find_by_id(items: list[Row], item_id: object) -> Row:
    (item,) = [item for item in items if item["id"] == item_id]
    return item


@dataclass(frozen=True)
class ApiUser:
    id: int
    email: str
    headers: dict[str, str]
    client: TestClient = field(repr=False)

    def call(self, method: str, path: str, body: object = None) -> httpx.Response:
        return self.client.request(method, API_PREFIX + path, json=body, headers=self.headers)

    def fetch(self, path: str) -> object:
        response = self.call("GET", path)
        assert response.status_code == 200, response.text
        return response.json()


def _insert(db: Session, instance: Base) -> Row:
    db.add(instance)
    db.commit()
    return read_row(type(instance), instance.id)


def _create_user(db: Session, client: TestClient) -> ApiUser:
    # Tokens are minted directly to skip bcrypt on every test.
    email = f"user_{uuid.uuid4().hex[:12]}@example.com"
    user = _insert(db, User(email=email, hashed_password="not-used-for-login"))
    return ApiUser(user["id"], email, bearer(create_access_token({"sub": email})), client)


POKEMON_DEFAULTS = {
    "pokemon_id": POKEMON_ID,
    "pokemon_name": POKEMON_NAME,
    "pokemon_sprite": SPRITE_URL,
    "pokemon_types": ["electric"],
}
MEMBER_DEFAULTS = {
    **POKEMON_DEFAULTS,
    "pokemon_artwork": ARTWORK_URL,
    "selected_ability": "static",
    "nickname": "Sparky",
    "level": 50,
}


@pytest.fixture
def db_session() -> Iterator[Session]:
    """Direct session for arranging states the API cannot create."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        yield session


@pytest.fixture
def user(db_session: Session, client: TestClient) -> ApiUser:
    return _create_user(db_session, client)


@pytest.fixture
def other_user(db_session: Session, client: TestClient) -> ApiUser:
    return _create_user(db_session, client)


@pytest.fixture
def make_member(db_session: Session, user: ApiUser) -> Callable[..., Row]:
    """Insert an active team member; allows duplicates and legacy values."""

    def factory(owner: ApiUser = user, **overrides: object) -> Row:
        return _insert(db_session, UserPokemon(user_id=owner.id, **{**MEMBER_DEFAULTS, **overrides}))

    return factory


@pytest.fixture
def make_session(db_session: Session, user: ApiUser) -> Callable[..., Row]:
    """Insert a trained session; without a matching member it is an orphan."""

    def factory(owner: ApiUser = user, is_completed: bool = False, **overrides: object) -> Row:
        evs = build_stats(85) if is_completed else build_stats(10, hp=100)
        total = sum(evs.values())
        columns = {
            **POKEMON_DEFAULTS,
            "base_stats": build_stats(40),
            "current_evs": evs,
            "max_evs": build_stats(252),
            "total_ev_points": total,
            "max_ev_points": MAX_EV_POINTS,
            "remaining_points": MAX_EV_POINTS - total,
            "is_completed": is_completed,
            "completed_at": STALE_TIMESTAMP if is_completed else None,
            **overrides,
        }
        return _insert(db_session, TrainingSession(user_id=owner.id, **columns))

    return factory


@pytest.fixture
def make_saved_team(db_session: Session, user: ApiUser) -> Callable[..., Row]:
    """Insert a saved team; each item of `members` overrides one member's defaults."""

    def factory(owner: ApiUser = user, members: tuple[Row, ...] | list[Row] = ({},)) -> Row:
        team = PokemonTeam(
            user_id=owner.id,
            team_name="Kanto",
            updated_at=STALE_TIMESTAMP,
            team_members=[
                PokemonTeamMember(**{
                    **MEMBER_DEFAULTS,
                    "position": position,
                    "held_item": "light-ball",
                    "nature": "timid",
                    "evs": build_stats(hp=4, speed=252),
                    "ivs": build_stats(31),
                    **INITIAL_MOVES,
                    **overrides,
                })
                for position, overrides in enumerate(members, start=1)
            ],
        )
        row = _insert(db_session, team)
        return {**row, "members": read_rows(PokemonTeamMember, team_id=row["id"])}

    return factory


@pytest.fixture(params=["missing", "malformed", "expired", "unknown-user"])
def unauthenticated(request: pytest.FixtureRequest, user: ApiUser) -> tuple[dict[str, str], tuple]:
    """Headers without valid credentials and the expected 401 outcome."""
    if request.param == "missing":
        return {}, (401, {"detail": "Not authenticated"})
    tokens = {
        "malformed": "not-a-jwt",
        "expired": create_access_token({"sub": user.email}, timedelta(minutes=-5)),
        "unknown-user": create_access_token({"sub": "ghost@example.com"}),
    }
    return bearer(tokens[request.param]), (401, {"detail": INVALID_CREDENTIALS})


@pytest.fixture
def anonymous_call(client: TestClient) -> Callable[..., httpx.Response]:
    def call(method: str, path: str, headers: dict[str, str], body: object = None) -> httpx.Response:
        return client.request(method, API_PREFIX + path, json=body, headers=headers)

    return call


@pytest.fixture
def lenient_user(user: ApiUser) -> ApiUser:
    """Same user, but unhandled server exceptions come back as 500 responses."""
    return ApiUser(user.id, user.email, user.headers, TestClient(app, raise_server_exceptions=False))


@pytest.fixture
def fail_commit(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[Session]]:
    """Make every commit fail; returns the list of sessions explicitly rolled back."""

    def arm(error: type[Exception] = SQLAlchemyError) -> list[Session]:
        rolled_back: list[Session] = []
        original_rollback = Session.rollback

        def failing_commit(self: Session) -> None:
            # Flush first so a missing rollback would leave real writes behind.
            self.flush()
            raise error("simulated commit failure")

        def spying_rollback(self: Session) -> None:
            rolled_back.append(self)
            original_rollback(self)

        monkeypatch.setattr(Session, "commit", failing_commit)
        monkeypatch.setattr(Session, "rollback", spying_rollback)
        return rolled_back

    return arm


@pytest.fixture
def commit_log(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[dict[str, list[Row]]]]:
    """Record the committed state after each commit to observe transaction boundaries."""

    def arm() -> list[dict[str, list[Row]]]:
        snapshots: list[dict[str, list[Row]]] = []
        original_commit = Session.commit

        def recording_commit(self: Session) -> None:
            original_commit(self)
            snapshots.append(read_all_state())

        monkeypatch.setattr(Session, "commit", recording_commit)
        return snapshots

    return arm
