"""
==================================================================================
AI Real-Time Pan-Tilt Face Tracker for Windows Laptop & ESP32 Dual Servo (SG90)
==================================================================================

Features:
  - Multi-detector support:
      * Ultralytics YOLO (Face-specific models or standard YOLOv8)
      * Google MediaPipe Face Detection (Fast, lightweight 60+ FPS)
      * OpenCV Haar Cascade (Offline, zero-setup fallback)
  - Auto-discovery of ESP32 Serial COM Port
  - Simulation / Dry-Run mode when no ESP32 is attached
  - Deadzone smoothing & P-controller to eliminate SG90 jitter
  - Live HUD with telemetry, target tracking vectors, and hotkey controls

Hotkeys:
  [Q] or [ESC] : Quit
  [C]          : Re-center servos (Pan: 90, Tilt: 85)
  [SPACE]      : Pause / Resume tracking
  [I]          : Toggle Pan / Tilt direction inversion
  [M]          : Switch Detector (YOLO <-> MediaPipe <-> Haar)
  [+] / [-]    : Increase / Decrease tracking speed (Kp)
==================================================================================
"""

import sys
import time
import argparse
import numpy as np
import cv2
import serial
import serial.tools.list_ports

try:
    import torch
    HAS_TORCH = True
except ImportError:
    HAS_TORCH = False

try:
    from ultralytics import YOLO
    HAS_YOLO = True
except ImportError:
    HAS_YOLO = False

try:
    import mediapipe as mp
    HAS_MEDIAPIPE = True
except ImportError:
    HAS_MEDIAPIPE = False


# ==============================================================================
# SERIAL COMMUNICATION CONTROLLER
# ==============================================================================
class ESP32SerialController:
    """Manages non-blocking serial communication with the ESP32."""

    def __init__(self, port=None, baud=115200, simulation=False):
        self.simulation = simulation
        self.port = port
        self.baud = baud
        self.ser = None
        self.last_sent_pan = -1
        self.last_sent_tilt = -1
        self.last_send_time = 0.0
        self.min_send_interval = 0.035  # ~28Hz max packet rate

        if not self.simulation:
            self._connect()

    def _auto_detect_port(self):
        ports = list(serial.tools.list_ports.comports())
        if not ports:
            return None
        # Check known ESP32 chips
        for p in ports:
            desc = (p.description or "").lower()
            if any(k in desc for k in ["cp210", "ch340", "usb-serial", "ftdi", "uart", "esp32"]):
                return p.device
        return ports[0].device

    def _connect(self):
        if not self.port:
            self.port = self._auto_detect_port()

        if not self.port:
            print("[INFO] No ESP32 serial port detected. Running in SIMULATION MODE.")
            self.simulation = True
            return

        try:
            print(f"[SERIAL] Connecting to ESP32 on {self.port} at {self.baud} baud...")
            self.ser = serial.Serial(self.port, self.baud, timeout=0.05)
            time.sleep(1.8)  # Wait for ESP32 boot reset
            # Flush startup banner
            while self.ser.in_waiting:
                boot_line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                if boot_line:
                    print(f"  [ESP32] {boot_line}")
            print(f"[SERIAL] Connected successfully to {self.port}!\n")
        except serial.SerialException as e:
            print(f"[WARNING] Could not open {self.port}: {e}")
            print("[INFO] Falling back to SIMULATION MODE (camera HUD will preview angles).")
            self.simulation = True

    def send_angles(self, pan, tilt, force=False):
        """Send target angles to ESP32 if changed and interval elapsed."""
        pan = int(round(pan))
        tilt = int(round(tilt))
        now = time.time()

        # Check if enough time elapsed and angle actually changed
        if not force:
            if (now - self.last_send_time) < self.min_send_interval:
                return
            if abs(pan - self.last_sent_pan) < 1 and abs(tilt - self.last_sent_tilt) < 1:
                return

        packet = f"P:{pan},T:{tilt}\n"

        if not self.simulation and self.ser and self.ser.is_open:
            try:
                self.ser.write(packet.encode("ascii"))
                # Read any pending ACK response without blocking
                while self.ser.in_waiting:
                    self.ser.readline()
            except Exception as e:
                print(f"[SERIAL ERROR] Write failed: {e}")

        self.last_sent_pan = pan
        self.last_sent_tilt = tilt
        self.last_send_time = now

    def center(self):
        self.send_angles(90, 85, force=True)

    def close(self):
        if self.ser and self.ser.is_open:
            try:
                self.center()
                time.sleep(0.1)
                self.ser.close()
                print("[SERIAL] Port closed safely.")
            except Exception:
                pass


