# AI Pan-Tilt Face Tracking System (ESP32 + SG90 + Windows Laptop + YOLO)

Real-time computer vision face tracking system using a standard USB webcam mounted on a 2-DOF Pan-Tilt gimbal driven by two SG-90 micro servos and controlled by an ESP32 (30-pin NodeMCU) over Serial USB.

---

## 1. System Architecture

```mermaid
flowchart LR
    subgraph Windows_Laptop ["Windows Laptop"]
        CAM["USB Webcam"] -->|"Video Stream (640x480)"| PY["face_tracker.py"]
        PY -->|"AI Face Detector\n(YOLO / MediaPipe / Haar)"| DET["Face Bounding Box"]
        DET -->|"P-Controller & Deadzone"| PID["Pan & Tilt Errors (dX, dY)"]
        PID -->|"Serial @ 115200 Baud\n('P:90,T:85\\n')"| SER["USB COM Port"]
    end

    SER -->|"Micro-USB Cable"| ESP["ESP32 (30-Pin)"]

    subgraph Hardware_Gimbal ["Pan-Tilt Mechanism"]
        ESP -->|"GPIO 18 (PWM)"| SERVO_PAN["SG90 Pan Servo (Horizontal)"]
        ESP -->|"GPIO 19 (PWM)"| SERVO_TILT["SG90 Tilt Servo (Vertical)"]
        CAM_MOUNT["USB Webcam Mounted on Tilt Bracket"]
    end
```

---

## 2. Hardware Wiring Diagram (ESP32 30-Pin)

### Pinout Mapping

| Component | SG90 Wire Color | ESP32 30-Pin Connection | Notes |
| :--- | :--- | :--- | :--- |
| **Pan Servo (Horizontal)** | **Orange / Yellow** (Signal) | **GPIO 18** (D18) | Hardware PWM Timer |
| **Pan Servo (Horizontal)** | **Red** (VCC) | **VIN** (5V) or Ext 5V | **Do NOT connect to 3.3V!** |
| **Pan Servo (Horizontal)** | **Brown / Black** (GND) | **GND** | Common ground |
| **Tilt Servo (Vertical)** | **Orange / Yellow** (Signal) | **GPIO 19** (D19) | Hardware PWM Timer |
| **Tilt Servo (Vertical)** | **Red** (VCC) | **VIN** (5V) or Ext 5V | **Do NOT connect to 3.3V!** |
| **Tilt Servo (Vertical)** | **Brown / Black** (GND) | **GND** | Common ground |

> [!CAUTION]
> **CRITICAL POWER SUPPLY WARNING FOR SG90 SERVOS:**
> - **DO NOT power SG90 servos from the ESP32 `3.3V` pin!** SG90 micro servos draw 250mA-600mA surge current when moving. The ESP32 3.3V regulator can only output ~250mA total; overloading it triggers a **Brownout Reset** (ESP32 reboots continuously every time a servo moves).
> - When powering from laptop USB, connect servo VCC (Red) to the **`VIN`** or **`5V`** pin on your ESP32.
> - For best stability, use an **external 5V 2A power adapter** or battery pack to power the servos, and tie the external power supply GND directly to the ESP32 GND.
> - Adding a **100µF – 470µF electrolytic capacitor** across 5V and GND near the servos eliminates electrical noise and voltage dips.

---

## 3. Project Directory Structure

```text
C1x/
├── esp32/
│   └── esp32_face_tracker/
│       ├── esp32_face_tracker.ino     # Arduino sketch for ESP32
│       └── platformio.ini             # Optional PlatformIO configuration
├── laptop/
│   ├── face_tracker.py               # Main real-time AI Face Tracker (YOLO/MediaPipe/Haar)
│   ├── test_servos.py                # Standalone interactive servo & serial tester
│   ├── test_camera.py                # Camera index & resolution diagnostic tool
│   ├── download_model.py             # Pretrained YOLO face weights downloader
│   └── requirements.txt              # Python library dependencies
└── README.md                         # Documentation and setup guide
```

---

## 4. Step 1: Flashing the ESP32 Firmware

### Option A: Using Arduino IDE (Recommended)
1. Open **Arduino IDE**.
2. Go to **File > Preferences** and ensure the ESP32 board URL is installed:
   ```text
   https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json
   ```
