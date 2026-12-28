#include <Arduino.h>
#include <ESP32Servo.h>

// Servo pins
const int PAN_PIN    = 19;
const int TILT_PIN   = 18;
const int STATUS_LED = 2;

// Servo limits and start positions
const int PAN_MIN   = 0;
const int PAN_MAX   = 180;
const int PAN_INIT  = 90;
const int TILT_MIN  = 20;
const int TILT_MAX  = 160;
const int TILT_INIT = 85;

// SG90 pulse widths in microseconds
const int US_MIN = 500;
const int US_MAX = 2400;

// Servo direction settings
const int PAN_OUT_MAX  = 180;
const int TILT_OUT_REV = 2 * TILT_INIT;
bool invertPan  = false;
bool invertTilt = true;

// Servo objects and current angles
Servo panServo;
Servo tiltServo;
int currentPan  = PAN_INIT;
int currentTilt = TILT_INIT;

// Serial input buffer
String inputBuffer = "";

// Move the servos to the requested angles
void applyAngles(int pan, int tilt) {
  pan  = constrain(pan, PAN_MIN, PAN_MAX);
  tilt = constrain(tilt, TILT_MIN, TILT_MAX);

  int panOut  = invertPan  ? (PAN_OUT_MAX - pan)   : pan;
  int tiltOut = invertTilt ? (TILT_OUT_REV - tilt) : tilt;
  panOut  = constrain(panOut, 0, 180);
  tiltOut = constrain(tiltOut, 0, 180);

  panServo.write(panOut);
  tiltServo.write(tiltOut);

  currentPan  = pan;
  currentTilt = tilt;
}

// Read and run a command from the laptop
void parseCommand(const String &cmd) {
  int p = -1;
  int t = -1;

  // Supported formats: P:90,T:85 / P90,T85 / 90,85
  char buf[64];
  cmd.toCharArray(buf, sizeof(buf));

  if (sscanf(buf, "P:%d,T:%d", &p, &t) == 2 ||
      sscanf(buf, "P:%d T:%d", &p, &t) == 2 ||
      sscanf(buf, "P%d,T%d", &p, &t) == 2   ||
      sscanf(buf, "P%d T%d", &p, &t) == 2   ||
      sscanf(buf, "%d,%d", &p, &t) == 2) {

    applyAngles(p, t);

    // Turn on LED and reply with current angles
    digitalWrite(STATUS_LED, HIGH);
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

// Start serial and servos
void setup() {
  inputBuffer.reserve(64);
  Serial.begin(115200);
  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, HIGH);

  // Allocate PWM timers
  ESP32PWM::allocateTimer(0);
  ESP32PWM::allocateTimer(1);
  ESP32PWM::allocateTimer(2);
  ESP32PWM::allocateTimer(3);

  // Set servo frequency
  panServo.setPeriodHertz(50);
  tiltServo.setPeriodHertz(50);

  // Attach servos
  panServo.attach(PAN_PIN, US_MIN, US_MAX);
  tiltServo.attach(TILT_PIN, US_MIN, US_MAX);

  // Move to center position
  applyAngles(PAN_INIT, TILT_INIT);

  delay(500);
  digitalWrite(STATUS_LED, LOW);

  // Send ready message
  Serial.println("READY: ESP32 Pan-Tilt Face Tracker Initialized");
  Serial.print("INIT_POS P:");
  Serial.print(currentPan);
  Serial.print(" T:");
  Serial.println(currentTilt);
}

// Read serial commands
void loop() {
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
      // Keep the buffer small
      if (inputBuffer.length() < 60) {
        inputBuffer += c;
      }
    }
  }
}
