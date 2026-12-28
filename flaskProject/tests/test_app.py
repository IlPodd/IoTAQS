import json
from types import SimpleNamespace

import pytest

import app as server
from utils.utils import air_quality_index

BARRIER_TOPIC = "IoTAQStation/Zones/Parchetto/Barriers/Barrier_001"


def receive(broker, topic, message):
    payload = message if isinstance(message, bytes) else json.dumps(message).encode()
    server.on_message(broker, None, SimpleNamespace(topic=topic, payload=payload))


def measure(broker, zone, **values):
    message = {"type": "measurement", "Latitude": 39.2, "Longitude": 9.1, "Zone": zone,
               "Temperature": 20.5, "Humidity": 40, "AQM": 420.0, **values}
    receive(broker, f"IoTAQStation/Zones/{zone}/Devices/ID_01", message)


def barrier_says(broker, action, **extra):
    receive(broker, BARRIER_TOPIC, {"type": "status", "data": action, **extra})


def test_index_is_100_at_1000_ppm():
    assert air_quality_index(1000) == 100
    assert air_quality_index(420) == 42
    assert air_quality_index(None) is None


@pytest.mark.parametrize("path", ["/", "/Maps", "/History", "/RealTime", "/login"])
def test_pages_open_with_and_without_data(web, broker, path):
    assert web.get(path).status_code == 200
    measure(broker, "Parchetto", AQM=None)
    assert web.get(path).status_code == 200


def test_zones_format_expected_by_firmware(web):
    assert web.get("/GetZones").json[0] == [39.228272, 9.109862, 0.00044, "Parchetto"]


@pytest.mark.parametrize("payload", [b"not json", b"[1]", b"\xff", b'{"type": "status"}', b'{"type": "measurement"}'])
def test_bad_messages_are_ignored(db, broker, payload):
    receive(broker, "IoTAQStation/x", payload)
    assert db["Zone"].count_documents({}) == db["barriers"].count_documents({}) == 0


def test_measurement_is_stored_and_acknowledged(db, broker):
    measure(broker, "Parchetto", Temperature=float("nan"))
    assert db["Zone"].find_one()["sensors"] == {"Temperature": None, "Humidity": 40, "AQM": 420.0}
    assert broker.published == [("IoTAQStation/Zones/Parchetto/Devices/ID_01", "RESPONSE: DATA STORED")]


def test_out_of_zone_only_in_history(admin, broker):
    measure(broker, "out")
    measure(broker, "Parchetto")
    assert [z["zone"] for z in admin.get("/RealTime/download").json] == ["Parchetto"]
    assert b"<td>out</td>" in admin.get("/History").data
    assert b"<td>out</td>" not in admin.get("/control_panel").data


def test_real_time_keeps_only_the_latest_measurement(web, broker):
    measure(broker, "Parchetto", AQM=400)
    measure(broker, "Parchetto", AQM=900)
    assert [z["aqm_index"] for z in web.get("/RealTime/download").json] == [90]


@pytest.mark.parametrize("field", ["CO2", "AQM"])
def test_sort_puts_missing_values_last(web, broker, field):
    for zone, value in [("A", 900), ("B", None), ("C", 0), ("D", 500)]:
        measure(broker, zone, AQM=value)

    def order(direction):
        response = web.get(f"/RealTime?sort_field={field}&sort_order={direction}",
                           headers={"X-Requested-With": "XMLHttpRequest"})
        return "".join(z["zone"] for z in response.json["zones"])

    assert order(1) == "CDAB"
    assert order(-1) == "ADCB"
    assert web.get("/RealTime?sort_order=abc&sort_field=abc").status_code == 200


def test_history_download_has_the_time(web, broker):
    measure(broker, "Parchetto")
    assert web.get("/History/download").json[0]["time"].startswith("20")


def test_barrier_registers_itself(db, broker):
    barrier_says(broker, "open")
    barrier = db["barriers"].find_one()
    assert (barrier["barrier_id"], barrier["zone"], barrier["status"]) == ("Barrier_001", "Parchetto", True)


def test_barrier_command_and_confirmation(admin, broker):
    barrier_says(broker, "open")
    response = admin.post("/control_barrier", json={"barrier_id": "Barrier_001", "action": "close"})
    request_id = response.json["request_id"]
    topic, payload = broker.published[-1]
    command = json.loads(payload)
    assert topic == BARRIER_TOPIC
    assert (command["id"], command["type"], command["data"], command["id_request"]) == (
        "Server", "command", "close", request_id)

    def state():
        return admin.get(f"/check_barrier_status?request_id={request_id}").json["status"]

    assert state() == "pending"
    barrier_says(broker, "open", id_req=request_id)  # not what was asked
    assert state() == "pending"
    barrier_says(broker, "close", id_req=request_id)
    assert state() == "completed"


def test_command_errors(admin, broker):
    def send(**body):
        return admin.post("/control_barrier", json=body).status_code

    assert send(barrier_id="Barrier_001", action="open") == 404
    barrier_says(broker, "open")
    assert send(barrier_id="Barrier_001", action="explode") == 400
    assert send(action="open") == 400
    broker.connected = False
    assert send(barrier_id="Barrier_001", action="open") == 503
    assert broker.published == []


def test_login_is_required(web, broker):
    barrier_says(broker, "open")
    assert web.get("/control_panel").location == "/login"
    assert web.post("/control_barrier", json={"barrier_id": "Barrier_001", "action": "close"}).status_code == 401
    assert web.get("/check_barrier_status").status_code == 401
    assert web.post("/notify", json={}).status_code == 401
    assert broker.published == []


def test_login_and_logout(web):
    assert b"Invalid" in web.post("/login", data={"username": "admin", "password": "x"}).data
    web.post("/login", data={"username": "admin", "password": "test-password"})
    assert web.get("/control_panel").status_code == 200
    web.post("/logout")
    assert web.get("/control_panel").status_code == 302


def test_unset_password_never_logs_in(web, monkeypatch):
    monkeypatch.setitem(server.app.config, "ADMIN_PASSWORD", "")
    web.post("/login", data={"username": "admin", "password": ""})
    assert web.get("/control_panel").status_code == 302
