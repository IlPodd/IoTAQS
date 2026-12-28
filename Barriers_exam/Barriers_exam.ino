#include <Servo.h>
#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include "secrets.h" // SSID_WIFI and PASSWORD_WIFI, see secrets.example.h

// ---------------------- Configuration ----------------------

const char* MQTT_SERVER = "test.mosquitto.org";
const int MQTT_PORT = 1883;

const String BARRIER_ID = "Barrier_001";
const String ZONE = "Parchetto";
const String BARRIER_TOPIC = "IoTAQStation/Zones/" + ZONE + "/Barriers/" + BARRIER_ID;

const int OPEN_ANGLE = 180;
const int CLOSED_ANGLE = 0;
const int STEP_DELAY = 5; // milliseconds per degree

// ---------------------- Global Variables ----------------------

Servo myServo;
WiFiClient espClient;
PubSubClient client(espClient);

String status = "close";

// Command received and not executed yet. One is enough: client.loop() handles
// at most one message per call and the command is executed right after it.
bool command_pending = false;
String command_action;
String command_id;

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

// ---------------------- MQTT ----------------------

// The barrier receives its own statuses too, since they share the topic:
// only commands from the server are accepted
void OnMqttReceived(char* topic, byte* payload, unsigned int length) {
    StaticJsonDocument<512> doc;
    if (deserializeJson(doc, (const char*)payload, length)) {
        Serial.println("Ignored a message that is not valid JSON");
        return;
    }
    if (doc["id"] != "Server" || doc["type"] != "command") return;

    command_action = doc["data"].as<String>();
    command_id = doc["id_request"].as<String>();
    command_pending = true;
    Serial.println("Received command: " + command_action);
}

// id_req is the request being answered, empty for a spontaneous status
void PublishStatus(const String& id_req) {
    StaticJsonDocument<256> doc;
    doc["type"] = "status";
    doc["data"] = status;
    if (id_req.length() > 0) doc["id_req"] = id_req;

    String message;
    serializeJson(doc, message);
    if (!client.publish(BARRIER_TOPIC.c_str(), message.c_str())) {
        Serial.println("ERROR: status not published");
    }
}

void HandleMqtt() {
    if (!client.connected()) {
        // The client id must be unique on the whole broker, or the two
        // clients that share it keep disconnecting each other
        String client_id = BARRIER_ID + "_" + String(ESP.getChipId(), HEX);
        if (!client.connect(client_id.c_str())) {
            Serial.println("MQTT not connected, state " + String(client.state()));
            delay(2000);
            return;
        }
        Serial.println("MQTT connected");
        // The broker forgets the subscription at every disconnection
        if (!client.subscribe(BARRIER_TOPIC.c_str())) {
            Serial.println("ERROR: subscription failed");
            client.disconnect();
            return;
        }
        PublishStatus("");
    }
    client.loop();
}

// ---------------------- Barrier ----------------------

void MoveBarrier(const String& action) {
    if (action == status) return;

    if (action == "open") {
        for (int angle = CLOSED_ANGLE; angle <= OPEN_ANGLE; angle++) {
            myServo.write(angle);
            delay(STEP_DELAY);
        }
    } else {
        for (int angle = OPEN_ANGLE; angle >= CLOSED_ANGLE; angle--) {
            myServo.write(angle);
            delay(STEP_DELAY);
        }
    }
    status = action;
}

void HandleCommand() {
    if (!command_pending) return;
    command_pending = false;

    if (command_action != "open" && command_action != "close") {
        Serial.println("Ignored unknown command: " + command_action);
        return;
    }
    MoveBarrier(command_action);
    // Always answer, even if the barrier was already in the requested position
    PublishStatus(command_id);
}

// ---------------------- Setup and Loop ----------------------

void setup() {
    Serial.begin(9600);

    // Start from a known position, then open
    myServo.attach(D3);
    myServo.write(CLOSED_ANGLE);
    delay(1000);
    MoveBarrier("open");

    client.setServer(MQTT_SERVER, MQTT_PORT);
    client.setCallback(OnMqttReceived);
    client.setBufferSize(512); // The default 256 bytes barely hold a command
}

void loop() {
    HandleWifi();
    HandleMqtt();
    HandleCommand();
}