3. Open Library Manager (**Sketch > Include Library > Manage Libraries...**).
4. Search for **`ESP32Servo`** (by Kevin Harrington) and click **Install**.
5. Open [`esp32_face_tracker.ino`](file:///c:/Users/youss/OneDrive/Documents/Repository/C1x/esp32/esp32_face_tracker/esp32_face_tracker.ino).
6. Select your board: **Tools > Board > ESP32 Arduino > DOIT ESP32 DEVKIT V1** (or ESP32 Dev Module).
7. Select the COM Port under **Tools > Port**.
8. Click **Upload**.

### Option B: Using PlatformIO
In the terminal, run:
```powershell
cd c:\Users\youss\OneDrive\Documents\Repository\C1x\esp32\esp32_face_tracker
pio run --target upload
```

---

## 5. Step 2: Testing Hardware & Servos

Before starting the computer vision code, verify that your ESP32, wiring, and servos respond properly:

```powershell
cd c:\Users\youss\OneDrive\Documents\Repository\C1x\laptop
python test_servos.py
```
- The tool automatically detects your ESP32 COM port.
- Type `sweep` and press **Enter** to watch the servos smoothly sweep through their motion range.
- Type `90,85` to test specific angles.
- Type `c` to center both servos.

---

## 6. Step 3: Running the Real-Time Face Tracker

### Quick Start (Standard YOLO / Auto-Detection):
```powershell
cd c:\Users\youss\OneDrive\Documents\Repository\C1x\laptop
python face_tracker.py
```

### Options & Flags:
| Command | Description |
| :--- | :--- |
| `python face_tracker.py` | Auto-detects ESP32, opens default camera (0), runs YOLO |
| `python face_tracker.py --port COM3` | Connects to a specific serial port |
| `python face_tracker.py --detector mediapipe` | Uses Google MediaPipe (ultra-lightweight, 60+ FPS) |
| `python face_tracker.py --detector haar` | Uses OpenCV Haar Cascade (100% offline, zero weight downloads) |
| `python face_tracker.py --model yolov8n-face.pt` | Uses dedicated YOLO face detection model |
| `python face_tracker.py --no-serial` | Simulation mode (test camera HUD without ESP32 connected) |
| `python face_tracker.py --cam 1` | Uses secondary USB camera (e.g. index 1) |
| `python face_tracker.py --invert-pan` | Inverts horizontal tracking direction |
| `python face_tracker.py --invert-tilt` | Inverts vertical tracking direction |

---

## 7. Interactive On-Screen Hotkeys

While the camera tracking window is focused, you can use these keys in real time:

- **`Q`** or **`ESC`** : Quit the application safely (centers servos before exit).
- **`C`** : Re-center servos immediately to (Pan: 90°, Tilt: 85°).
- **`SPACE`** : Pause / Resume servo tracking (freezes current position).
- **`I`** : Cycle through Inversion states (`None` -> `Invert Pan` -> `Invert Tilt` -> `Invert Both`).
- **`M`** : Dynamically switch detection model (`YOLO` <-> `MediaPipe` <-> `Haar Cascade`).
- **`+`** / **`-`** : Increase / Decrease tracking speed (`Kp` proportional gain).

---

## 8. Anti-Jitter & Tuning Guide

### Deadzone Optimization
Inside [`face_tracker.py`](file:///c:/Users/youss/OneDrive/Documents/Repository/C1x/laptop/face_tracker.py), you can tune the deadzone box:
```python
--deadzone-x 35    # Horizontal deadzone radius (pixels)
--deadzone-y 28    # Vertical deadzone radius (pixels)
```
When your face is inside the green deadzone box in the center of the frame, the script stops sending servo commands. This completely eliminates the jitter/buzzing common in budget SG90 servos.

### Movement Inversion
Depending on how your servos are physically mounted (upright or inverted), panning left may move the camera right. Simply press **`I`** while running to invert the axis on the fly, or pass `--invert-pan` / `--invert-tilt` on the command line.

---

## 9. Troubleshooting

- **ESP32 reboots continuously when servos start moving:**
  - This is an electrical brownout. Power the SG90 servos from an external 5V 2A power supply (or a USB 3.0 port on `VIN`), not the 3.3V pin. Ensure GND is tied together.
- **Port not found:**
  - Verify your micro-USB cable supports data transfer (some cheap cables are charge-only).
  - Check Windows Device Manager under "Ports (COM & LPT)" for `Silicon Labs CP210x` or `CH340`.
- **Camera doesn't open:**
  - Run `python test_camera.py` to identify which index (0, 1, or 2) belongs to your external USB camera.
