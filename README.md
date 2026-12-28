# Air QualIoT Station

**An IoT system that measures air quality around a campus, shows it zone by zone on a website, and lets an operator close a zone when the air gets bad.**

A portable device measures CO₂, temperature and humidity while GPS tells it which zone it is in. The readings travel over MQTT to a web app, where anyone can see the latest values and their history. When CO₂ in a zone passes the limit, the operator is warned and can close that zone's barrier from the browser.

![Real-time page with the zone that has the worst air and the cards of all zones](docs/real_time.png)

*Screenshots show sample data.*

## What it does

- **Locates each reading.** The device downloads the list of zones and uses GPS to work out which one it is in.
- **Shows the air quality live.** Each zone has its latest CO₂, index, temperature and humidity, in green, yellow or red. The page updates by itself.
- **Keeps the history.** Every reading is stored. Charts show how each zone changed over time, and all the data can be downloaded as JSON.
- **Draws the zones on a map.** They are the same zones the device uses, colored by their latest reading.
- **Controls the barriers remotely.** After logging in, the operator opens and closes them, and the page updates only when the barrier confirms.
- **Warns about bad air.** If a zone is over the limit and its barrier is still open, the control panel shows a warning with a button to close it. The barrier never moves by itself: the bad air could come from a fire, and rescuers must be able to pass.
- **Opens in an emergency.** A button on each barrier opens it at once, even without WiFi or server. The control panel shows it, and for a minute the barrier refuses to close.

![Control panel with the warning, the barriers and the air quality of each zone](docs/control_panel.png)

After someone presses the emergency button of a barrier, the operator is asked to check that the rescuers have passed:

![Control panel after the emergency button of a barrier was pressed](docs/emergency_button.png)

![History page with one chart per zone](docs/history.png)

## How it works

```mermaid
flowchart LR
    S["Arduino<br>DHT11, MQ135, GPS"] -- serial --> C["NodeMCU<br>sensor device"]
    C -- measurements --> M(["MQTT broker"])
    M -- measurements --> W["Flask web app"]
    W -- commands --> M
    M -- commands --> B["NodeMCU<br>barrier and servo"]
    B -- status --> M
    M -- status --> W
    W <--> D[("MongoDB")]
    W <--> U["Browser"]
```

| Folder | Runs on | Purpose |
| --- | --- | --- |
| [`AQS_sensors_final_exam`](AQS_sensors_final_exam) | Arduino | Reads the sensors and the GPS |
| [`AQS_Com_FIN_Exam`](AQS_Com_FIN_Exam) | NodeMCU | Finds the current zone and publishes the readings |
| [`Barriers_exam`](Barriers_exam) | NodeMCU | Moves the barrier and reports its status |
| [`flaskProject`](flaskProject) | Server | Website, database and barrier commands |
| [`broker`](broker) | Server | Configuration of a private MQTT broker |

### Air quality index

The index is the CO₂ reading as a percentage of 1000 ppm, so 420 ppm gives 42. It is green below 80, yellow from 80 and red above 100, when the control panel suggests closing the barrier. The values are `CO2_LIMIT_PPM` and `NEAR_LIMIT_INDEX` in [`utils.py`](flaskProject/utils/utils.py).

## Get started

**[readme.txt](readme.txt) is the step-by-step guide**: what you need, wiring, configuration, upload order and final checks.

To look at the website without any hardware, start MongoDB and run this from `flaskProject`:

```bash
pip install -r requirements.txt
ADMIN_PASSWORD=choose-a-password python app.py
```

Then open http://localhost:5000. The control panel user is `admin`.

> [!WARNING]
> By default the project uses `test.mosquitto.org`, a public MQTT broker: anyone can read the measurements, send false ones and move the barriers. Use it only for demos. For real use, follow [Security](#security).

## Security

- **Use your own MQTT broker.** [`broker`](broker) has a ready configuration for [Mosquitto](https://mosquitto.org): every device has its own password and can only use its own topic. Step 3 of [readme.txt](readme.txt) explains how to start it.
- **Use TLS outside your local network.** Without it, passwords travel in clear. It is supported between the broker, the server and both NodeMCU sketches.
- **Publish the website over HTTPS.** Run it with `waitress-serve`, behind a proxy such as Caddy or nginx, and set `BEHIND_HTTPS_PROXY=1`:

  ```bash
  waitress-serve --listen=127.0.0.1:8080 --no-clear-untrusted-proxy-headers app:app
  ```

- **Keep MongoDB private.** Do not open its port to the internet.

The readings are public on purpose, on the pages and as JSON: `/GetZones`, `/RealTime/download` and `/History/download` need no login. The control panel and every barrier command do. After 5 wrong passwords an address waits 5 minutes, and a login lasts 8 hours.

Only the zones and barriers listed in [`Zone_JSON.py`](flaskProject/parameters/Zone_JSON.py) are accepted.

## Reference

<details>
<summary>Server settings</summary>

Set them as environment variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | none | Control panel password. Without it nobody can log in |
| `ADMIN_USERNAME` | `admin` | Control panel user |
| `SECRET_KEY` | random | Signs the login sessions. Set it to keep them across restarts |
| `MONGO_URI` | `mongodb://localhost:27017` | Database address |
| `MONGO_DB` | `SmartStation` | Database name |
| `MQTT_BROKER` | `test.mosquitto.org` | Broker. The sketches must use the same one |
| `MQTT_PORT` | `1883`, with TLS `8883` | Broker port |
| `MQTT_USERNAME`, `MQTT_PASSWORD` | none | Login on the broker |
| `MQTT_TLS` | `0` | `1` encrypts the connection to the broker |
| `MQTT_CA_FILE` | system's | Certificate of the authority that signed the broker's one |
| `BEHIND_HTTPS_PROXY` | `0` | `1` if a proxy publishes the site over HTTPS. Never set it otherwise |
| `MQTT_ENABLED` | `1` | `0` runs the website without MQTT |

`/History/download` accepts `zone` and `period` (`day`, `week`, `month`, `all`). It returns the latest 20,000 readings; `page=2` returns the ones before.

Run a single server process: each one has its own MQTT client and would store every measurement again.

</details>

<details>
<summary>Tests</summary>

They need neither MongoDB nor a broker. From `flaskProject`:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

</details>
