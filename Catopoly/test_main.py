import sys
import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from datetime import datetime, timezone

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from backend.main import app, get_db
from backend import models
from backend.database import Base

SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db

@pytest.fixture(scope="module", autouse=True)
def setup_database():
    Base.metadata.create_all(bind=engine)

    db = TestingSessionLocal()
    for i in range(1, 41):
        db.add(models.cells(name=f"Поле {i}", type="property", purchase_price=100, rent_base=10))
    db.commit()
    db.close()

    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def db_session():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

def calculate_property_rent(rent_base, fish_count):
    multipliers = [1, 5, 15, 40, 70, 100]
    return rent_base * multipliers[fish_count]

def calculate_station_rent(rent_base, station_count):
    return rent_base * (2 ** (station_count - 1))

def test_unit_property_rent():
    assert calculate_property_rent(20, 0) == 20
    assert calculate_property_rent(20, 2) == 300
    assert calculate_property_rent(20, 5) == 2000

def test_unit_station_rent():
    assert calculate_station_rent(25, 1) == 25
    assert calculate_station_rent(25, 3) == 100

def test_integration_db_connection(db_session):
    new_user = models.users(
        username="TestCat",
        email="test@catopoly.com",
        password_hash="secret_hash",
        created_at=datetime.now(timezone.utc)
    )
    db_session.add(new_user)
    db_session.commit()

    user_from_db = db_session.query(models.users).filter(models.users.email == "test@catopoly.com").first()
    assert user_from_db is not None
    assert user_from_db.username == "TestCat"

def test_functional_full_game_cycle(db_session):
    client1 = TestClient(app)
    client2 = TestClient(app)

    client1.post("/register", data={"username": "Игрок1", "email": "p1@mail.com", "password": "123"})
    client2.post("/register", data={"username": "Игрок2", "email": "p2@mail.com", "password": "123"})

    login1 = client1.post("/login", data={"email": "p1@mail.com", "password": "123"}, follow_redirects=False)
    client1.cookies.set("user_id", login1.cookies.get("user_id"))
    user1_id = int(login1.cookies.get("user_id"))

    client1.post("/create_lobby", data={"max_players": 2, "is_private": "false"})

    game = db_session.query(models.games).first()
    game_id = game.id
    assert game.status == "waiting"

    login2 = client2.post("/login", data={"email": "p2@mail.com", "password": "123"}, follow_redirects=False)
    client2.cookies.set("user_id", login2.cookies.get("user_id"))
    client2.get(f"/join_lobby/{game_id}")
    players_count = db_session.query(models.game_player).filter(models.game_player.game_id == game_id).count()
    assert players_count == 2

    client1.get(f"/start_game/{game_id}")
    db_session.refresh(game)
    assert game.status == "playing"

    surrender_res = client2.post(f"/api/surrender/{game_id}")
    assert surrender_res.json() == {"success": True}

    db_session.refresh(game)
    assert game.status == "finished"
    assert game.winner_id == user1_id