# ==============================================================================
# FACE DETECTORS
# ==============================================================================
class BaseDetector:
    def detect(self, frame):
        """Returns list of (x1, y1, x2, y2, confidence) tuples."""
        raise NotImplementedError


class YOLODetector(BaseDetector):
    """Ultralytics YOLO Face / Person Detector."""

    def __init__(self, model_path="yolov8n.pt", min_conf=0.45):
        if not HAS_YOLO:
            raise RuntimeError("ultralytics library is not installed.")

        self.min_conf = min_conf
        self.device = "cuda" if (HAS_TORCH and torch.cuda.is_available()) else "cpu"
        print(f"[DETECTOR] Loading YOLO model: {model_path} on {self.device}...")
        self.model = YOLO(model_path)
        self.is_face_model = any("face" in name.lower() for name in self.model.names.values())
        print(f"[DETECTOR] Model loaded. Face-specific model: {self.is_face_model}")

    def detect(self, frame):
        results = self.model(frame, conf=self.min_conf, device=self.device, verbose=False)
        boxes = []
        if not results:
            return boxes

        for r in results:
            for b in r.boxes:
                cls_id = int(b.cls[0].item())
                conf = float(b.conf[0].item())
                x1, y1, x2, y2 = map(int, b.xyxy[0].tolist())

                if self.is_face_model:
                    boxes.append((x1, y1, x2, y2, conf))
                else:
                    # General COCO model: if 'person' (class 0), extract head/face region
                    if cls_id == 0:
                        box_h = y2 - y1
                        face_y2 = y1 + int(box_h * 0.35)  # Upper 35% of person is head
                        boxes.append((x1, y1, x2, face_y2, conf))
        return boxes


class MediaPipeDetector(BaseDetector):
    """Google MediaPipe Face Detector (extremely fast and lightweight)."""

    def __init__(self, min_conf=0.5):
        if not HAS_MEDIAPIPE:
            raise RuntimeError("mediapipe library is not installed.")
        self.detector = mp.solutions.face_detection.FaceDetection(
            model_selection=0,  # 0 for short range (<2m), 1 for full range
            min_detection_confidence=min_conf
        )

    def detect(self, frame):
        h, w = frame.shape[:2]
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = self.detector.process(rgb)
        boxes = []
        if results.detections:
            for det in results.detections:
                conf = det.score[0]
                bbox = det.location_data.relative_bounding_box
                x1 = int(bbox.xmin * w)
                y1 = int(bbox.ymin * h)
                bw = int(bbox.width * w)
                bh = int(bbox.height * h)
                x2 = x1 + bw
                y2 = y1 + bh
                # Clamp within frame bounds
                x1 = max(0, x1)
                y1 = max(0, y1)
                x2 = min(w, x2)
                y2 = min(h, y2)
                boxes.append((x1, y1, x2, y2, conf))
        return boxes


