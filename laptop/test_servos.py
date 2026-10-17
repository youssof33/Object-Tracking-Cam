"""
Standalone Servo & Serial Tester for ESP32 Pan-Tilt Mechanism
============================================================
Run this script to verify your ESP32 COM port and test SG90 servos
without needing the webcam or AI model.

Usage:
    python test_servos.py
    python test_servos.py --port COM3
"""

import sys
import time
import argparse
import serial
import serial.tools.list_ports


def find_esp32_port():
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        return None
    for p in ports:
        desc = (p.description or "").lower()
        # Common ESP32 USB-to-UART chips: CH340, CP2102, FTDI, USB Serial
        if any(chip in desc for chip in ["cp210", "ch340", "usb-serial", "ftdi", "uart", "esp32"]):
            return p.device
    # Default to first available port
    return ports[0].device


def interactive_test(ser):
    print("\n" + "=" * 60)
    print("ESP32 Pan-Tilt Interactive Servo Test")
    print("=" * 60)
    print("Commands:")
    print("  c           : Center both servos (Pan=90, Tilt=85)")
    print("  sweep       : Sweep Pan and Tilt through their full ranges")
    print("  <pan>,<tilt>: Send exact angles (e.g. 90,85 or 120,60)")
    print("  q           : Quit test")
    print("=" * 60 + "\n")

    # Send center first
    ser.write(b"P:90,T:85\n")
    time.sleep(0.1)

    while True:
        try:
            cmd = input("Enter command (or Pan,Tilt): ").strip()
            if not cmd:
                continue
            if cmd.lower() in ["q", "quit", "exit"]:
                break
            elif cmd.lower() in ["c", "center"]:
                print("Centering servos to (90, 85)...")
                ser.write(b"P:90,T:85\n")
            elif cmd.lower() == "sweep":
                print("\nSweeping Pan servo (45 -> 135 -> 90)...")
                for p in range(45, 140, 5):
                    ser.write(f"P:{p},T:85\n".encode())
                    time.sleep(0.05)
                for p in range(135, 40, -5):
                    ser.write(f"P:{p},T:85\n".encode())
                    time.sleep(0.05)
                ser.write(b"P:90,T:85\n")
                time.sleep(0.3)

                print("Sweeping Tilt servo (45 -> 120 -> 85)...")
                for t in range(45, 125, 5):
                    ser.write(f"P:90,T:{t}\n".encode())
                    time.sleep(0.05)
                for t in range(120, 40, -5):
                    ser.write(f"P:90,T:{t}\n".encode())
                    time.sleep(0.05)
                ser.write(b"P:90,T:85\n")
                print("Sweep complete!\n")
            else:
                parts = cmd.replace(" ", ",").split(",")
                if len(parts) == 2:
                    p = int(parts[0])
                    t = int(parts[1])
                    p = max(0, min(180, p))
                    t = max(20, min(160, t))
                    packet = f"P:{p},T:{t}\n"
                    ser.write(packet.encode())
                    print(f"Sent: {packet.strip()}")
                else:
                    print("Invalid format! Use: <pan>,<tilt> (e.g. 90,85)")

            # Check for ESP32 response
            time.sleep(0.05)
            while ser.in_waiting:
                resp = ser.readline().decode("utf-8", errors="ignore").strip()
                if resp:
                    print(f"  [ESP32] -> {resp}")

        except ValueError:
            print("Invalid input numbers! Please enter integers like '90,85'")
        except KeyboardInterrupt:
            break


def main():
    parser = argparse.ArgumentParser(description="Test ESP32 Pan-Tilt Servos over Serial")
    parser.add_argument("--port", type=str, default=None, help="Serial COM port (e.g. COM3)")
    parser.add_argument("--baud", type=int, default=115200, help="Baud rate (default 115200)")
    args = parser.parse_args()

    port = args.port or find_esp32_port()

    if not port:
        print("\n[ERROR] No COM ports found!")
        print("Please plug your ESP32 into your laptop via USB and check Device Manager.")
        sys.exit(1)

    print(f"\nConnecting to ESP32 on port {port} at {args.baud} baud...")
    try:
        ser = serial.Serial(port, args.baud, timeout=1.0)
        time.sleep(2.0)  # Allow ESP32 time to reboot upon DTR reset
        print(f"[SUCCESS] Connected to {port}!\n")

        # Flush startup garbage
        while ser.in_waiting:
            msg = ser.readline().decode("utf-8", errors="ignore").strip()
            if msg:
                print(f"  [ESP32 Boot] {msg}")

        interactive_test(ser)

        print("\nReturning to center before closing...")
        ser.write(b"P:90,T:85\n")
        time.sleep(0.2)
        ser.close()
        print("Serial port closed. Done.")

    except serial.SerialException as e:
        print(f"\n[ERROR] Failed to open serial port {port}: {e}")
        print("Make sure Arduino Serial Monitor or another program is not using this port.")


if __name__ == "__main__":
    main()
