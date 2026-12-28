#include <EEPROM.h>
#include <Servo.h>
#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <PubSubClient.h>
#include <Ticker.h>
#include "secrets.h" // Passwords and certificates, see secrets.example.h

// The barrier moves only when the operator says so or when someone presses its
// emergency button, never because of the air quality: the bad air can come from
// a fire, and rescuers must be able to pass.

// ---------------------- Configuration ----------------------

// The default is a public broker, where anyone can move the barrier.
// Use the address of your own broker. If it is across the internet, also set
// MQTT_TLS to 1 and the port to 8883.
#define MQTT_TLS 0
const char* MQTT_SERVER = "test.mosquitto.org";
const int MQTT_PORT = 1883;

const String BARRIER_ID = "Barrier_001";
const String ZONE = "Parchetto";
const String BARRIER_TOPIC = "IoTAQStation/Zones/" + ZONE + "/Barriers/" + BARRIER_ID;

const int OPEN_ANGLE = 180;
const int CLOSED_ANGLE = 0;
const int STEP_DELAY = 5; // milliseconds per degree

// Emergency button between this pin and GND. It only opens the barrier, and
// works without WiFi, broker and server.
const int BUTTON_PIN = D1;
const int BUTTON_PRESSED = LOW; // HIGH for a contact that opens when pressed
const unsigned long BUTTON_CHECK = 20;       // milliseconds
const int BUTTON_CHECKS = 3;                 // equal readings, to ignore interference
const unsigned long EMERGENCY_TIME = 60000;  // after the button, close commands are refused

// ---------------------- Global Variables ----------------------

Servo myServo;
#if MQTT_TLS
BearSSL::WiFiClientSecure espClient;
#else
WiFiClient espClient;
#endif
PubSubClient client(espClient);

String status; // "open" or "close"

Ticker button_timer;
volatile bool button_event = false;      // pressed, and not handled by the loop yet
volatile unsigned long last_pressed = 0; // milliseconds
bool opened_by_button = false;           // until the operator closes the barrier

// Command received and not executed yet. One is enough: client.loop() handles
// at most one message per call and the command is executed right after it.
bool command_pending = false;
String command_action;
String command_id;

// ---------------------- Emergency button ----------------------

// Called by a timer, which also runs while the rest of the sketch waits for the
// network. It opens the barrier at once and leaves the rest to HandleButton().
void CheckButton() {
    static int count = 0;
    if (digitalRead(BUTTON_PIN) != BUTTON_PRESSED) {
        count = 0;
        return;
    }
    if (count < BUTTON_CHECKS) {
        if (++count < BUTTON_CHECKS) return;
        myServo.write(OPEN_ANGLE);
        button_event = true;
    }
    last_pressed = millis();
}

void SavePosition(char position);
void PublishStatus(const String& id_req);

void HandleButton() {
    if (!button_event) return;
    button_event = false;

    Serial.println("Opened with the emergency button");
    status = "open";
    opened_by_button = true;
    SavePosition('E');
    PublishStatus(""); // If there is no connection, it is sent when it comes back
}

// ---------------------- WiFi ----------------------

void HandleWifi() {
    if (WiFi.status() == WL_CONNECTED) return;

    Serial.print("Connecting to ");
    Serial.print(SSID_WIFI);
    WiFi.begin(SSID_WIFI, PASSWORD_WIFI);
    while (WiFi.status() != WL_CONNECTED) {
        HandleButton();
        delay(500);
        Serial.print(".");
    }
    Serial.println();
    Serial.print("WiFi connected, IP address: ");
    Serial.println(WiFi.localIP());
}

#if MQTT_TLS
// Certificates have an expiry date, so checking them needs the current time
void HandleClock() {
    if (time(nullptr) > 1700000000) return;

    Serial.print("Waiting for the time");
    configTime(0, 0, "pool.ntp.org");
    while (time(nullptr) <= 1700000000) {
        HandleButton();
        delay(500);
        Serial.print(".");
    }
    Serial.println();
}
#endif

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

