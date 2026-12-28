#include <DHT.h>
#include <AltSoftSerial.h>
#include <TinyGPS++.h>
#include <SoftwareSerial.h>

// Initialize DHT11 sensor
#define DHTPIN 2
#define DHTTYPE DHT11
DHT dht(DHTPIN, DHTTYPE);

// MQ135 connected to analog pin A0. Every sensor has its own RZERO: until it is
// calibrated the CO2 values are not reliable. See "Calibrate the CO2 sensor" in
// readme.txt.
#define MQ135PIN A0
const float MQ135_RZERO = 76.63; // kOhm, resistance the values are compared to
const float MQ135_RLOAD = 10.0;  // kOhm, load resistor of the module
const float CLEAN_AIR_PPM = 420; // CO2 outdoors
// The curve of the sensor: ppm = A * (resistance / RZERO) ^ -B
const float MQ135_A = 116.6020682;
const float MQ135_B = 2.769034857;

boolean flag=false;

// A position older than this is not sent: the device may have moved
const unsigned long GPS_MAX_AGE = 10000; // milliseconds

// Initialize GPS
TinyGPSPlus gps;
AltSoftSerial gpsSerial; // Automatically uses pins 8 (RX) and 9 (TX) for GPS

// Communication with NodeMCU
SoftwareSerial espSerial(12, 13); // NodeMCU connected to pins 12 (RX) and 13 (TX)

// Resistance of the sensor in kOhm, corrected for temperature and humidity if
// they are known, or NAN if the pin reads one of its two ends: a loose wire must
// not look like perfect air.
// Not left to a library: two of them share the name MQ135, and with the formula
// of one of them the result could never reach 1000 ppm.
float ReadMQ135(float temperature, float humidity) {
    int value = analogRead(MQ135PIN);
    if (value <= 0 || value >= 1023) return NAN;
    float resistance = (1023.0 / value - 1.0) * MQ135_RLOAD;
    if (!isnan(temperature) && !isnan(humidity)) {
        resistance /= 0.00035 * temperature * temperature - 0.02718 * temperature + 1.39538
                      - (humidity - 33.0) * 0.0018;
    }
    return resistance;
}

void setup() {
  Serial.begin(9600);          // Serial Monitor
  espSerial.begin(9600);       // Communication with NodeMCU
  Serial.println("ESP Initialized");
  gpsSerial.begin(9600);       // Communication with GPS module
  Serial.println("GPS Initialized");
  dht.begin();                 // Initialize DHT sensor
  Serial.println("DHT Initialized");
}

void loop() {
    // Read data from GPS module
    while (gpsSerial.available() > 0) {
        gps.encode(gpsSerial.read());
    }
    if (gps.location.isValid() && !flag)
    {
      Serial.println("GPS position found!");
      flag= true;
    }

    // Handle commands from NodeMCU
    if (espSerial.available() > 0) {
        String command = espSerial.readStringUntil('\n');
        command.trim(); // Remove any whitespace or newline characters

        if (command == "gps") {
            espSerial.println("<start>");
            if (gps.location.isValid() && gps.location.age() < GPS_MAX_AGE) {
                espSerial.println("lat:" + String(gps.location.lat(), 6));
                espSerial.println("lng:" + String(gps.location.lng(), 6));
            } else {
                espSerial.println("lat:err");
                espSerial.println("lng:err");
            }
            espSerial.println("<end>");
        } 
        else if (command == "aq") {
            float humidity = dht.readHumidity();
            float temperature = dht.readTemperature();
            float resistance = ReadMQ135(temperature, humidity);
            float ppm = MQ135_A * pow(resistance / MQ135_RZERO, -MQ135_B); // NAN stays NAN
            Serial.println("CO2: " + String(ppm) + " ppm. In clean air MQ135_RZERO would be "
                           + String(resistance * pow(CLEAN_AIR_PPM / MQ135_A, 1.0 / MQ135_B)));

            espSerial.println("<start>");
            espSerial.println("humidity:" + (isnan(humidity) ? "N/A" : String(humidity)));
            espSerial.println("temperature:" + (isnan(temperature) ? "N/A" : String(temperature)));
            espSerial.println("aqm:" + (isnan(ppm) ? "N/A" : String(ppm)));
            espSerial.println("<end>");
        }
    }

    // No delay here: the GPS sends about 960 bytes per second and its receive
    // buffer holds 80, so even a 100 ms pause loses data
}

