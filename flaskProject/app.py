import functools
import hmac
import json
import math
import os
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import paho.mqtt.client as mqtt
from flask import Flask, jsonify, request, render_template, redirect, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from parameters.MQTT_parameters import (
    KEEP_ALIVE, MQTT_ALL_TOPIC, MQTT_BROKER, MQTT_CA_FILE, MQTT_ENABLED, MQTT_PASSWORD, MQTT_PORT,
    MQTT_TLS, MQTT_USERNAME, barrier_topic
)
from parameters.Zone_JSON import ZONE_NAMES, barriers as known_barriers, geo_zones
from utils.utils import (
    CO2_LIMIT_PPM, air_quality_index, air_quality_level, barriers_collection, create_indexes,
    decode_message, handle_barrier_message, handle_sensor_message, requests_collection, zone_collection
)

"""-----MQTT----"""


def on_connect(client, userdata, flags, reason_code, properties):
    print(f"MQTT connection: {reason_code}")
    if not reason_code.is_failure:
        client.subscribe(MQTT_ALL_TOPIC)
        try:
            create_indexes()
        except Exception as e:
            print(f"Database error: {e}")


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
            print(f"Unhandled message on {msg.topic!a}: {message_content!a}")
    except json.JSONDecodeError as e:
        # !a: a character the terminal cannot print would stop the client
        print(f"JSON decode error: {e} in {message_content!a}")
    except Exception as e:
        print(f"Error processing message: {e}")


mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message
if MQTT_USERNAME:
    mqtt_client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
if MQTT_TLS:
    mqtt_client.tls_set(ca_certs=MQTT_CA_FILE)

if MQTT_ENABLED:
    if not MQTT_USERNAME:
        print("WARNING: MQTT_USERNAME is not set. On a broker without passwords anyone can move the barriers")
    # Runs in its own thread and keeps retrying if the broker is unreachable
    mqtt_client.connect_async(MQTT_BROKER, MQTT_PORT, KEEP_ALIVE)
    mqtt_client.loop_start()

"""-----FLASK----"""

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# The site is published over HTTPS by a proxy in front of this server. Only set
# it if that is true: the address of the visitor is then taken from the proxy.
if os.environ.get('BEHIND_HTTPS_PROXY') == '1':
    app.config['SESSION_COOKIE_SECURE'] = True
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

app.config['ADMIN_USERNAME'] = os.environ.get('ADMIN_USERNAME', 'admin')
app.config['ADMIN_PASSWORD'] = os.environ.get('ADMIN_PASSWORD', '')

if not app.config['ADMIN_PASSWORD']:
    print("WARNING: ADMIN_PASSWORD is not set, nobody can log in to the control panel")


@app.template_filter('na')
def na(value):
    return 'N/A' if value is None else value


@app.template_filter('whole')
def whole(value):
    """A reading without decimals: they are noise for these sensors."""
    return 'N/A' if value is None else round(value)


@app.template_filter('when')
def when(time):
    """Stored UTC time, without the date if it is today's."""
    if not isinstance(time, str):
        return 'N/A'
    date, _, clock = time.partition(' ')
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    return f"{clock[:5]} UTC" if date == today else f"{date} {clock[:5]} UTC"


@app.context_processor
def limits():
    return {'co2_limit': CO2_LIMIT_PPM}


SESSION_DURATION = 8 * 3600  # seconds, then the operator logs in again
LOGIN_ATTEMPTS = 5  # wrong passwords allowed to each address in LOGIN_WINDOW
LOGIN_WINDOW = 300  # seconds
login_attempts = {}  # address -> times of its latest attempts
login_lock = threading.Lock()


@app.before_request
def expire_session():
    # Checked here and not only by the browser, which could keep the cookie
    if session.get('logged_in') and time.time() - session.get('login_time', 0) > SESSION_DURATION:
        session.clear()


@app.after_request
def security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    return response


def login_allowed(address):
    """Record an attempt, or return False if the address has made too many."""
    now = time.monotonic()
    with login_lock:
        for known in list(login_attempts):
            login_attempts[known] = [at for at in login_attempts[known] if now - at < LOGIN_WINDOW]
            if not login_attempts[known]:
                del login_attempts[known]
        attempts = login_attempts.setdefault(address, [])
        if len(attempts) >= LOGIN_ATTEMPTS:
            return False
        attempts.append(now)
        return True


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
    index = air_quality_index(sensors.get('AQM'))
    return {
        'zone': doc.get('zone'),
        'time': doc.get('time'),
        'DEVICE_ID': doc.get('DEVICE_ID'),
        'sensors': {key: sensors.get(key) for key in ('AQM', 'Temperature', 'Humidity')},
        'aqm_index': index,
        'level': air_quality_level(index)
    }


