import argparse
import os
import sys
import time
import zipfile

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


# Serial and servo settings
BAUD_RATE = 115200
PAN_MIN, PAN_MAX, PAN_INIT = 0, 180, 90
TILT_MIN, TILT_MAX, TILT_INIT = 20, 160, 85


# Find the ESP32 COM port
def find_esp32_port():
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        return None
    for port in ports:
        description = (port.description or "").lower()
        if any(chip in description for chip in ("cp210", "ch340", "usb-serial", "ftdi", "uart", "esp32")):
            return port.device
    return ports[0].device


# Build the serial command for the ESP32
def format_angle_packet(pan, tilt):
    return f"P:{int(round(pan))},T:{int(round(tilt))}\n"


# Serial connection to the ESP32
class ESP32SerialController:
    def __init__(self, port=None, baud=BAUD_RATE, simulation=False):
        self.simulation = simulation
        self.port = port
        self.baud = baud
        self.ser = None
        self.last_sent_pan = -1
        self.last_sent_tilt = -1
        self.last_send_time = 0.0
        self.min_send_interval = 0.035

        if not self.simulation:
            self._connect()

    # Open the serial port
    def _connect(self):
        if not self.port:
            self.port = find_esp32_port()

        if not self.port:
            print("[INFO] No ESP32 serial port detected. Running in SIMULATION MODE.")
            self.simulation = True
            return

        try:
            print(f"[SERIAL] Connecting to ESP32 on {self.port} at {self.baud} baud...")
            self.ser = serial.Serial(self.port, self.baud, timeout=0.05)
            time.sleep(1.8)

            # Read the startup messages
            while self.ser.in_waiting:
                boot_line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                if boot_line:
                    print(f"  [ESP32] {boot_line}")
            print(f"[SERIAL] Connected successfully to {self.port}!\n")
        except serial.SerialException as e:
            print(f"[WARNING] Could not open {self.port}: {e}")
            if "Permission denied" in str(e) and sys.platform.startswith("linux"):
                print("[HINT] Run: sudo usermod -aG dialout $USER  (then log out and back in)")
            print("[INFO] Falling back to SIMULATION MODE (camera HUD will preview angles).")
            self.simulation = True

    # Send pan and tilt angles
    def send_angles(self, pan, tilt, force=False):
        pan = int(round(pan))
        tilt = int(round(tilt))
        now = time.time()

        # Skip if sending too fast or nothing changed meaningfully.
        # 2-degree hysteresis stops 1-degree back-and-forth servo hunting (shake).
        if not force:
            if (now - self.last_send_time) < self.min_send_interval:
                return
            if abs(pan - self.last_sent_pan) < 2 and abs(tilt - self.last_sent_tilt) < 2:
                return

        packet = format_angle_packet(pan, tilt)

        if not self.simulation and self.ser and self.ser.is_open:
            try:
                self.ser.write(packet.encode("ascii"))
                while self.ser.in_waiting:
                    self.ser.readline()
            except Exception as e:
                print(f"[SERIAL ERROR] Write failed: {e}")

        self.last_sent_pan = pan
        self.last_sent_tilt = tilt
        self.last_send_time = now

    # Move servos to center
    def center(self):
        self.send_angles(PAN_INIT, TILT_INIT, force=True)

    # Close the serial port
    def close(self):
        if self.ser and self.ser.is_open:
            try:
                self.center()
                time.sleep(0.1)
                self.ser.close()
                print("[SERIAL] Port closed safely.")
            except Exception:
                pass


# Base face detector
class BaseDetector:
    def detect(self, frame):
        raise NotImplementedError


# Check that a model file is valid
def is_valid_checkpoint(path):
    try:
        return os.path.isfile(path) and zipfile.is_zipfile(path)
    except OSError:
        return False


# Find the model file
def resolve_model_path(model_path):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = []
    if model_path:
        candidates.append(model_path)
        if not os.path.isabs(model_path):
            candidates.append(os.path.join(script_dir, model_path))
    else:
        candidates.extend([
            os.path.join(script_dir, "yolov8n-face.pt"),
            os.path.join(script_dir, "yolov8n.pt"),
        ])
    for path in candidates:
        if is_valid_checkpoint(path):
            return path
        if os.path.isfile(path):
            print(f"[WARNING] Ignoring corrupted model file: {path}")
    return None


