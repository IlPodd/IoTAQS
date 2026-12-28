#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <ESP8266HTTPClient.h>
#include <SoftwareSerial.h>
#include "secrets.h" // Passwords and certificates, see secrets.example.h

// ---------------------- Configuration ----------------------

// MQTT Configuration
// The default is a public broker, where anyone can send false measurements.
// Use the address of your own broker. If it is across the internet, also set
// MQTT_TLS to 1 and the port to 8883.
#define MQTT_TLS 0
const char* MQTT_SERVER = "test.mosquitto.org";
const int MQTT_PORT = 1883;
const String MQTT_TOPIC_BASE = "IoTAQStation";

// Device Identification
const String DEVICE_ID = "ID_01";

// Map Source URL
// const String MAP_SOURCE = "http://192.168.1.145:8080/GetZones";  // Local
const String MAP_SOURCE = "http://ilpodd2.pythonanywhere.com/GetZones"; // Online

// Maximum number of zones
#define N 10

// Timing, in milliseconds
const unsigned long READING_INTERVAL = 5000;
const unsigned long ARDUINO_TIMEOUT = 10000;
const unsigned long RETRY_DELAY = 5000;

// ---------------------- Struct Definition ----------------------

typedef struct {
    double x_c;  // Center latitude
    double y_c;  // Center longitude
    double side; // Half width, in degrees
    String name;
} Zona;

// ---------------------- Global Variables ----------------------

SoftwareSerial Serial_Arduino(D6, D5); // RX, TX
#if MQTT_TLS
BearSSL::WiFiClientSecure espClient;
#else
WiFiClient espClient;
#endif
PubSubClient client(espClient);

const String OUT_OF_ZONE = "out";
String actual_zone = OUT_OF_ZONE;
Zona zone[N];
int zone_length = 0;

// ---------------------- WiFi ----------------------

void HandleWifi() {
    if (WiFi.status() == WL_CONNECTED) return;

    Serial.print("Connecting to ");
    Serial.print(SSID_WIFI);
    WiFi.begin(SSID_WIFI, PASSWORD_WIFI);
    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print(".");
    }
    Serial.println();
    Serial.print("WiFi connected, IP address: ");
    Serial.println(WiFi.localIP());
}

// Certificates have an expiry date, so checking them needs the current time
void HandleClock() {
    if (time(nullptr) > 1700000000) return;

    Serial.print("Waiting for the time");
    configTime(0, 0, "pool.ntp.org");
    while (time(nullptr) <= 1700000000) {
        delay(500);
        Serial.print(".");
    }
    Serial.println();
}

// ---------------------- TLS ----------------------

// Built at the first use, so it takes no memory without TLS
BearSSL::X509List* TrustedCerts() {
    static BearSSL::X509List certs(TRUSTED_CERTS);
    return &certs;
}

// ---------------------- Zones ----------------------

// Download the zones from the server. Returns false if there is no valid map.
bool LoadMap() {
    Serial.println("Map requesting....");
    std::unique_ptr<WiFiClient> map_client;
    if (MAP_SOURCE.startsWith("https:")) {
        HandleClock();
        BearSSL::WiFiClientSecure* secure_client = new BearSSL::WiFiClientSecure();
        secure_client->setTrustAnchors(TrustedCerts());
        map_client.reset(secure_client);
    } else {
        map_client.reset(new WiFiClient());
    }
    HTTPClient http;
    http.begin(*map_client, MAP_SOURCE);
    int http_code = http.GET();
    if (http_code != HTTP_CODE_OK) {
        Serial.println("ERROR: map request failed, code " + String(http_code));
        http.end();
        return false;
    }
    String payload = http.getString();
    http.end();
    Serial.println(payload);

    DynamicJsonDocument doc(2000); // Not on the stack: it holds only 4 KB
    DeserializationError error = deserializeJson(doc, payload);
    if (error || doc.size() == 0) {
        Serial.println("ERROR: invalid map: " + String(error.c_str()));
        return false;
    }

    zone_length = doc.size();
    if (zone_length > N) {
        Serial.println("WARNING: too many zones, only the first " + String(N) + " are used");
        zone_length = N;
    }
    for (int i = 0; i < zone_length; i++) {
        zone[i].x_c = doc[i][0].as<double>();
        zone[i].y_c = doc[i][1].as<double>();
        zone[i].side = doc[i][2].as<double>();
        zone[i].name = doc[i][3].as<String>();
    }
    Serial.println("Zones loaded: " + String(zone_length));
    return true;
}

String CheckZone(double latitude, double longitude) {
    for (int i = 0; i < zone_length; i++) {
        if (fabs(latitude - zone[i].x_c) <= zone[i].side &&
            fabs(longitude - zone[i].y_c) <= zone[i].side) {
            return zone[i].name;
        }
    }
    return OUT_OF_ZONE;
}

// ---------------------- MQTT ----------------------

String DeviceTopic(const String& zone_name) {
    return MQTT_TOPIC_BASE + "/Zones/" + zone_name + "/Devices/" + DEVICE_ID;
}

void OnMqttReceived(char* topic, byte* payload, unsigned int length) {
    Serial.print("Received on ");
    Serial.print(topic);
    Serial.print(": ");
    Serial.write(payload, length);
    Serial.println();
}