def connected_barriers():
    """The known barriers that have connected at least once."""
    found = barriers_collection.find({'barrier_id': {'$in': list(known_barriers)}}).sort('barrier_id', 1)
    # The zone in the database can be older than the one in the parameters
    return [{**barrier, 'zone': known_barriers[barrier['barrier_id']]} for barrier in found]


def latest_measurements():
    """Latest measurement of each zone, with the status of the zone's barriers."""
    # One query for each zone, which the index answers at once: grouping the whole
    # history takes seconds after a few weeks of readings
    latest = [zone_collection.find_one({'zone': name}, sort=[('time', -1), ('_id', -1)])
              for name in sorted(ZONE_NAMES)]
    zones = [format_measurement(doc) for doc in latest if doc]

    # A zone is open if at least one of its barriers is
    zone_open = {}
    for barrier in connected_barriers():
        name = barrier['zone']
        zone_open[name] = zone_open.get(name, False) or bool(barrier.get('status'))
    for zone in zones:
        zone['status'] = zone_open.get(zone['zone'])  # None: no barrier known
    return zones


"""----HOME PAGE-------"""


@app.route('/home', methods=['GET'])
@app.route('/index', methods=['GET'])
@app.route('/', methods=['GET'])
def home():
    try:
        zones = sort_zones(latest_measurements(), 'air')
    except Exception as e:  # the page is still useful without the readings
        print(f"Database error: {e}")
        zones = []
    return render_template('home.html', zones=zones)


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


# Period -> (days shown, length of the time prefix that readings are averaged by).
# Times are text: '2024-11-07 10:4' is ten minutes, '2024-11-07 10' is one hour.
PERIODS = {
    'day': (1, 15),
    'week': (7, 13),
    'month': (30, 10),
    'all': (None, 10)
}


def history_filter(zone, period):
    """MongoDB filter for a zone and a period, which ends at the latest reading."""
    query = {'zone': zone} if zone else {}
    days = PERIODS[period][0]
    latest = zone_collection.find_one({'time': {'$type': 'string'}}, sort=[('time', -1)])
    if days and latest:
        start = datetime.strptime(latest['time'], '%Y-%m-%d %H:%M:%S') - timedelta(days=days)
        query['time'] = {'$gte': start.strftime('%Y-%m-%d %H:%M:%S')}
    return query


def history_chart(query, period):
    """Average index over time, as {zone: [[time, index], ...]}."""
    pipeline = [
        {'$match': {'$and': [query, {'sensors.AQM': {'$ne': None}, 'time': {'$type': 'string'}}]}},
        {
            '$group': {
                '_id': {'zone': '$zone', 'time': {'$substr': ['$time', 0, PERIODS[period][1]]}},
                'co2': {'$avg': '$sensors.AQM'}
            }
        },
        {'$sort': {'_id.time': 1}}
    ]
    # Completes the prefix to a full time
    template = '0000-00-00 00:00:00'
    chart = {}
    for doc in zone_collection.aggregate(pipeline):
        index = air_quality_index(doc['co2'])
        if index is not None:
            time = doc['_id']['time']
            chart.setdefault(str(doc['_id'].get('zone')), []).append([time + template[len(time):], index])
    return dict(sorted(chart.items()))


@app.route('/History', methods=['GET'])
def zone_history():
    limit = request.args.get('limit', default=10, type=int)
    page = request.args.get('page', default=1, type=int)
    zone = request.args.get('zone', default='')
    period = request.args.get('period', default='day')
    sort_field = request.args.get('sort_field', default='time')
    sort_direction = request.args.get('sort_direction', default='desc')
    if period not in PERIODS:
        period = 'day'
    if sort_field not in SORT_FIELDS:
        sort_field = 'time'
    if sort_direction not in ('asc', 'desc'):
        sort_direction = 'desc'

    try:
        query = history_filter(zone, period)
        limit = max(1, min(limit, 100))
        total_entries = zone_collection.count_documents(query)
        total_pages = max(1, math.ceil(total_entries / limit))
        page = max(1, min(page, total_pages))

        # '_id' makes the order total: without it rows with equal values can
        # repeat on, or disappear from, consecutive pages
        order = 1 if sort_direction == 'asc' else -1
        cursor = (zone_collection.find(query)
                  .sort([(SORT_FIELDS[sort_field], order), ('_id', order)])
                  .skip(limit * (page - 1))
                  .limit(limit))
        readings = [format_measurement(doc) for doc in cursor]
        chart = history_chart(query, period)
        zone_names = sorted(name for name in zone_collection.distinct('zone') if name)
    except Exception as e:
        return database_error(e)

    return render_template(
        'history.html',
        readings=readings,
        chart=chart,
        zone_names=zone_names,
        total_pages=total_pages,
        total_entries=total_entries,
        page=page,
        max_download=MAX_DOWNLOAD,
        # What every link of the page must keep
        view={'zone': zone, 'period': period, 'limit': limit,
              'sort_field': sort_field, 'sort_direction': sort_direction}
    )


