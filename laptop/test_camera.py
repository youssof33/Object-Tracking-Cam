"""
Webcam Diagnostic Tool
======================
Lists available camera indices on Windows and displays video stream
to confirm camera alignment and resolution.

Usage:
    python test_camera.py
    python test_camera.py --cam 0
"""

import cv2
import argparse


def test_cameras():
    print("Scanning available camera indices (0 to 3)...")
    available = []
    for idx in range(4):
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        if cap.isOpened():
            ret, frame = cap.read()
            if ret:
                h, w = frame.shape[:2]
                available.append((idx, w, h))
            cap.release()
    return available


def main():
    parser = argparse.ArgumentParser(description="Test USB Camera Feed")
    parser.add_argument("--cam", type=int, default=0, help="Camera index to open (default 0)")
    args = parser.parse_args()

    cams = test_cameras()
    if not cams:
        print("[ERROR] No USB cameras detected! Check your camera cable and Windows privacy settings.")
        return

    print("Detected Cameras:")
    for idx, w, h in cams:
        print(f"  Camera Index [{idx}]: Resolution {w}x{h}")

    selected_cam = args.cam
    print(f"\nOpening Camera [{selected_cam}]... Press 'q' or 'ESC' to exit.")
    cap = cv2.VideoCapture(selected_cam, cv2.CAP_DSHOW)
    if not cap.isOpened():
        print(f"[ERROR] Could not open camera {selected_cam}!")
        return

    while True:
        ret, frame = cap.read()
        if not ret:
            print("[WARNING] Failed to grab frame!")
            break

        # Draw crosshair to show optical center
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2
        cv2.line(frame, (cx - 20, cy), (cx + 20, cy), (0, 255, 0), 2)
        cv2.line(frame, (cx, cy - 20), (cx, cy + 20), (0, 255, 0), 2)

        cv2.putText(frame, f"Cam {selected_cam} | Res: {w}x{h} | Press 'q' to quit",
                    (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

        cv2.imshow(f"Camera Diagnostic (Cam {selected_cam})", frame)
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q') or key == 27:
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
