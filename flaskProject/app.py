import functools
import hmac
import json
import math
import os
import secrets
import uuid
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
from flask import Flask, jsonify, request, render_template, redirect, session, url_for

from parameters.MQTT_parameters import (
    KEEP_ALIVE, MQTT_ALL_TOPIC, MQTT_BROKER, MQTT_ENABLED, MQTT_PORT, barrier_topic
)
from parameters.Zone_JSON import OUT_OF_ZONE, geo_zones
from utils.utils import (
    air_quality_index, barriers_collection, decode_message, handle_barrier_message,
    handle_sensor_message, requests_collection, zone_collection
)

"""-----MQTT----"""


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"MQTT connection: {reason_code}")
    if not reason_code.is_failure:
        client.subscribe(MQTT_ALL_TOPIC)


def on_message(client, userdata, msg):
    message_content = decode_message(msg)

    # The server receives its own responses too
    if message_content is None or message_content.startswith("RESPONSE:"):
        return

    # Anyone can publish on a public broker: a bad message must never stop the client
    try:
        data = json.loads(message_content)
        message_type = data.get('type') if isinstance(data, dict) else None

        if message_type == 'status':
            handle_barrier_message(client, msg, data)
        elif message_type == 'measurement':
            handle_sensor_message(client, msg, data)
        elif message_type != 'command':  # commands are the server's own
            print(f"Unhandled message on {msg.topic}: {message_content!r}")
    except json.JSONDecodeError as e:
        print(f"JSON decode error: {e} in {message_content!r}")
    except Exception as e:
        print(f"Error processing message: {e}")


mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

if MQTT_ENABLED:
    # Runs in its own thread and keeps retrying if the broker is unreachable
    mqtt_client.connect_async(MQTT_BROKER, MQTT_PORT, KEEP_ALIVE)
    mqtt_client.loop_start()

"""-----FLASK----"""

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['ADMIN_USERNAME'] = os.environ.get('ADMIN_USERNAME', 'admin')
app.config['ADMIN_PASSWORD'] = os.environ.get('ADMIN_PASSWORD', '')

if not app.config['ADMIN_PASSWORD']:
    print("WARNING: ADMIN_PASSWORD is not set, nobody can log in to the control panel")


@app.template_filter('na')
def na(value):
    return 'N/A' if value is None else value


def login_required(api=False):
    """Pages redirect to the login form, API endpoints answer 401."""
    def decorator(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            if session.get('logged_in'):
                return view(*args, **kwargs)
            if api:
                return jsonify({'status': 'error', 'message': 'Login required'}), 401
            return redirect(url_for('login'))
        return wrapper
    return decorator


def format_measurement(doc):
    """Database document -> fields shown in the pages and in the downloads."""
    sensors = doc.get('sensors') or {}
    return {
        'zone': doc.get('zone'),
        'time': doc.get('time'),
        'DEVICE_ID': doc.get('DEVICE_ID'),
        'sensors': {key: sensors.get(key) for key in ('AQM', 'Temperature', 'Humidity')},
        'aqm_index': air_quality_index(sensors.get('AQM'))
    }


def latest_measurements():
    """Latest measurement of each zone, with the status of the zone's barriers."""
    pipeline = [
        {'$match': {'zone': {'$nin': [OUT_OF_ZONE, None]}}},
        {'$sort': {'time': -1, '_id': -1}},
        {
            '$group': {
                '_id': '$zone',
                'zone': {'$first': '$zone'},
                'time': {'$first': '$time'},
                'sensors': {'$first': '$sensors'},
                'DEVICE_ID': {'$first': '$DEVICE_ID'}
            }
        },
        {'$sort': {'_id': 1}}
    ]
    zones = [format_measurement(doc) for doc in zone_collection.aggregate(pipeline)]

    # A zone is open if at least one of its barriers is
    zone_open = {}
    for barrier in barriers_collection.find():
        name = barrier.get('zone')
        zone_open[name] = zone_open.get(name, False) or bool(barrier.get('status'))
    for zone in zones:
        zone['status'] = zone_open.get(zone['zone'])  # None: no barrier known
    return zones


"""----HOME PAGE-------"""


@app.route('/home', methods=['GET'])
@app.route('/index', methods=['GET'])
@app.route('/', methods=['GET'])
def home():
    return render_template('home.html')


"""--------ZONES------------"""


@app.route('/GetZones', methods=['GET'])
def send_zones():
    return jsonify(geo_zones)


@app.route('/Maps', methods=['GET'])
def visualize_zones():
    return render_template('Maps.html', zones=geo_zones)


"""----------------HISTORY-------"""

# 'CO2' and 'AQM' are both derived from the same reading
SORT_FIELDS = {
    'zone': 'zone',
    'CO2': 'sensors.AQM',
    'AQM': 'sensors.AQM',
    'time': 'time',
    'Temperature': 'sensors.Temperature',
    'Humidity': 'sensors.Humidity'
}


@app.route('/History', methods=['GET'])
def zone_history():
    limit = request.args.get('limit', default=10, type=int)
    page = request.args.get('page', default=1, type=int)
    sort_field = request.args.get('sort_field', default='zone')
    sort_direction = request.args.get('sort_direction', default='asc')
    if sort_field not in SORT_FIELDS:
        sort_field = 'zone'
    if sort_direction not in ('asc', 'desc'):
        sort_direction = 'asc'

    try:
        limit = max(1, min(limit, 100))
        total_entries = zone_collection.count_documents({})
        total_pages = max(1, math.ceil(total_entries / limit))
        page = max(1, min(page, total_pages))

        # '_id' makes the order total: without it rows with equal values can
        # repeat on, or disappear from, consecutive pages
        order = 1 if sort_direction == 'asc' else -1
        cursor = (zone_collection.find()
                  .sort([(SORT_FIELDS[sort_field], order), ('_id', order)])
                  .skip(limit * (page - 1))
                  .limit(limit))
        zones = [format_measurement(doc) for doc in cursor]
    except Exception as e:
        return database_error(e)

    return render_template(
        'history.html',
        zones=zones,
        limit=limit,
        page=page,
        total_pages=total_pages,
        total_entries=total_entries,
        sort_field=sort_field,
        sort_direction=sort_direction
    )


@app.route('/History/download', methods=['GET'])
def download_zone_history():
    try:
        cursor = zone_collection.find().sort([('time', -1), ('_id', -1)])
        return jsonify([{'_id': str(doc['_id']), **format_measurement(doc)} for doc in cursor])
    except Exception as e:
        return database_error(e, api=True)


"""---------REAL TIME AIR QUALITY-------"""


def sort_zones(zones, field, descending):
    """Sort by a field of the page, always leaving missing values at the end."""
    def value(zone):
        if field in ('zone', 'time', 'status'):
            return zone[field]
        return zone['sensors']['AQM' if field == 'CO2' else field]

    present = [zone for zone in zones if value(zone) is not None]
    missing = [zone for zone in zones if value(zone) is None]
    return sorted(present, key=value, reverse=descending) + missing


@app.route('/RealTime', methods=['GET'])
def real_time():
    sort_field = request.args.get('sort_field', 'zone')
    sort_order = request.args.get('sort_order', default=1, type=int)  # 1 ascending, -1 descending
    if sort_field not in SORT_FIELDS and sort_field != 'status':
        sort_field = 'zone'
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    try:
        zones = sort_zones(latest_measurements(), sort_field, sort_order == -1)
    except Exception as e:
        return database_error(e, api=is_ajax)

    if is_ajax:
        return jsonify({'zones': zones})
    return render_template('real_time_data.html', zones=zones)


@app.route('/RealTime/download', methods=['GET'])
def download_real_time_data():
    try:
        return jsonify(latest_measurements())
    except Exception as e:
        return database_error(e, api=True)


def database_error(error, api=False):
    print(f"Database error: {error}")
    message = "An error occurred while fetching data from the database."
    if api:
        return jsonify({'status': 'error', 'message': message}), 500
    return render_template('error.html', message=message), 500


"""---------CONTROL PANEL-------"""


@app.route('/login', methods=['GET', 'POST'])
def login():
    message = None
    if request.method == 'POST':
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        expected = app.config['ADMIN_PASSWORD']
        # An unset password must not mean that an empty one is accepted
        if (expected
                and hmac.compare_digest(username.encode(), app.config['ADMIN_USERNAME'].encode())
                and hmac.compare_digest(password.encode(), expected.encode())):
            session['logged_in'] = True
            return redirect(url_for('control_panel'))
        message = "Invalid credentials. Please try again."
    return render_template('login.html', message=message)


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('home'))


