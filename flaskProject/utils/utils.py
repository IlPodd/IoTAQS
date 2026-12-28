import math
from datetime import datetime, timezone

from pymongo import MongoClient

from parameters.Database_parameters import db_name, db_uri
from parameters.Zone_JSON import OUT_OF_ZONE, ZONE_NAMES, barriers

# Without a database the pages show an error after 5 seconds, not after 30
db = MongoClient(db_uri, serverSelectionTimeoutMS=5000)[db_name]
barriers_collection = db['barriers']
zone_collection = db['Zone']
requests_collection = db['requests']


def create_indexes():
    """Keep the pages fast as the readings grow. Does nothing if they exist."""
    zone_collection.create_index([('zone', 1), ('time', -1), ('_id', -1)])
    zone_collection.create_index([('time', -1), ('_id', -1)])


# CO2 concentration that corresponds to an air quality index of 100
CO2_LIMIT_PPM = 1000
# Index from which the air is shown as close to the limit
NEAR_LIMIT_INDEX = 80


def air_quality_index(co2_ppm):
    """CO2 reading as a percentage of the limit, or None without a reading."""
    co2_ppm = to_number(co2_ppm)
    if co2_ppm is None:
        return None
    return round(co2_ppm / CO2_LIMIT_PPM * 100, 2)


def air_quality_level(index):
    """'good', 'near' or 'over' the limit, or 'unknown' without a reading."""
    if index is None:
        return 'unknown'
    if index > 100:
        return 'over'
    return 'near' if index >= NEAR_LIMIT_INDEX else 'good'


def to_number(value):
    """Return value if it is a finite number, otherwise None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def decode_message(msg):
    try:
        return msg.payload.decode('utf-8')
    except UnicodeDecodeError as e:
        print(f"Unicode decode error: {e}")
        return None


def parse_topic(topic, kind):
    """Split IoTAQStation/Zones/{zone}/{kind}/{id} into (zone, id)."""
    parts = topic.split('/')
    if len(parts) != 5 or parts[1] != 'Zones' or parts[3] != kind or not parts[2] or not parts[4]:
        return None
    return parts[2], parts[4]


def handle_barrier_message(client, msg, data):
    parsed = parse_topic(msg.topic, 'Barriers')
    action = data.get('data')
    if parsed is None or action not in ('open', 'close'):
        print(f"Unrecognized barrier message on {msg.topic}")
        return
    zone, barrier_id = parsed
    if barriers.get(barrier_id) != zone:
        print(f"Unknown barrier {barrier_id!r} in zone {zone!r}: see parameters/Zone_JSON.py")
        return

    # The barrier also reports its status on its own (at boot and when it
    # reconnects), so a status is valid without a matching request.
    barriers_collection.update_one(
        {'barrier_id': barrier_id},
        {'$set': {
            'status': action == 'open',
            'zone': zone,
            # Its emergency button, until the operator closes it
            'opened_by_button': action == 'open' and data.get('opened_by_button') is True
        }},
        upsert=True
    )
    print(f"Barrier {barrier_id} status updated to {action}")

    id_req = data.get('id_req')
    if isinstance(id_req, str):
        answered = {'id_request': id_req, 'barrier_id': barrier_id}
        now = datetime.now(timezone.utc)
        requests_collection.update_one(
            {**answered, 'data': action},
            {'$set': {'status': 'completed', 'outcome': 'success', 'response_time': now}}
        )
        # The barrier stayed where it was: its emergency button was pressed
        requests_collection.update_one(
            {**answered, 'data': {'$ne': action}},
            {'$set': {'status': 'refused', 'outcome': 'refused', 'response_time': now}}
        )


def handle_sensor_message(client, msg, data):
    parsed = parse_topic(msg.topic, 'Devices')
    if parsed is None:
        print(f"Unrecognized measurement topic: {msg.topic}")
        return
    zone, device_id = parsed
    if zone not in ZONE_NAMES and zone != OUT_OF_ZONE:
        print(f"Unknown zone {zone!r}: see parameters/Zone_JSON.py")
        return

    zone_collection.insert_one({
        'latitude': to_number(data.get('Latitude')),
        'longitude': to_number(data.get('Longitude')),
        'zone': zone,
        'sensors': {
            'Temperature': to_number(data.get('Temperature')),
            'Humidity': to_number(data.get('Humidity')),
            'AQM': to_number(data.get('AQM'))  # CO2 in ppm
        },
        # UTC, as text: the format of the documents already in the database
        'time': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
        'DEVICE_ID': device_id
    })

    # Only reached if the insert did not raise
    client.publish(msg.topic, "RESPONSE: DATA STORED")