class HaarDetector(BaseDetector):
    """OpenCV Haar Cascade Face Detector (100% offline fallback)."""

    def __init__(self):
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self.cascade = cv2.CascadeClassifier(cascade_path)

    def detect(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = self.cascade.detectMultiScale(
            gray,
            scaleFactor=1.2,
            minNeighbors=5,
            minSize=(40, 40)
        )
        boxes = []
        for (x, y, w, h) in faces:
            boxes.append((x, y, x + w, y + h, 1.0))
        return boxes


# ==============================================================================
# MAIN TRACKER APPLICATION
# ==============================================================================
class FaceTrackerApp:
    def __init__(self, args):
        self.args = args

        # Hardware limits & defaults
        self.pan_min = 0.0
        self.pan_max = 180.0
        self.tilt_min = 25.0    # Prevent camera bracket from ramming lower base
        self.tilt_max = 155.0

        # Current servo positions (floating point for smooth P-controller integration)
        self.current_pan = 90.0
        self.current_tilt = 85.0

        # Tracking state
        self.tracking_enabled = True
        self.invert_pan = args.invert_pan
        self.invert_tilt = args.invert_tilt
        self.kp_pan = args.kp_pan
        self.kp_tilt = args.kp_tilt
        self.deadzone_x = args.deadzone_x
        self.deadzone_y = args.deadzone_y

        # Initialize Serial Controller
        self.serial = ESP32SerialController(
            port=args.port,
            baud=args.baud,
            simulation=args.no_serial
        )
        self.serial.center()

        # Initialize Camera
        print(f"[CAMERA] Opening camera index [{args.cam}]...")
        self.cap = cv2.VideoCapture(args.cam, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            print(f"[ERROR] Could not open camera {args.cam}! Trying default backend...")
            self.cap = cv2.VideoCapture(args.cam)
        if not self.cap.isOpened():
            raise RuntimeError(f"Unable to access camera index {args.cam}.")

        # Request resolution
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)

        # Detectors pool
        self.detectors = {}
        self.available_detectors = []

        # Setup YOLO
        if HAS_YOLO:
            try:
                self.detectors["YOLO"] = YOLODetector(
                    model_path=args.model,
                    min_conf=args.min_conf
                )
                self.available_detectors.append("YOLO")
            except Exception as e:
                print(f"[WARNING] Could not initialize YOLO: {e}")

        # Setup MediaPipe
        if HAS_MEDIAPIPE:
            try:
                self.detectors["MediaPipe"] = MediaPipeDetector(min_conf=args.min_conf)
                self.available_detectors.append("MediaPipe")
            except Exception as e:
                print(f"[WARNING] Could not initialize MediaPipe: {e}")

        # Setup Haar Cascade
        try:
            self.detectors["Haar"] = HaarDetector()
            self.available_detectors.append("Haar")
        except Exception as e:
            print(f"[WARNING] Could not initialize Haar cascade: {e}")

        if not self.available_detectors:
            raise RuntimeError("No face detection backend available!")

        # Select initial detector
        requested = args.detector.upper()
        matched = [d for d in self.available_detectors if d.upper() == requested]
        if matched:
            self.active_detector_name = matched[0]
        else:
            self.active_detector_name = self.available_detectors[0]

        print(f"[DETECTOR] Active detector set to: {self.active_detector_name}")

    def cycle_detector(self):
        """Cycle through available detectors with 'm' key."""
        idx = self.available_detectors.index(self.active_detector_name)
        new_idx = (idx + 1) % len(self.available_detectors)
        self.active_detector_name = self.available_detectors[new_idx]
        print(f"[DETECTOR] Switched to: {self.active_detector_name}")

    def select_primary_face(self, faces, center_x, center_y):
        """Select the target face (largest area / closest to camera)."""
        if not faces:
            return None
        # Sort by bounding box area (w * h) descending
        faces_sorted = sorted(faces, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
        return faces_sorted[0]

    def update_tracking(self, face_box, frame_w, frame_h):
        """Calculate error from frame center and adjust servo angles."""
        if not self.tracking_enabled or face_box is None:
            return 0, 0, False

        x1, y1, x2, y2, _ = face_box
        face_cx = (x1 + x2) / 2.0
        face_cy = (y1 + y2) / 2.0

        center_x = frame_w / 2.0
        center_y = frame_h / 2.0

        # Error vector (pixels)
        err_x = face_cx - center_x
        err_y = face_cy - center_y

        is_centered = (abs(err_x) <= self.deadzone_x) and (abs(err_y) <= self.deadzone_y)

        # Proportional controller adjustments
        if abs(err_x) > self.deadzone_x:
            # Camera on pan servo: when face is right (err_x > 0), camera turns right
            direction_x = -1.0 if self.invert_pan else 1.0
            pan_step = (err_x * self.kp_pan) * direction_x
            self.current_pan += pan_step

        if abs(err_y) > self.deadzone_y:
            # Camera on tilt servo: when face is below center (err_y > 0), camera tilts down
            direction_y = -1.0 if self.invert_tilt else 1.0
            tilt_step = (err_y * self.kp_tilt) * direction_y
            self.current_tilt += tilt_step

        # Clamp angles to hardware safety limits
        self.current_pan = max(self.pan_min, min(self.pan_max, self.current_pan))
        self.current_tilt = max(self.tilt_min, min(self.tilt_max, self.current_tilt))

        # Send over serial
        self.serial.send_angles(self.current_pan, self.current_tilt)

        return int(err_x), int(err_y), is_centered

    def draw_hud(self, frame, faces, primary_face, err_x, err_y, is_centered, fps):
        """Render modern heads-up display overlay."""
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2

        # 1. Optical center crosshair
        cv2.line(frame, (cx - 15, cy), (cx + 15, cy), (120, 120, 120), 1)
        cv2.line(frame, (cx, cy - 15), (cx, cy + 15), (120, 120, 120), 1)

        # 2. Deadzone target box
        dz_color = (0, 220, 0) if is_centered else (70, 70, 70)
        dz_x1 = cx - self.deadzone_x
        dz_y1 = cy - self.deadzone_y
        dz_x2 = cx + self.deadzone_x
        dz_y2 = cy + self.deadzone_y
        cv2.rectangle(frame, (dz_x1, dz_y1), (dz_x2, dz_y2), dz_color, 1)

        # 3. Draw all detected faces
        for (x1, y1, x2, y2, conf) in faces:
            is_target = (primary_face is not None) and (x1 == primary_face[0] and y1 == primary_face[1])
            if is_target:
                box_color = (0, 255, 120) if is_centered else (0, 140, 255)
                thickness = 2
            else:
                box_color = (150, 150, 150)
                thickness = 1

            # Bounding box
            cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, thickness)

            # Target reticle on primary face
            if is_target:
                fcx = (x1 + x2) // 2
                fcy = (y1 + y2) // 2
                cv2.circle(frame, (fcx, fcy), 4, box_color, -1)
                # Tracking vector arrow
                cv2.arrowedLine(frame, (cx, cy), (fcx, fcy), box_color, 2, tipLength=0.15)
                # Label tag
                label = f"TARGET {conf*100:.0f}%" if conf <= 1.0 else "TARGET"
                cv2.putText(frame, label, (x1, max(20, y1 - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, box_color, 1)

        # 4. Top Telemetry Bar (Translucent)
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, 42), (20, 20, 20), -1)
        # Bottom Instructions Bar
        cv2.rectangle(overlay, (0, h - 30), (w, h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)

        # Telemetry Texts
        port_label = "SIMULATION" if self.serial.simulation else f"ESP32:{self.serial.port}"
        status_color = (0, 200, 255) if self.serial.simulation else (0, 255, 0)

        pan_val = int(self.current_pan)
        tilt_val = int(self.current_tilt)

        t1 = f"PORT: {port_label}"
        t2 = f"DETECTOR: {self.active_detector_name}"
        t3 = f"PAN: {pan_val}deg | TILT: {tilt_val}deg"
        t4 = f"FPS: {fps:.1f}"

        cv2.putText(frame, t1, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, status_color, 1)
        cv2.putText(frame, t2, (180, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)
        cv2.putText(frame, t3, (380, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.putText(frame, t4, (w - 110, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 120), 1)

        # Tracking state indicators
        if not self.tracking_enabled:
            cv2.putText(frame, "[TRACKING PAUSED]", (cx - 90, 70),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        elif is_centered:
            cv2.putText(frame, "LOCKED ON TARGET", (cx - 75, 70),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 120), 2)

        # Bottom Hotkeys Bar
        inv_str = f"INV: {'P' if self.invert_pan else ''}{'T' if self.invert_tilt else ''}"
        if not self.invert_pan and not self.invert_tilt:
            inv_str = "INV: NONE"
        hint = f"[Q] Quit  [C] Center  [SPACE] Pause  [I] {inv_str}  [M] Model  Kp:{self.kp_pan:.2f}"
        cv2.putText(frame, hint, (15, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)

    def run(self):
        print("\n" + "=" * 65)
        print("Real-Time Face Tracking System Started!")
        print("  - Focus the camera window to use keyboard shortcuts.")
        print("  - Press [C] to center servos, [SPACE] to pause, [Q] to quit.")
        print("=" * 65 + "\n")

        prev_time = time.time()
        fps = 30.0

        try:
            while True:
                ret, frame = self.cap.read()
                if not ret:
                    print("[WARNING] Could not read camera frame.")
                    time.sleep(0.01)
                    continue

                # Mirror frame horizontally so user movement is intuitive
                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]

                # Run active detector
                detector = self.detectors[self.active_detector_name]
                faces = detector.detect(frame)

                # Select primary target face (closest/largest)
                primary_face = self.select_primary_face(faces, w // 2, h // 2)

                # Update tracking & servo control
                err_x, err_y, is_centered = self.update_tracking(primary_face, w, h)

                # Calculate real-time FPS
                now = time.time()
                dt = now - prev_time
                prev_time = now
                if dt > 0:
                    fps = 0.9 * fps + 0.1 * (1.0 / dt)

                # Render HUD
                self.draw_hud(frame, faces, primary_face, err_x, err_y, is_centered, fps)

                # Show window
                cv2.imshow("ESP32 Pan-Tilt AI Face Tracker", frame)

                # Handle hotkeys
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q') or key == 27:  # 'q' or ESC
                    break
                elif key == ord('c') or key == ord('C'):
                    self.current_pan = 90.0
                    self.current_tilt = 85.0
                    self.serial.center()
                    print("[USER] Servos centered.")
                elif key == 32:  # SPACE
                    self.tracking_enabled = not self.tracking_enabled
                    print(f"[USER] Tracking {'resumed' if self.tracking_enabled else 'paused'}.")
                elif key == ord('i') or key == ord('I'):
                    # Cycle through inversion states: None -> Pan -> Tilt -> Both
                    if not self.invert_pan and not self.invert_tilt:
                        self.invert_pan = True
                    elif self.invert_pan and not self.invert_tilt:
                        self.invert_pan = False
                        self.invert_tilt = True
                    elif not self.invert_pan and self.invert_tilt:
                        self.invert_pan = True
                    else:
                        self.invert_pan = False
                        self.invert_tilt = False
                    print(f"[USER] Inversion: Pan={self.invert_pan}, Tilt={self.invert_tilt}")
                elif key == ord('m') or key == ord('M'):
                    self.cycle_detector()
                elif key == ord('+') or key == ord('='):
                    self.kp_pan = min(0.20, self.kp_pan + 0.01)
                    self.kp_tilt = min(0.20, self.kp_tilt + 0.01)
                    print(f"[USER] Tracking speed Kp increased to: {self.kp_pan:.2f}")
                elif key == ord('-') or key == ord('_'):
                    self.kp_pan = max(0.01, self.kp_pan - 0.01)
                    self.kp_tilt = max(0.01, self.kp_tilt - 0.01)
                    print(f"[USER] Tracking speed Kp decreased to: {self.kp_pan:.2f}")

        finally:
            print("\nShutting down tracker...")
            self.serial.close()
            self.cap.release()
            cv2.destroyAllWindows()
            print("Cleanup complete. Goodbye!")


# ==============================================================================
# ENTRY POINT
# ==============================================================================
def main():
    parser = argparse.ArgumentParser(description="AI Face Tracking Pan-Tilt Controller")
    parser.add_argument("--port", type=str, default=None,
                        help="Serial COM port for ESP32 (e.g. COM3). Auto-detected if omitted.")
    parser.add_argument("--baud", type=int, default=115200,
                        help="Serial baud rate (default: 115200)")
    parser.add_argument("--cam", type=int, default=0,
                        help="USB Camera index (default: 0)")
    parser.add_argument("--detector", type=str, default="yolo",
                        choices=["yolo", "mediapipe", "haar"],
                        help="Face detector to use (default: yolo)")
    parser.add_argument("--model", type=str, default="yolov8n.pt",
                        help="YOLO model path (e.g. yolov8n-face.pt or yolov8n.pt)")
    parser.add_argument("--min-conf", type=float, default=0.5,
                        help="Minimum detection confidence threshold (default: 0.5)")
    parser.add_argument("--width", type=int, default=640,
                        help="Camera capture width (default: 640)")
    parser.add_argument("--height", type=int, default=480,
                        help="Camera capture height (default: 480)")
    parser.add_argument("--kp-pan", type=float, default=0.045,
                        help="Proportional gain for Pan servo (default: 0.045)")
    parser.add_argument("--kp-tilt", type=float, default=0.040,
                        help="Proportional gain for Tilt servo (default: 0.040)")
    parser.add_argument("--deadzone-x", type=int, default=35,
                        help="Horizontal deadzone radius in pixels (default: 35)")
    parser.add_argument("--deadzone-y", type=int, default=28,
                        help="Vertical deadzone radius in pixels (default: 28)")
    parser.add_argument("--invert-pan", action="store_true",
                        help="Invert Pan servo movement direction")
    parser.add_argument("--invert-tilt", action="store_true",
                        help="Invert Tilt servo movement direction")
    parser.add_argument("--no-serial", action="store_true",
                        help="Force simulation mode without connecting to ESP32")

    args = parser.parse_args()

    try:
        app = FaceTrackerApp(args)
        app.run()
    except Exception as e:
        print(f"\n[FATAL ERROR] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
