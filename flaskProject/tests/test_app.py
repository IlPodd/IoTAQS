import io
import json
import re
from types import SimpleNamespace

import pytest

import app as server
from utils import utils
from utils.utils import air_quality_index, air_quality_level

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


def test_zones_are_sorted_with_missing_values_last(web, broker):
    for zone, value in [("Biblioteca", 900), ("Parchetto", None), ("Segreteria", 0), ("Sterrato", 500)]:
        measure(broker, zone, AQM=value)

    def order(sort):
        page = web.get(f"/RealTime?sort={sort}").text
        return re.findall(r'class="top"><span>(\w+)</span>', page)

    worst_first = ["Biblioteca", "Sterrato", "Segreteria", "Parchetto"]
    assert order("air") == worst_first
    assert order("zone") == ["Biblioteca", "Parchetto", "Segreteria", "Sterrato"]
    assert order("unknown") == worst_first


def test_real_time_shows_the_worst_zone_or_the_one_asked_for(web, broker):
    measure(broker, "Parchetto", AQM=1240)
    measure(broker, "Biblioteca", AQM=450)
    assert "Parchetto is over the CO₂ limit" in web.get("/RealTime").text
    assert "Biblioteca has good air" in web.get("/RealTime?zone=Biblioteca").text
    assert "Parchetto is over" in web.get("/RealTime?zone=nowhere").text


@pytest.mark.parametrize("ppm, level", [(None, "unknown"), (799, "good"), (800, "near"), (1000, "near"), (1001, "over")])
def test_air_quality_levels(ppm, level):
    assert air_quality_level(air_quality_index(ppm)) == level


def test_warning_only_while_a_barrier_is_open(admin, broker):
    measure(broker, "Parchetto", AQM=1240)
    assert 'id="warning"' not in admin.get("/control_panel").text
    barrier_says(broker, "open")
    assert 'id="warning"' in admin.get("/control_panel").text
    barrier_says(broker, "close")
    assert 'id="warning"' not in admin.get("/control_panel").text


def store(db, zone, time, co2):
    db["Zone"].insert_one({"zone": zone, "time": time, "DEVICE_ID": "ID_01",
                           "sensors": {"AQM": co2, "Temperature": 20, "Humidity": 40}})


def history_chart(page):
    data = re.search(r'id="chart-data">(.*?)</script>', page, re.S)
    return json.loads(data[1])["zones"] if data else {}


def test_history_chart_averages_and_skips_missing_readings(web, db):
    store(db, "A", "2024-11-07 10:41:00", 400)
    store(db, "A", "2024-11-07 10:48:00", 600)
    store(db, "A", "2024-11-07 10:49:00", None)
    store(db, "A", "2024-11-07 11:00:00", 700)
    assert history_chart(web.get("/History").text) == {
        "A": [["2024-11-07 10:40:00", 50], ["2024-11-07 11:00:00", 70]]}


def test_history_filters(web, db):
    store(db, "A", "2024-11-07 10:00:00", 400)
    store(db, "B", "2024-11-07 10:00:00", 400)
    store(db, "A", "2024-10-01 10:00:00", 400)

    def total(query):
        return int(re.search(r"(\d+) readings", web.get("/History?" + query).text)[1])

    assert total("") == 2
    assert total("period=all") == 3
    assert total("period=all&zone=A") == 2
    assert total("zone=nowhere") == 0
    assert total("period=x&sort_field=x&sort_direction=x&limit=x&page=x") == 2


def test_history_links_keep_the_filters(web, db):
    for minute in range(3):
        store(db, "A", f"2024-11-07 10:0{minute}:00", 400)
    page = web.get("/History?zone=A&period=all&limit=1&page=2").text
    links = re.findall(r'href="(/History\?[^"]*)"', page)
    assert len(links) == 10  # six headers, four page buttons
    assert all("zone=A" in link and "period=all" in link and "limit=1" in link for link in links)


def test_history_download_has_the_time(web, broker):
    measure(broker, "Parchetto")
    assert web.get("/History/download").json[0]["time"].startswith("20")


