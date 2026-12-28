import os
import sys

import mongomock
import pymongo
import pytest

# Neither a broker nor a database is needed. Must run before app is imported.
os.environ["MQTT_ENABLED"] = "0"
os.environ["ADMIN_PASSWORD"] = "test-password"
pymongo.MongoClient = mongomock.MongoClient
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as server
from utils import utils


class FakeMqtt:
    """Records what the server publishes."""

    def __init__(self):
        self.connected = True
        self.published = []

    def is_connected(self):
        return self.connected

    def publish(self, topic, payload):
        self.published.append((topic, payload))


@pytest.fixture
def db():
    for name in utils.db.list_collection_names():
        utils.db[name].delete_many({})
    return utils.db


@pytest.fixture
def broker(monkeypatch):
    fake = FakeMqtt()
    monkeypatch.setattr(server, "mqtt_client", fake)
    return fake


@pytest.fixture
def web(db, broker):
    server.login_attempts.clear()
    return server.app.test_client()


@pytest.fixture
def admin(web):
    web.post("/login", data={"username": "admin", "password": "test-password"})
    return web
