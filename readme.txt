AIR QUALIOT STATION - WHAT TO DO BEFORE USING THE PROGRAM
=========================================================

Follow the steps in order. README.md has the full reference.


1. WHAT YOU NEED
----------------

Software
  - Python 3.9 or newer
  - MongoDB, running on the same computer as the server
  - Arduino IDE, with the ESP8266 board package installed

Hardware
  - Sensor device: Arduino, NodeMCU, DHT11, MQ135, GPS module
  - Barrier: NodeMCU and a servo motor


2. START THE SERVER
-------------------

Open a terminal in the flaskProject folder.

Install the libraries:

  pip install -r requirements.txt

Choose the control panel password. Without it, nobody can log in.

  Linux / macOS:        export ADMIN_PASSWORD="your-password"
  Windows PowerShell:   $env:ADMIN_PASSWORD="your-password"

Start the server from the same terminal:

  python -m flask --app app run --host 0.0.0.0 --port 8080

Then open http://localhost:8080 in the browser.
The control panel user name is "admin".

Run only one copy of the server, or every measurement is stored twice.


3. PREPARE THE SKETCHES
-----------------------

Install these libraries from the Arduino IDE Library Manager. If one is not
listed there, install it from its GitHub page.

  NodeMCU:  ArduinoJson, PubSubClient
  Arduino:  DHT sensor library, AltSoftSerial, TinyGPSPlus, MQ135

WiFi: in both AQS_Com_FIN_Exam and Barriers_exam, copy secrets.example.h to
secrets.h and write your network name and password in it. Never publish
secrets.h (git already ignores it).

Server address: in AQS_Com_FIN_Exam.ino, set MAP_SOURCE to your server, using
the IP address of the computer, not "localhost". For example:

  http://192.168.1.145:8080/GetZones

The NodeMCU and the server must be able to reach each other, and the firewall
must allow port 8080.

Barrier: in Barriers_exam.ino, set ZONE to the zone where the barrier is, and
give each barrier a different BARRIER_ID.

Sensor device: if you have more than one, give each a different DEVICE_ID in
AQS_Com_FIN_Exam.ino.


4. CHECK THE ZONES
------------------

The zones are in flaskProject/parameters/Zone_JSON.py (10 at most). Each one
has latitude, longitude, half width in degrees and name. After a change,
restart the server and then the sensor device.


5. CHECK THE WIRING
-------------------

  Arduino pin 2         DHT11 data
  Arduino pin A0        MQ135 analog output
  Arduino pin 8 (RX)    GPS TX
  Arduino pin 9 (TX)    GPS RX
  Arduino pin 12 (RX)   NodeMCU D5 (TX)
  Arduino pin 13 (TX)   NodeMCU D6 (RX)
  NodeMCU D3            Servo signal (barrier)

Connect the grounds of all the boards together. A 5 V Arduino needs a level
shifter or a voltage divider between its pin 13 and NodeMCU D6, because the
NodeMCU works at 3.3 V.


6. UPLOAD AND START
-------------------

  1. Start MongoDB and the server.
  2. Upload AQS_sensors_final_exam to the Arduino.
  3. Upload AQS_Com_FIN_Exam to the NodeMCU of the sensor device.
  4. Upload Barriers_exam to the NodeMCU of the barrier. Keep clear of it:
     the barrier moves as soon as it starts.

Take the sensor device outdoors: it sends nothing until the GPS has a
position. Both NodeMCU sketches print messages on the Serial Monitor at
9600 baud.


7. CHECK THAT IT WORKS
----------------------

  - Map page: your zones are shown, colored by their latest reading.
  - Real time page: a card appears for the zone the device is in. Outside
    every zone, measurements appear only in History, as "out".
  - Control panel: the barrier appears after its first connection. Press
    Open or Close and check that it moves and that its status changes.


SECURITY WARNING
----------------

By default the program uses test.mosquitto.org, a public MQTT broker. Anyone
can read the measurements, send false ones and move the barriers. Use it only
for demos. For real use you need a private broker with a user name and
password, which the program does not support yet.