void HandleMqtt() {
    if (!client.connected()) {
        // The client id must be unique on the whole broker, or the two
        // clients that share it keep disconnecting each other
        String client_id = DEVICE_ID + "_" + String(ESP.getChipId(), HEX);
        // The user name on the broker is DEVICE_ID
        bool login = strlen(MQTT_PASSWORD) > 0;
        if (!client.connect(client_id.c_str(), login ? DEVICE_ID.c_str() : nullptr, login ? MQTT_PASSWORD : nullptr)) {
            Serial.println("MQTT not connected, state " + String(client.state()));
            return;
        }
        Serial.println("MQTT connected");
        // The broker forgets the subscription at every disconnection
        if (actual_zone != OUT_OF_ZONE) {
            client.subscribe(DeviceTopic(actual_zone).c_str());
        }
    }
    client.loop();
}

// Follow the device: receive the server's responses on the current zone's topic
void ChangeZone(const String& new_zone) {
    if (new_zone == actual_zone) return;

    if (actual_zone != OUT_OF_ZONE) client.unsubscribe(DeviceTopic(actual_zone).c_str());
    if (new_zone != OUT_OF_ZONE) client.subscribe(DeviceTopic(new_zone).c_str());
    actual_zone = new_zone;
}

// ---------------------- Arduino ----------------------

String ReadLine() {
    String line = Serial_Arduino.readStringUntil('\n');
    line.trim();
    return line;
}

// Send a command and read its answer: <start>, count lines, <end>
bool RequestData(const char* command, String lines[], int count) {
    // Discard what is left of an answer that arrived too late
    while (Serial_Arduino.available()) Serial_Arduino.read();
    Serial_Arduino.println(command);

    unsigned long start_time = millis();
    while (millis() - start_time < ARDUINO_TIMEOUT) {
        if (Serial_Arduino.available() && ReadLine() == "<start>") {
            for (int i = 0; i < count; i++) lines[i] = ReadLine();
            if (ReadLine() == "<end>") return true;
            Serial.println("ERROR: incomplete answer to '" + String(command) + "'");
            return false;
        }
        client.loop(); // Keep the MQTT connection alive while waiting
        delay(10);
    }
    Serial.println("ERROR: no answer to '" + String(command) + "'");
    return false;
}

// Read the number in "label:number". Returns false for "err", "N/A" or a
// corrupted line, which toDouble() would silently turn into 0.
bool ParseValue(const String& line, const char* label, double& value) {
    if (!line.startsWith(label)) return false;
    String text = line.substring(strlen(label));
    char* end;
    value = strtod(text.c_str(), &end);
    return end != text.c_str() && *end == '\0' && isfinite(value);
}

// A failed sensor is sent as null, not as 0
void SetReading(JsonDocument& doc, const char* key, const String& line, const char* label) {
    double value;
    if (ParseValue(line, label, value)) {
        doc[key] = value;
    } else {
        doc[key] = nullptr;
        Serial.println("ERROR: no valid value in '" + line + "'");
    }
}

// ---------------------- Setup and Loop ----------------------

void setup() {
    Serial.begin(9600);
    Serial_Arduino.begin(9600);

    HandleWifi();
    while (!LoadMap()) {
        delay(RETRY_DELAY);
        HandleWifi();
    }

#if MQTT_TLS
    HandleClock();
    espClient.setTrustAnchors(TrustedCerts());
#endif
    client.setServer(MQTT_SERVER, MQTT_PORT);
    client.setCallback(OnMqttReceived);
    client.setBufferSize(512); // The default 256 bytes barely hold a measurement
    Serial.println("Setup Terminated!");
}

void loop() {
    // Wait for the next reading without leaving MQTT unattended
    unsigned long start_time = millis();
    while (millis() - start_time < READING_INTERVAL) {
        client.loop();
        delay(10);
    }
    HandleWifi();
    HandleMqtt();

    // Position
    String gps_lines[2];
    double latitude, longitude;
    if (!RequestData("gps", gps_lines, 2)) return;
    if (!ParseValue(gps_lines[0], "lat:", latitude) || !ParseValue(gps_lines[1], "lng:", longitude)) {
        Serial.println("No GPS position yet");
        return;
    }

    // Air quality
    String aq_lines[3];
    if (!RequestData("aq", aq_lines, 3)) return;

    HandleMqtt(); // Reconnect if the connection was lost in the meantime
    ChangeZone(CheckZone(latitude, longitude));

    StaticJsonDocument<512> doc;
    doc["type"] = "measurement";
    doc["Latitude"] = latitude;
    doc["Longitude"] = longitude;
    doc["Zone"] = actual_zone;
    SetReading(doc, "Humidity", aq_lines[0], "humidity:");
    SetReading(doc, "Temperature", aq_lines[1], "temperature:");
    SetReading(doc, "AQM", aq_lines[2], "aqm:");

    String message;
    serializeJson(doc, message);
    String topic = DeviceTopic(actual_zone);
    if (client.publish(topic.c_str(), message.c_str())) {
        Serial.println("Published to " + topic + ": " + message);
    } else {
        Serial.println("ERROR: measurement not published");
    }
}
