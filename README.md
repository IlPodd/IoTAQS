# Air QualIoT Station

An Arduino reads air quality and GPS position, a NodeMCU sends the readings over MQTT, and a Flask web app stores them in MongoDB, shows them per zone and opens or closes the barriers.

| Folder | Runs on | Purpose |
| --- | --- | --- |
| `flaskProject` | Server | Web app and MongoDB database |
| `AQS_sensors_final_exam` | Arduino | Reads DHT11, MQ135 and the GPS module 16E TTL |
| `AQS_Com_FIN_Exam` | NodeMCU | Links the Arduino to the server via MQTT |
| `Barriers_exam` | NodeMCU | Opens and closes the barriers of a zone via MQTT |

## Web app

MongoDB must be running. From `flaskProject`:

```bash
pip install -r requirements.txt
ADMIN_PASSWORD=choose-a-password python app.py
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | none | Control panel password. Without it nobody can log in |
| `ADMIN_USERNAME` | `admin` | Control panel user |
| `SECRET_KEY` | random | Signs the login sessions. Set it to keep them across restarts |
| `MONGO_URI`, `MONGO_DB` | `mongodb://localhost:27017`, `SmartStation` | Database |
| `MQTT_BROKER`, `MQTT_PORT` | `test.mosquitto.org`, `1883` | Broker. The sketches must use the same one |

Run a single server process: each one has its own MQTT client and would store every measurement again.

`test.mosquitto.org` is public: anyone can read the measurements, send false ones and command the barriers. Use a private broker with authentication for anything beyond a demo.

The zones are defined in `flaskProject/parameters/Zone_JSON.py`. A barrier appears in the control panel the first time it connects.

### Tests

They need neither MongoDB nor a broker:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Sketches

Each sketch is in its own folder, as the Arduino IDE requires. For the two NodeMCU sketches copy `secrets.example.h` to `secrets.h` and fill in the WiFi network.

Libraries: ArduinoJson and PubSubClient (NodeMCU); DHT sensor library, AltSoftSerial, TinyGPSPlus and MQ135 (Arduino).

## Air quality index

The index is the CO₂ reading as a percentage of 1000 ppm (`CO2_LIMIT_PPM` in `flaskProject/utils/utils.py`). Above 100 the control panel suggests closing the barrier, and warns if it is still open.
