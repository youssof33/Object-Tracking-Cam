# AI Pan-Tilt Face Tracker (ESP32 + SG90)

A webcam on a pan-tilt bracket follows your face using an ESP32 and two SG90 servos.

## Project Structure

```text
C1x/
├── esp32/
│   ├── esp32_face_tracker.ino   # ESP32 firmware
│   └── README.md                # ESP32 library and upload steps
├── laptop/
│   ├── face_tracker/
│   │   └── face_tracker.py      # Main face tracking app
│   ├── servo_test/
│   │   └── test_servos.py       # Servo GUI tester
│   └── model_downloader/
│       └── download_model.py    # Downloads the YOLO model
├── .gitignore
└── README.md
```

## Wiring

- Pan servo signal: **GPIO 19**
- Tilt servo signal: **GPIO 18**
- Servo VCC: **VIN / 5V**
- Servo GND: **GND**

Do not power the servos from the ESP32 **3.3V** pin. Use VIN or an external 5V supply with a shared GND.

## 1. Install Python Dependencies and Permissions

```bash
pip install "ultralytics>=8.0.0" "opencv-python>=4.8.0" "pyserial>=3.5" "mediapipe>=0.10.0" "torch>=2.0.0"
```

On Linux, give your user serial port access once, then log out and back in:

```bash
sudo usermod -aG dialout $USER
```

YOLO needs `ultralytics`, and MediaPipe needs `mediapipe`.

## 2. Upload ESP32 Firmware

See [`esp32/README.md`](esp32/README.md).

## 3. Download the Model

```powershell
cd laptop\model_downloader
python download_model.py
```

The model is saved in `laptop\face_tracker\`.

## 4. Test the Servos

```powershell
cd laptop\servo_test
python test_servos.py
```

Select the COM port, click **Connect**, then move the sliders.

## 5. Run the Face Tracker

```powershell
cd laptop\face_tracker
python face_tracker.py
```

If more than one camera is connected, the app asks you to choose one.

Optional flags:

```powershell
python face_tracker.py --cam 1          # choose camera directly
python face_tracker.py --port COM3      # choose serial port
python face_tracker.py --detector haar  # yolo, mediapipe, or haar
python face_tracker.py --no-serial      # simulation mode
```

## Hotkeys

- `Q` / `ESC` - quit
- `C` - center servos
- `SPACE` - pause or resume tracking
- `I` - change pan/tilt direction
- `M` - switch detector
- `+` / `-` - change tracking speed
