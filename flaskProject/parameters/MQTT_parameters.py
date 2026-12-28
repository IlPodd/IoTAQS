import os

# MQTT Settings
KEEP_ALIVE = 60  # seconds

MQTT_ENABLED = os.environ.get("MQTT_ENABLED", "1") != "0"
MQTT_BROKER = os.environ.get("MQTT_BROKER", "test.mosquitto.org")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))

# Topics:
#   IoTAQStation/Zones/{zone}/Devices/{device_id}    measurements
#   IoTAQStation/Zones/{zone}/Barriers/{barrier_id}  commands and statuses
MQTT_TOPIC_BASE = 'IoTAQStation'
MQTT_ALL_TOPIC = MQTT_TOPIC_BASE + '/#'


def barrier_topic(zone, barrier_id):
    return f"{MQTT_TOPIC_BASE}/Zones/{zone}/Barriers/{barrier_id}"