// id_req is the request being answered, empty for a spontaneous status.
// The message is retained: a server that connects later still receives it, or it
// would show the position the barrier had before.
void PublishStatus(const String& id_req) {
    StaticJsonDocument<256> doc;
    doc["type"] = "status";
    doc["data"] = status;
    if (id_req.length() > 0) doc["id_req"] = id_req;
    if (opened_by_button) doc["opened_by_button"] = true;

    String message;
    serializeJson(doc, message);
    if (!client.publish(BARRIER_TOPIC.c_str(), message.c_str(), true)) {
        Serial.println("ERROR: status not published");
    }
}

void HandleMqtt() {
    if (!client.connected()) {
        // The client id must be unique on the whole broker, or the two
        // clients that share it keep disconnecting each other
        String client_id = BARRIER_ID + "_" + String(ESP.getChipId(), HEX);
        // The user name on the broker is BARRIER_ID
        bool login = strlen(MQTT_PASSWORD) > 0;
        if (!client.connect(client_id.c_str(), login ? BARRIER_ID.c_str() : nullptr, login ? MQTT_PASSWORD : nullptr)) {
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

// The position is kept in the flash memory, so that the barrier does not move
// by itself when the power comes back
const int POSITION_ADDRESS = 0; // 'C' closed, 'O' open, 'E' opened with the button

void LoadPosition() {
    EEPROM.begin(1);
    char position = EEPROM.read(POSITION_ADDRESS);
    // Open unless it was closed by a command: also at the very first start
    status = position == 'C' ? "close" : "open";
    opened_by_button = position == 'E';
}

void SavePosition(char position) {
    EEPROM.write(POSITION_ADDRESS, position);
    if (!EEPROM.commit()) Serial.println("ERROR: position not saved");
}

void MoveBarrier(const String& action) {
    if (action == status) return;

    // Saved first, so a power cut halfway does not cancel the command
    SavePosition(action == "close" ? 'C' : 'O');
    if (action == "open") {
        for (int angle = CLOSED_ANGLE; angle <= OPEN_ANGLE; angle++) {
            if (button_event) return; // The button has already opened it
            myServo.write(angle);
            delay(STEP_DELAY);
        }
    } else {
        for (int angle = OPEN_ANGLE; angle >= CLOSED_ANGLE; angle--) {
            if (button_event) return;
            myServo.write(angle);
            delay(STEP_DELAY);
        }
    }
    status = action;
    opened_by_button = false;
}

void HandleCommand() {
    if (!command_pending) return;
    command_pending = false;

    if (command_action != "open" && command_action != "close") {
        Serial.println("Ignored unknown command: " + command_action);
        return;
    }
    bool emergency = opened_by_button && millis() - last_pressed < EMERGENCY_TIME;
    if (command_action == "close" && emergency) {
        Serial.println("Refused: the emergency button was just pressed");
    } else {
        MoveBarrier(command_action);
        HandleButton(); // It may have been pressed during the movement
    }
    // Always answer with the real position, even if it is not the requested one
    PublishStatus(command_id);
}

// ---------------------- Setup and Loop ----------------------

void setup() {
    Serial.begin(9600);

    // Stay where the last command left the barrier. The angle is set before
    // attach(), which otherwise moves the servo to the middle.
    LoadPosition();
    myServo.write(status == "open" ? OPEN_ANGLE : CLOSED_ANGLE);
    myServo.attach(D3);
    Serial.println("Barrier position: " + status);

    // Before the network, so the button works from the first moment
    pinMode(BUTTON_PIN, INPUT_PULLUP);
    button_timer.attach_ms(BUTTON_CHECK, CheckButton);

#if MQTT_TLS
    HandleWifi();
    HandleClock();
    static BearSSL::X509List certs(TRUSTED_CERTS);
    espClient.setTrustAnchors(&certs);
#endif
    client.setServer(MQTT_SERVER, MQTT_PORT);
    client.setCallback(OnMqttReceived);
    client.setBufferSize(512); // The default 256 bytes barely hold a command
}

void loop() {
    HandleWifi();
    HandleMqtt();
    HandleButton();
    HandleCommand();
}
