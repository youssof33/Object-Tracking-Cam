# ESP32 Firmware

## Required library
Install **ESP32Servo** by Kevin Harrington from the Arduino Library Manager.

Also install the ESP32 board package in Arduino IDE:
```text
https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
```

## Wiring
- Pan servo signal: **GPIO 19**
- Tilt servo signal: **GPIO 18**
- Servo VCC: **VIN / 5V** (do not use 3.3V)
- Servo GND: **GND**

## Upload
1. Open `esp32_face_tracker.ino` in Arduino IDE.
2. Select **DOIT ESP32 DEVKIT V1** (or **ESP32 Dev Module**).
3. Select the COM port and click **Upload**.
