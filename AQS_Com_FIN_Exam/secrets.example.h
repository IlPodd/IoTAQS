// Copy this file to secrets.h (ignored by git) and fill it in
#define SSID_WIFI "your-network"
#define PASSWORD_WIFI "your-password"

// Password of the user DEVICE_ID on your MQTT broker. Empty: no login
#define MQTT_PASSWORD ""

// Only for MQTT_TLS 1 or an https MAP_SOURCE: the certificate of the authority (CA)
// that signed the server's one. Several can follow each other.
static const char TRUSTED_CERTS[] PROGMEM = R"EOF(
-----BEGIN CERTIFICATE-----
-----END CERTIFICATE-----
)EOF";
