/*
 * ==================================================================================
 * ESP32 30-Pin Dual Servo (SG90) Pan-Tilt Face Tracker Firmware
 * ==================================================================================
 * 
 * Hardware Connections (ESP32 30-Pin NodeMCU / ESP-WROOM-32):
 * -------------------------------------------------------------
 * Pan Servo (SG90 - Horizontal rotation):
 *   - Signal (Orange/Yellow) : GPIO 18 (D18)
 *   - VCC    (Red)           : 5V (VIN pin or External 5V Power Supply)
 *   - GND    (Brown/Black)   : GND
 * 
 * Tilt Servo (SG90 - Vertical rotation):
 *   - Signal (Orange/Yellow) : GPIO 19 (D19)
 *   - VCC    (Red)           : 5V (VIN pin or External 5V Power Supply)
 *   - GND    (Brown/Black)   : GND
 * 
 * CRITICAL POWER NOTE:
 * - DO NOT connect SG90 VCC to the ESP32 3.3V pin! It cannot supply enough current
 *   and will cause brownout res
 ets (ESP32 crashing/rebooting).
 * - Connect servo VCC to the VIN pin (5V from USB) or ideally an external 5V 2A
 *   power source with shared GND.
 * 
 * Required Arduino Library:
 * - "ESP32Servo" by Kevin Harrington (Install via Arduino Library Manager)
 * ==================================================================================
 */

#include <Arduino.h>
#include <ESP32Servo.h>

// ---------------------- PIN ASSIGNMENTS ----------------------
const int PAN_PIN    = 18;  // Pan (Horizontal) Servo PWM Pin
const int TILT_PIN   = 19;  // Tilt (Vertical) Servo PWM Pin
const int STATUS_LED = 2;   // Onboard Blue LED on ESP32 30-Pin

// ---------------------- SERVO LIMITS & DEFAULTS --------------
const int PAN_MIN   = 0;
const int PAN_MAX   = 180;
const int PAN_INIT  = 90;

// SG90 mounts often bind if tilted too low or high. Limits keep it safe:
const int TILT_MIN  = 20;   // Downward limit (prevents camera hitting base)
const int TILT_MAX  = 160;  // Upward limit
const int TILT_INIT = 85;

// SG90 Standard Pulse Widths (microseconds)
const int US_MIN = 500;
const int US_MAX = 2400;

// ---------------------- SERVO OBJECTS ------------------------
Servo panServo;
Servo tiltServo;

// Current angles
int currentPan  = PAN_INIT;
int currentTilt = TILT_INIT;

// Serial reception buffer
String inputBuffer = "";

// ---------------------- HELPER FUNCTIONS ---------------------
void applyAngles(int pan, int tilt) {
  // Constrain within physical hardware bounds
  pan  = constrain(pan, PAN_MIN, PAN_MAX);
  tilt = constrain(tilt, TILT_MIN, TILT_MAX);

  panServo.write(pan);
  tiltServo.write(tilt);

  currentPan  = pan;
  currentTilt = tilt;
}

void parseCommand(const String &cmd) {
  int p = -1;
  int t = -1;

  // Format 1: "P:90,T:85" or "P:90 T:85"
  // Format 2: "P90,T85" or "P90 T85"
  // Format 3: "90,85"
  char buf[64];
  cmd.toCharArray(buf, sizeof(buf));

  if (sscanf(buf, "P:%d,T:%d", &p, &t) == 2 ||
      sscanf(buf, "P:%d T:%d", &p, &t) == 2 ||
      sscanf(buf, "P%d,T%d", &p, &t) == 2   ||
      sscanf(buf, "P%d T%d", &p, &t) == 2   ||
      sscanf(buf, "%d,%d", &p, &t) == 2) {

    applyAngles(p, t);

    // Blink onboard LED briefly to show activity
    digitalWrite(STATUS_LED, HIGH);

    // Send confirmation back to laptop
    Serial.print("ACK P:");
    Serial.print(currentPan);
    Serial.print(" T:");
    Serial.println(currentTilt);

    digitalWrite(STATUS_LED, LOW);
  } else if (cmd.equalsIgnoreCase("CENTER") || cmd.equalsIgnoreCase("HOME")) {
    applyAngles(PAN_INIT, TILT_INIT);
    Serial.println("ACK CENTERED");
  } else if (cmd.equalsIgnoreCase("PING")) {
    Serial.println("PONG");
  } else {
    Serial.print("ERR:UNKNOWN_CMD [");
    Serial.print(cmd);
    Serial.println("]");
  }
}

// ---------------------- ARDUINO SETUP ------------------------
void setup() {
  inputBuffer.reserve(64);
  Serial.begin(115200);
  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, HIGH);

  // Allow hardware allocation of PWM timers for ESP32
  ESP32PWM::allocateTimer(0);
  ESP32PWM::allocateTimer(1);
  ESP32PWM::allocateTimer(2);
  ESP32PWM::allocateTimer(3);

  // Standard 50Hz frequency for analog micro servos (SG90)
  panServo.setPeriodHertz(50);
  tiltServo.setPeriodHertz(50);

  // Attach servos with pulse duration limits
  panServo.attach(PAN_PIN, US_MIN, US_MAX);
  tiltServo.attach(TILT_PIN, US_MIN, US_MAX);

  // Move to default center positions
  applyAngles(PAN_INIT, TILT_INIT);

  delay(500);
  digitalWrite(STATUS_LED, LOW);

  // Announce ready state
  Serial.println("READY: ESP32 Pan-Tilt Face Tracker Initialized");
  Serial.print("INIT_POS P:");
  Serial.print(currentPan);
  Serial.print(" T:");
  Serial.println(currentTilt);
}

// ---------------------- MAIN LOOP ----------------------------
void loop() {
  // Read incoming characters non-blockingly
  while (Serial.available() > 0) {
    char c = (char)Serial.read();

    if (c == '\n' || c == '\r') {
      if (inputBuffer.length() > 0) {
        inputBuffer.trim();
        if (inputBuffer.length() > 0) {
          parseCommand(inputBuffer);
        }
        inputBuffer = "";
      }
    } else {
      // Prevent buffer overflow
      if (inputBuffer.length() < 60) {
        inputBuffer += c;
      }
    }
  }
}