@app.route('/control_panel', methods=['GET'])
@login_required()
def control_panel():
    try:
        barriers = list(barriers_collection.find().sort('barrier_id', 1))
        return render_template('control_panel.html', barriers=barriers, zones=latest_measurements())
    except Exception as e:
        return database_error(e)


@app.route('/control_barrier', methods=['POST'])
@login_required(api=True)
def control_barrier():
    data = request.get_json()
    barrier_id = data.get('barrier_id') if isinstance(data, dict) else None
    action = data.get('action') if isinstance(data, dict) else None
    if not isinstance(barrier_id, str) or action not in ('open', 'close'):
        return jsonify({'status': 'error', 'message': 'Invalid barrier or action'}), 400

    id_request = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    try:
        barrier = barriers_collection.find_one({'barrier_id': barrier_id})
        if barrier is None:
            return jsonify({'status': 'error', 'message': f'Unknown barrier {barrier_id}'}), 404
        if not mqtt_client.is_connected():
            return jsonify({'status': 'error', 'message': 'MQTT broker not connected'}), 503

        # Recorded before publishing, or a quick answer would find no request
        requests_collection.insert_one({
            'id_request': id_request,
            'barrier_id': barrier_id,
            'type': 'command',
            'data': action,
            'time': now,
            'status': 'pending',
            'outcome': 'pending'
        })
    except Exception as e:
        return database_error(e, api=True)

    mqtt_client.publish(barrier_topic(barrier['zone'], barrier_id), json.dumps({
        'id': 'Server',
        'type': 'command',
        'data': action,
        'time': str(now),
        'id_request': id_request
    }))
    return jsonify({
        'status': 'success',
        'request_id': id_request,
        'message': f"Barrier {barrier_id} control command sent"
    })


@app.route('/check_barrier_status', methods=['GET'])
@login_required(api=True)
def check_barrier_status():
    """'completed' once the barrier has confirmed, 'pending' until then."""
    try:
        result = requests_collection.find_one({'id_request': request.args.get('request_id', '')})
    except Exception as e:
        return database_error(e, api=True)
    if result is None:
        return jsonify({'status': 'error', 'message': 'Unknown request'}), 404
    return jsonify({'status': result['status']})


@app.route('/notify', methods=['POST'])
@login_required(api=True)
def notify():
    print(f"Notification received: {request.get_json()}")  # Mock of the public entity's endpoint
    return jsonify({"status": "success", "message": "Notification received"}), 200


if __name__ == '__main__':
    # The reloader would start a second process, and with it a second MQTT
    # client that stores every measurement twice
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', use_reloader=False)
