AIR QUALIOT STATION - WHAT TO DO BEFORE USING THE PROGRAM
=========================================================

Follow the steps in order. README.md has the full reference.


1. WHAT YOU NEED
----------------

Software
  - Python 3.9 or newer
  - MongoDB, running on the same computer as the server
  - Arduino IDE, with the ESP8266 board package installed
  - Mosquitto, for a private MQTT broker (not needed for a demo)

Hardware
  - Sensor device: Arduino, NodeMCU, DHT11, MQ135, GPS module
  - Barrier: NodeMCU, a servo motor and an emergency button


2. START THE SERVER
-------------------

Open a terminal in the flaskProject folder.

Install the libraries:

  pip install -r requirements.txt

Choose a long control panel password. Without it, nobody can log in.

  Linux / macOS:        export ADMIN_PASSWORD="your-password"
  Windows PowerShell:   $env:ADMIN_PASSWORD="your-password"

Start the server from the same terminal:

  waitress-serve --port=8080 app:app

Then open http://localhost:8080 in the browser.
The control panel user name is "admin".

Run only one copy of the server, or every measurement is stored twice.


3. START YOUR OWN MQTT BROKER
-----------------------------

Skip this step only for a demo. Without it the program uses
test.mosquitto.org, a public broker: anyone can read the measurements, send
false ones and move the barriers.

Open a terminal in the broker folder. Create a password for the server and
one for each board, named after its DEVICE_ID or BARRIER_ID. Each command asks
for the password; only the first one has -c, which creates the file.

  mosquitto_passwd -c passwords server
  mosquitto_passwd passwords ID_01
  mosquitto_passwd passwords Barrier_001

Start the broker:

  mosquitto -c mosquitto.conf

On Windows, if the commands are not found, add the folder where Mosquitto is
installed to the Path.

Before starting the server as in step 2, set these too, in the same way as
ADMIN_PASSWORD:

  MQTT_BROKER      localhost
  MQTT_USERNAME    server
  MQTT_PASSWORD    the password of "server"

In both NodeMCU sketches, set MQTT_SERVER to the IP address of the computer.
The firewall must allow port 1883 from the local network, never from the
internet: there, use TLS (MQTT_TLS in the sketches, on the server and in
mosquitto.conf).


4. PREPARE THE SKETCHES
-----------------------

Install these libraries from the Arduino IDE Library Manager. If one is not
listed there, install it from its GitHub page.

  NodeMCU:  ArduinoJson, PubSubClient
  Arduino:  DHT sensor library, AltSoftSerial, TinyGPSPlus

WiFi: in both AQS_Com_FIN_Exam and Barriers_exam, copy secrets.example.h to
secrets.h and write your network name and password in it. With your own broker
also write MQTT_PASSWORD, the one of that board. Never publish secrets.h (git
already ignores it). If you have a secrets.h from an older version, copy the
example again: it has new lines.

Server address: in AQS_Com_FIN_Exam.ino, set MAP_SOURCE to your server, using
the IP address of the computer, not "localhost". For example:

  http://192.168.1.145:8080/GetZones

The NodeMCU and the server must be able to reach each other, and the firewall
must allow port 8080.

Barrier: in Barriers_exam.ino, set ZONE to the zone where the barrier is, and
give each barrier a different BARRIER_ID. Write the same names in the barriers
list of flaskProject/parameters/Zone_JSON.py and restart the server: it ignores
the barriers that are not in the list.

Sensor device: if you have more than one, give each a different DEVICE_ID in
AQS_Com_FIN_Exam.ino.


5. CHECK THE ZONES
------------------

The zones are in flaskProject/parameters/Zone_JSON.py (10 at most). Each one
has latitude, longitude, half width in degrees and name. After a change,
restart the server and then the sensor device.


6. CHECK THE WIRING
-------------------

  Arduino pin 2         DHT11 data
  Arduino pin A0        MQ135 analog output
  Arduino pin 8 (RX)    GPS TX
  Arduino pin 9 (TX)    GPS RX
  Arduino pin 12 (RX)   NodeMCU D5 (TX)
  Arduino pin 13 (TX)   NodeMCU D6 (RX)
  NodeMCU D3            Servo signal (barrier)
  NodeMCU D1            Emergency button (barrier), other side to GND

Connect the grounds of all the boards together. A 5 V Arduino needs a level
shifter or a voltage divider between its pin 13 and NodeMCU D6, because the
NodeMCU works at 3.3 V.


7. UPLOAD AND START
-------------------

  1. Start MongoDB, the broker and the server.
  2. Upload AQS_sensors_final_exam to the Arduino.
  3. Upload AQS_Com_FIN_Exam to the NodeMCU of the sensor device.
  4. Upload Barriers_exam to the NodeMCU of the barrier. Keep clear of it the
     first time: it goes to the open position. After that it moves only when
     the operator presses Open or Close, or someone presses its emergency
     button. A power cut does not change its position.

The emergency button only opens the barrier. It works without WiFi, broker or
server, but not without power: on a real road there must also be a way to
release the barrier by hand.

Take the sensor device outdoors: it sends nothing until the GPS has a
position. Both NodeMCU sketches print messages on the Serial Monitor at
9600 baud.


8. CALIBRATE THE CO2 SENSOR
---------------------------

Until you do this, the CO2 values and the warnings are not reliable: every
MQ135 is different.

  1. Leave the sensor powered for at least 24 hours the first time.
  2. Take it outdoors, away from traffic and people, and wait 30 minutes.
  3. Open the Serial Monitor of the Arduino at 9600 baud, with the NodeMCU
     connected. Each reading says "In clean air MQ135_RZERO would be ...".
  4. Write that number as MQ135_RZERO in AQS_sensors_final_exam.ino and upload
     it again. Outdoors the CO2 must now be about 420 ppm.

At every start the sensor needs some minutes to warm up: ignore the first
values. The MQ135 also reacts to other gases, so its CO2 is an estimate.


9. CHECK THAT IT WORKS
----------------------

  - Map page: your zones are shown, colored by their latest reading.
  - Real time page: a card appears for the zone the device is in. Outside
    every zone, measurements appear only in History, as "out".
  - Control panel: the barrier appears after its first connection. Press
    Open or Close and check that it moves and that its status changes.
  - Emergency button: close the barrier, switch off the WiFi and press the
    button. The barrier must open at once.


SECURITY
--------

  - Use your own MQTT broker (step 3). The public one is only for demos.
  - Do not publish the site on the internet without HTTPS. README.md explains
    how, under "Security".
  - Do not open the MongoDB port to the internet.