# Camera backends for the current OS (MSMF last: it often opens then fails to grab)
def get_camera_backends():
    if sys.platform.startswith("win"):
        return (("DSHOW", cv2.CAP_DSHOW), ("ANY", cv2.CAP_ANY), ("MSMF", cv2.CAP_MSMF))
    if sys.platform.startswith("linux"):
        return (("V4L2", cv2.CAP_V4L2),)
    return (("ANY", cv2.CAP_ANY),)


# Open one backend and wait a few frames so the camera can warm up
def try_open_backend(index, backend, width=None, height=None, read_attempts=5):
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap.release()
        return None
    if width is not None and height is not None:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    for _ in range(read_attempts):
        ok, _frame = cap.read()
        if ok:
            return cap
        time.sleep(0.1)
    cap.release()
    time.sleep(0.2)
    return None


# Show camera name when available
def get_camera_name(index):
    if sys.platform.startswith("linux"):
        try:
            with open(f"/sys/class/video4linux/video{index}/name", "r") as f:
                return f.read().strip()
        except OSError:
            pass
    return f"Camera {index}"


# List connected cameras
def detect_cameras(max_index=4):
    cameras = []
    for index in range(max_index):
        # Skip Linux metadata nodes
        if sys.platform.startswith("linux"):
            try:
                with open(f"/sys/class/video4linux/video{index}/index", "r") as f:
                    if f.read().strip() != "0":
                        continue
            except OSError:
                continue

        # Retry the primary camera; probe other indices quickly
        cap = open_camera(index, 640, 480, attempts=3 if index == 0 else 1, verbose=False)
        if cap is not None:
            cap.release()
            time.sleep(0.15)
            cameras.append(index)
    return cameras


# Choose a camera when more than one is available
def choose_camera(cam_arg=None):
    if cam_arg is not None:
        return cam_arg

    cameras = detect_cameras()
    if not cameras:
        print("[WARNING] No camera detected. Trying camera index 0...")
        return 0
    if len(cameras) == 1:
        print(f"[CAMERA] Found camera index {cameras[0]}.")
        return cameras[0]

    print("[CAMERA] Available cameras:")
    for cam in cameras:
        print(f"  [{cam}] {get_camera_name(cam)}")
    while True:
        choice = input(f"Select camera [{cameras[0]}]: ").strip()
        if not choice:
            return cameras[0]
        try:
            selected = int(choice)
            if selected in cameras:
                return selected
        except ValueError:
            pass
        print("Invalid choice. Available: " + ", ".join(str(c) for c in cameras))


# Open the webcam with fallback backends
def open_camera(index, width, height, attempts=3, verbose=True):
    backends = get_camera_backends()
    for attempt in range(1, attempts + 1):
        for _name, backend in backends:
            cap = try_open_backend(index, backend, width, height, read_attempts=5)
            if cap is not None:
                return cap
            time.sleep(0.1)
        if verbose:
            print(f"  [CAMERA] Attempt {attempt}/{attempts} failed for camera {index}, retrying...")
        time.sleep(0.6)
    return None


# YOLO face detector
class YOLODetector(BaseDetector):
    def __init__(self, model_path=None, min_conf=0.45):
        if not HAS_YOLO:
            raise RuntimeError("ultralytics library is not installed.")

        model_path = resolve_model_path(model_path)
        if model_path is None:
            raise RuntimeError("no valid YOLO model file found.")

        self.min_conf = min_conf
        self.device = "cuda" if (HAS_TORCH and torch.cuda.is_available()) else "cpu"
        print(f"[DETECTOR] Loading YOLO model: {model_path} on {self.device}...")
        self.model = YOLO(model_path)
        self.is_face_model = any("face" in name.lower() for name in self.model.names.values())
        print(f"[DETECTOR] Model loaded. Face-specific model: {self.is_face_model}")

    # Detect faces in a frame
    def detect(self, frame):
        results = self.model(frame, conf=self.min_conf, device=self.device, verbose=False)
        boxes = []
        if not results:
            return boxes

        for result in results:
            for box in result.boxes:
                cls_id = int(box.cls[0].item())
                conf = float(box.conf[0].item())
                x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())

                if self.is_face_model:
                    boxes.append((x1, y1, x2, y2, conf))
                else:
                    # Use the upper part of a person box as the face
                    if cls_id == 0:
                        box_h = y2 - y1
                        face_y2 = y1 + int(box_h * 0.35)
                        boxes.append((x1, y1, x2, face_y2, conf))
        return boxes