def test_history_download_follows_the_filters_in_pages(web, db, monkeypatch):
    monkeypatch.setattr(server, "MAX_DOWNLOAD", 2)
    for minute in range(3):
        store(db, "A", f"2024-11-07 10:0{minute}:00", 400)
    store(db, "B", "2024-11-07 10:05:00", 400)

    def minutes(query):
        return [doc["time"][15] for doc in web.get("/History/download?" + query).json]

    assert minutes("") == ["5", "2"]
    assert minutes("zone=A") == ["2", "1"]
    assert minutes("zone=A&page=2") == ["0"]
    assert minutes("zone=A&page=3") == []
    assert minutes("period=x&page=x") == ["5", "2"]
    assert "holds the latest 2 of these 4 readings" in web.get("/History").text


def test_unknown_zones_and_barriers_are_ignored(admin, db, broker):
    measure(broker, "Elsewhere")
    for topic in ("Parchetto/Barriers/Barrier_999", "Elsewhere/Barriers/Barrier_001"):
        receive(broker, f"IoTAQStation/Zones/{topic}", {"type": "status", "data": "open"})
    assert db["Zone"].count_documents({}) == db["barriers"].count_documents({}) == 0
    assert broker.published == []


def test_old_unknown_barriers_in_the_database_are_not_shown_nor_moved(admin, db, broker):
    db["barriers"].insert_one({"barrier_id": "Old", "zone": "Parchetto", "status": True})
    assert "Old" not in admin.get("/control_panel").text
    assert admin.post("/control_barrier", json={"barrier_id": "Old", "action": "close"}).status_code == 404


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
    barrier_says(broker, "open")  # not an answer
    assert state() == "pending"
    barrier_says(broker, "open", id_req=request_id)
    assert state() == "refused"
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


def test_login_is_blocked_after_too_many_attempts(web, monkeypatch):
    def attempt(password, address="10.0.0.1"):
        return web.post("/login", data={"username": "admin", "password": password},
                        environ_base={"REMOTE_ADDR": address}).status_code

    now = server.time.monotonic()
    monkeypatch.setattr(server.time, "monotonic", lambda: now)
    assert [attempt("x") for _ in range(6)] == [200] * 5 + [429]
    assert attempt("test-password") == 429  # not even with the right one
    assert attempt("test-password", "10.0.0.2") == 302
    now += server.LOGIN_WINDOW + 1
    assert attempt("test-password") == 302
    assert server.login_attempts == {}


def test_session_expires(admin, monkeypatch):
    now = server.time.time()
    monkeypatch.setattr(server.time, "time", lambda: now + server.SESSION_DURATION - 60)
    assert admin.get("/control_panel").status_code == 200
    monkeypatch.setattr(server.time, "time", lambda: now + server.SESSION_DURATION + 60)
    assert admin.get("/control_panel").status_code == 302


def test_pages_cannot_be_framed(web):
    assert web.get("/").headers["X-Frame-Options"] == "DENY"


def test_unprintable_messages_do_not_stop_the_client(broker, monkeypatch):
    monkeypatch.setattr("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    receive(broker, "IoTAQStation/x", "\u2603".encode())
    receive(broker, "IoTAQStation/x", '{"type": "\u2603"}'.encode())


def test_indexes_can_be_created_again(db):
    utils.create_indexes()
    utils.create_indexes()
    assert len(db["Zone"].index_information()) == 3  # with the one of _id


def test_bad_air_never_moves_a_barrier(admin, broker):
    """It could come from a fire: rescuers must be able to pass."""
    for action in ("open", "close"):
        barrier_says(broker, action)
        for ppm in (5000, 400):
            measure(broker, "Parchetto", AQM=ppm)
            admin.get("/control_panel")
    assert {payload for _, payload in broker.published} == {"RESPONSE: DATA STORED"}


def test_emergency_button_is_shown_until_the_barrier_is_closed(admin, broker):
    measure(broker, "Parchetto", AQM=1240)
    barrier_says(broker, "open", opened_by_button=True)
    page = admin.get("/control_panel").text
    assert "Opened with the emergency button</p>" in page
    assert "check that the rescuers have passed" in page
    assert "is recommended" not in page

    barrier_says(broker, "close")
    barrier_says(broker, "open")
    page = admin.get("/control_panel").text
    assert "emergency button" not in page
    assert "Closing the barrier is recommended" in page


def test_panel_works_with_barriers_stored_by_older_versions(admin, db, broker):
    db["barriers"].insert_one({"barrier_id": "Barrier_001", "zone": "Parchetto", "status": True})
    measure(broker, "Parchetto", AQM=1240)
    assert "Closing the barrier is recommended" in admin.get("/control_panel").text