MAX_DOWNLOAD = 20000  # readings in one file


@app.route('/History/download', methods=['GET'])
def download_zone_history():
    """Newest readings first, MAX_DOWNLOAD at a time: page=2 has the ones before."""
    period = request.args.get('period', default='all')
    if period not in PERIODS:
        period = 'all'
    page = max(1, min(request.args.get('page', default=1, type=int), 10 ** 6))
    try:
        cursor = (zone_collection.find(history_filter(request.args.get('zone', default=''), period))
                  .sort([('time', -1), ('_id', -1)])
                  .skip(MAX_DOWNLOAD * (page - 1))
                  .limit(MAX_DOWNLOAD))
        return jsonify([{'_id': str(doc['_id']), **format_measurement(doc)} for doc in cursor])
    except Exception as e:
        return database_error(e, api=True)


"""---------REAL TIME AIR QUALITY-------"""


# Order of the zones -> (value to sort by, descending)
ZONE_ORDERS = {
    'air': (lambda zone: zone['aqm_index'], True),
    'zone': (lambda zone: zone['zone'].lower(), False),
    'temperature': (lambda zone: zone['sensors']['Temperature'], True),
    'humidity': (lambda zone: zone['sensors']['Humidity'], True),
    'time': (lambda zone: zone['time'], True)
}


def sort_zones(zones, order):
    """Sort the zones, always leaving missing values at the end."""
    value, descending = ZONE_ORDERS[order]
    present = [zone for zone in zones if value(zone) is not None]
    missing = [zone for zone in zones if value(zone) is None]
    return sorted(present, key=value, reverse=descending) + missing


@app.route('/RealTime', methods=['GET'])
def real_time():
    order = request.args.get('sort', 'air')
    if order not in ZONE_ORDERS:
        order = 'air'
    try:
        zones = latest_measurements()
    except Exception as e:
        return database_error(e)

    # The zone shown large: the one asked for, otherwise the one with the worst air
    selected = next((zone for zone in zones if zone['zone'] == request.args.get('zone')), None)
    if selected is None and zones:
        selected = sort_zones(zones, 'air')[0]
    return render_template('real_time_data.html', zones=sort_zones(zones, order), selected=selected, order=order)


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
        if not login_allowed(request.remote_addr):
            message = f"Too many attempts. Try again in {LOGIN_WINDOW // 60} minutes."
            return render_template('login.html', message=message), 429
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        expected = app.config['ADMIN_PASSWORD']
        # An unset password must not mean that an empty one is accepted
        if (expected
                and hmac.compare_digest(username.encode(), app.config['ADMIN_USERNAME'].encode())
                and hmac.compare_digest(password.encode(), expected.encode())):
            with login_lock:
                login_attempts.pop(request.remote_addr, None)
            session.clear()
            session['logged_in'] = True
            session['login_time'] = time.time()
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
        barriers = connected_barriers()
        zones = sort_zones(latest_measurements(), 'air')
    except Exception as e:
        return database_error(e)

    over = [zone for zone in zones if zone['level'] == 'over']
    return render_template(
        'control_panel.html',
        barriers=barriers,
        zones=zones,
        over=over,
        unsafe=[zone for zone in over if zone['status']]  # a barrier is still open
    )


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
        if barrier_id not in known_barriers or not barriers_collection.find_one({'barrier_id': barrier_id}):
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

    mqtt_client.publish(barrier_topic(known_barriers[barrier_id], barrier_id), json.dumps({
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
    """'pending' until the barrier answers, then 'completed', or 'refused' if it did not move."""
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