# MediaPipe face detector
class MediaPipeDetector(BaseDetector):
    def __init__(self, min_conf=0.5):
        if not HAS_MEDIAPIPE:
            raise RuntimeError("mediapipe library is not installed.")
        self.detector = mp.solutions.face_detection.FaceDetection(
            model_selection=0,
            min_detection_confidence=min_conf
        )

    # Detect faces in a frame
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
                x1 = max(0, x1)
                y1 = max(0, y1)
                x2 = min(w, x2)
                y2 = min(h, y2)
                boxes.append((x1, y1, x2, y2, conf))
        return boxes


# Haar cascade face detector
class HaarDetector(BaseDetector):
    def __init__(self):
        if not hasattr(cv2, "CascadeClassifier"):
            raise RuntimeError("Haar cascade is missing in this OpenCV version; install ultralytics or mediapipe")
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self.cascade = cv2.CascadeClassifier(cascade_path)
        if self.cascade.empty():
            raise RuntimeError("Haar cascade file is missing")

    # Detect faces in a frame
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


# Main face tracking app
class FaceTrackerApp:
    def __init__(self, args):
        self.args = args

        # Servo limits
        self.pan_min = float(PAN_MIN)
        self.pan_max = float(PAN_MAX)
        self.tilt_min = max(float(TILT_MIN), 25.0)
        self.tilt_max = min(float(TILT_MAX), 155.0)

        # Current servo positions
        self.current_pan = float(PAN_INIT)
        self.current_tilt = float(TILT_INIT)

        # Smoothing and jitter control
        self.smooth_alpha = args.smooth
        self.smooth_err_x = 0.0
        self.smooth_err_y = 0.0
        self.was_centered = True
        self.max_step_deg = 1.2
        self.pan_vel = 0.0
        self.tilt_vel = 0.0

        # Camera flip mode
        self.flip_code = {"none": None, "h": 1, "v": 0, "both": -1}[args.flip]

        # Tracking settings
        self.tracking_enabled = True
        self.invert_pan = args.invert_pan
        self.invert_tilt = args.invert_tilt
        self.kp_pan = args.kp_pan
        self.kp_tilt = args.kp_tilt
        self.deadzone_x = args.deadzone_x
        self.deadzone_y = args.deadzone_y

        # Connect to ESP32
        self.serial = ESP32SerialController(
            port=args.port,
            baud=args.baud,
            simulation=args.no_serial
        )
        self.serial.center()

        # Select and open the camera
        cam_index = choose_camera(args.cam)
        print(f"[CAMERA] Opening camera index [{cam_index}]...")
        self.cap = open_camera(cam_index, args.width, args.height)
        if self.cap is None:
            # Try other camera indexes
            for idx in range(4):
                if idx == cam_index:
                    continue
                print(f"  [CAMERA] Trying camera index {idx}...")
                self.cap = open_camera(idx, args.width, args.height)
                if self.cap is not None:
                    print(f"  [CAMERA] Using camera index {idx} instead.")
                    break
        if self.cap is None:
            raise RuntimeError(f"Unable to access camera index {cam_index}. "
                               "Close other apps using the webcam (Camera, Teams, browser) and check Windows privacy settings.")
        print(f"[CAMERA] Opened successfully. Image flip mode: {args.flip}")

        # Create available detectors
        self.detectors = {}
        self.available_detectors = []

        # YOLO detector
        if HAS_YOLO:
            try:
                self.detectors["YOLO"] = YOLODetector(
                    model_path=args.model,
                    min_conf=args.min_conf
                )
                self.available_detectors.append("YOLO")
            except Exception as e:
                print(f"[WARNING] Could not initialize YOLO: {e}")

        # MediaPipe detector
        if HAS_MEDIAPIPE:
            try:
                self.detectors["MediaPipe"] = MediaPipeDetector(min_conf=args.min_conf)
                self.available_detectors.append("MediaPipe")
            except Exception as e:
                print(f"[WARNING] Could not initialize MediaPipe: {e}")

        # Haar detector
        try:
            self.detectors["Haar"] = HaarDetector()
            self.available_detectors.append("Haar")
        except Exception as e:
            print(f"[WARNING] Could not initialize Haar cascade: {e}")

        if not self.available_detectors:
            raise RuntimeError("No face detection backend available!")

        # Pick the starting detector
        requested = args.detector.upper()
        matched = [d for d in self.available_detectors if d.upper() == requested]
        if matched:
            self.active_detector_name = matched[0]
        else:
            self.active_detector_name = self.available_detectors[0]

        print(f"[DETECTOR] Active detector set to: {self.active_detector_name}")

    # Switch to the next detector
    def cycle_detector(self):
        idx = self.available_detectors.index(self.active_detector_name)
        new_idx = (idx + 1) % len(self.available_detectors)
        self.active_detector_name = self.available_detectors[new_idx]
        print(f"[DETECTOR] Switched to: {self.active_detector_name}")

    # Pick the largest face
    @staticmethod
    def select_primary_face(faces):
        if not faces:
            return None
        return max(faces, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))

    # Update servo position from the face box
    def update_tracking(self, face_box, frame_w, frame_h):
        if not self.tracking_enabled or face_box is None:
            return False

        x1, y1, x2, y2, _ = face_box
        face_cx = (x1 + x2) / 2.0
        face_cy = (y1 + y2) / 2.0
        center_x = frame_w / 2.0
        center_y = frame_h / 2.0

        # Error from frame center
        err_x = face_cx - center_x
        err_y = face_cy - center_y

        # Smooth the error
        a = self.smooth_alpha
        self.smooth_err_x = a * err_x + (1.0 - a) * self.smooth_err_x
        self.smooth_err_y = a * err_y + (1.0 - a) * self.smooth_err_y
        sx = self.smooth_err_x
        sy = self.smooth_err_y

        # Add hysteresis when already centered
        hyst_x = 10.0 if self.was_centered else 0.0
        hyst_y = 8.0 if self.was_centered else 0.0
        is_centered = (abs(sx) <= self.deadzone_x + hyst_x) and (abs(sy) <= self.deadzone_y + hyst_y)

        # Adaptive pan control: fast when face is far, very slow/braked near center
        if abs(sx) > self.deadzone_x + hyst_x:
            direction_x = 1.0 if self.invert_pan else -1.0
            ratio_x = min(1.0, (abs(sx) - self.deadzone_x) / (self.deadzone_x * 4.0))
            kp_eff_x = self.kp_pan * (0.4 + 3.0 * ratio_x)
            max_step_x = 0.25 + 3.0 * ratio_x
            vel_alpha_x = 0.15 + 0.55 * ratio_x
            target_step = (sx * kp_eff_x) * direction_x
            if target_step * self.pan_vel < 0:
                self.pan_vel *= 0.25  # brake hard on direction reversal (anti-overshoot)
            self.pan_vel = (1.0 - vel_alpha_x) * self.pan_vel + vel_alpha_x * target_step
            pan_step = max(-max_step_x, min(max_step_x, self.pan_vel))
            if abs(pan_step) < 0.25:
                pan_step = 0.0
            self.current_pan += pan_step
        else:
            self.pan_vel *= 0.25

        # Adaptive tilt control: fast when face is far, very slow/braked near center
        if abs(sy) > self.deadzone_y + hyst_y:
            direction_y = -1.0 if self.invert_tilt else 1.0
            ratio_y = min(1.0, (abs(sy) - self.deadzone_y) / (self.deadzone_y * 4.0))
            kp_eff_y = self.kp_tilt * (0.4 + 3.0 * ratio_y)
            max_step_y = 0.25 + 3.0 * ratio_y
            vel_alpha_y = 0.15 + 0.55 * ratio_y
            target_step = (sy * kp_eff_y) * direction_y
            if target_step * self.tilt_vel < 0:
                self.tilt_vel *= 0.25  # brake hard on direction reversal (anti-overshoot)
            self.tilt_vel = (1.0 - vel_alpha_y) * self.tilt_vel + vel_alpha_y * target_step
            tilt_step = max(-max_step_y, min(max_step_y, self.tilt_vel))
            if abs(tilt_step) < 0.25:
                tilt_step = 0.0
            self.current_tilt += tilt_step
        else:
            self.tilt_vel *= 0.25

        self.was_centered = is_centered

        # Keep angles inside safe limits
        self.current_pan = max(self.pan_min, min(self.pan_max, self.current_pan))
        self.current_tilt = max(self.tilt_min, min(self.tilt_max, self.current_tilt))

        # Send angles to ESP32
        self.serial.send_angles(self.current_pan, self.current_tilt)
        return is_centered

    # Draw the camera overlay
    def draw_hud(self, frame, faces, primary_face, is_centered, fps, full=False):
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2

        if full:
            # Center crosshair
            cv2.line(frame, (cx - 15, cy), (cx + 15, cy), (120, 120, 120), 1)
            cv2.line(frame, (cx, cy - 15), (cx, cy + 15), (120, 120, 120), 1)

            # Deadzone box
            dz_color = (0, 220, 0) if is_centered else (70, 70, 70)
            cv2.rectangle(
                frame,
                (cx - self.deadzone_x, cy - self.deadzone_y),
                (cx + self.deadzone_x, cy + self.deadzone_y),
                dz_color,
                1,
            )

        # Face boxes
        for (x1, y1, x2, y2, conf) in faces:
            is_target = (primary_face is not None) and (x1 == primary_face[0] and y1 == primary_face[1])
            if is_target:
                box_color = (0, 255, 120) if is_centered else (0, 140, 255)
                thickness = 2
            else:
                box_color = (150, 150, 150)
                thickness = 1

            cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, thickness)

            # Target marker
            if is_target:
                fcx = (x1 + x2) // 2
                fcy = (y1 + y2) // 2
                cv2.circle(frame, (fcx, fcy), 4, box_color, -1)
                cv2.arrowedLine(frame, (cx, cy), (fcx, fcy), box_color, 2, tipLength=0.15)
                if full:
                    label = f"TARGET {conf * 100:.0f}%" if conf <= 1.0 else "TARGET"
                    cv2.putText(frame, label, (x1, max(20, y1 - 8)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, box_color, 1)

        if not full:
            return

        # Top and bottom bars
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, 42), (20, 20, 20), -1)
        cv2.rectangle(overlay, (0, h - 30), (w, h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)

        # Top status text
        port_label = "SIMULATION" if self.serial.simulation else f"ESP32:{self.serial.port}"
        status_color = (0, 200, 255) if self.serial.simulation else (0, 255, 0)
        pan_val = int(self.current_pan)
        tilt_val = int(self.current_tilt)

        cv2.putText(frame, f"PORT: {port_label}", (12, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, status_color, 1)
        cv2.putText(frame, f"DETECTOR: {self.active_detector_name}", (180, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)
        cv2.putText(frame, f"PAN: {pan_val}deg | TILT: {tilt_val}deg", (380, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.putText(frame, f"FPS: {fps:.1f}", (w - 110, 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 120), 1)

        # Tracking state
        if not self.tracking_enabled:
            cv2.putText(frame, "[TRACKING PAUSED]", (cx - 90, 70),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        elif is_centered:
            cv2.putText(frame, "LOCKED ON TARGET", (cx - 75, 70),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 120), 2)

        # Hotkey help
        inv_str = f"INV: {'P' if self.invert_pan else ''}{'T' if self.invert_tilt else ''}"
        if not self.invert_pan and not self.invert_tilt:
            inv_str = "INV: NONE"
        hint = f"[Q] Quit  [C] Center  [SPACE] Pause  [I] {inv_str}  [M] Model  Kp:{self.kp_pan:.2f}"
        cv2.putText(frame, hint, (15, h - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)

    # Main tracking loop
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

                # Flip the camera image if needed
                if self.flip_code is not None:
                    frame = cv2.flip(frame, self.flip_code)
                h, w = frame.shape[:2]

                # Detect faces
                detector = self.detectors[self.active_detector_name]
                faces = detector.detect(frame)

                # Pick the main face
                primary_face = self.select_primary_face(faces)

                # Move servos toward the face
                is_centered = self.update_tracking(primary_face, w, h)

                # Calculate FPS
                now = time.time()
                dt = now - prev_time
                prev_time = now
                if dt > 0:
                    fps = 0.9 * fps + 0.1 * (1.0 / dt)

                # Always draw face box + target arrow; --hud adds full telemetry
                self.draw_hud(frame, faces, primary_face, is_centered, fps, full=self.args.hud)
                cv2.imshow("ESP32 Pan-Tilt AI Face Tracker", frame)

                # Handle keyboard shortcuts
                key = cv2.waitKey(1) & 0xFF
                if key == ord('q') or key == 27:
                    break
                elif key == ord('c') or key == ord('C'):
                    self.current_pan = float(PAN_INIT)
                    self.current_tilt = float(TILT_INIT)
                    self.serial.center()
                    print("[USER] Servos centered.")
                elif key == 32:
                    self.tracking_enabled = not self.tracking_enabled
                    print(f"[USER] Tracking {'resumed' if self.tracking_enabled else 'paused'}.")
                elif key == ord('i') or key == ord('I'):
                    # Cycle inversion: none -> pan -> tilt -> both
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


# Command line entry point
def main():
    parser = argparse.ArgumentParser(description="AI Face Tracking Pan-Tilt Controller")
    parser.add_argument("--port", type=str, default=None,
                        help="Serial COM port for ESP32 (e.g. COM3). Auto-detected if omitted.")
    parser.add_argument("--baud", type=int, default=BAUD_RATE,
                        help=f"Serial baud rate (default: {BAUD_RATE})")
    parser.add_argument("--cam", type=int, default=None,
                        help="Camera index (default: ask when multiple cameras are found)")
    parser.add_argument("--detector", type=str, default="yolo",
                        choices=["yolo", "mediapipe", "haar"],
                        help="Face detector to use (default: yolo)")
    parser.add_argument("--model", type=str, default=None,
                        help="YOLO model path (default: yolov8n-face.pt in this folder)")
    parser.add_argument("--min-conf", type=float, default=0.5,
                        help="Minimum detection confidence threshold (default: 0.5)")
    parser.add_argument("--width", type=int, default=640,
                        help="Camera capture width (default: 640)")
    parser.add_argument("--height", type=int, default=480,
                        help="Camera capture height (default: 480)")
    parser.add_argument("--kp-pan", type=float, default=0.025,
                        help="Proportional gain for Pan servo (default: 0.025)")
    parser.add_argument("--kp-tilt", type=float, default=0.025,
                        help="Proportional gain for Tilt servo (default: 0.025)")
    parser.add_argument("--deadzone-x", type=int, default=55,
                        help="Horizontal deadzone radius in pixels (default: 55)")
    parser.add_argument("--deadzone-y", type=int, default=35,
                        help="Vertical deadzone radius in pixels (default: 35)")
    parser.add_argument("--smooth", type=float, default=0.30,
                        help="Error smoothing 0.1=smooth/slow, 1.0=raw/fast (default: 0.30)")
    parser.add_argument("--flip", type=str, default="both",
                        choices=["none", "h", "v", "both"],
                        help="Camera orientation: none, h=mirror, v=vertical, both=180deg (default: both)")
    parser.add_argument("--invert-pan", action="store_true",
                        help="Invert Pan servo movement direction")
    parser.add_argument("--invert-tilt", action="store_true",
                        help="Invert Tilt servo movement direction")
    parser.add_argument("--no-serial", action="store_true",
                        help="Force simulation mode without connecting to ESP32")
    parser.add_argument("--hud", action="store_true",
                        help="Show tracking boxes/text overlay (default: clean camera view)")

    args = parser.parse_args()

    try:
        app = FaceTrackerApp(args)
        app.run()
    except Exception as e:
        print(f"\n[FATAL ERROR] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
