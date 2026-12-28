import argparse
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import serial
import serial.tools.list_ports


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


class ServoGui:
    def __init__(self, root, initial_port=None):
        self.root = root
        self.root.title("ESP32 Pan-Tilt Manual Servo Control")
        self.root.geometry("520x430")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.ser = None
        self.reader_thread = None
        self.stop_reader = threading.Event()
        self.rx_queue = queue.Queue()
        self.send_job = None
        self.pending_send = False

        self.pan_var = tk.DoubleVar(value=PAN_INIT)
        self.tilt_var = tk.DoubleVar(value=TILT_INIT)
        self.port_var = tk.StringVar(value=initial_port or find_esp32_port() or "")
        self.status_var = tk.StringVar(value="Disconnected")

        self._build_ui()
        self._refresh_ports()
        self.root.after(100, self._poll_rx)

    # Build the window
    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}

        # Connection controls
        conn = ttk.LabelFrame(self.root, text="Connection")
        conn.pack(fill="x", **pad)

        ttk.Label(conn, text="Port:").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        self.port_combo = ttk.Combobox(conn, textvariable=self.port_var, width=12, state="readonly")
        self.port_combo.grid(row=0, column=1, padx=6, pady=6, sticky="w")
        ttk.Button(conn, text="Refresh", command=self._refresh_ports).grid(row=0, column=2, padx=6)
        self.connect_btn = ttk.Button(conn, text="Connect", command=self.toggle_connect)
        self.connect_btn.grid(row=0, column=3, padx=6)

        ttk.Label(conn, textvariable=self.status_var, foreground="#0a7").grid(
            row=1, column=0, columnspan=4, padx=6, pady=(0, 6), sticky="w")

        # Pan slider
        pan_frame = ttk.LabelFrame(self.root, text="Pan (horizontal) - GPIO 19")
        pan_frame.pack(fill="x", **pad)
        self.pan_val_lbl = ttk.Label(pan_frame, text=f"{PAN_INIT}°", width=6, font=("Segoe UI", 12, "bold"))
        self.pan_val_lbl.pack(side="right", padx=10)
        self.pan_scale = ttk.Scale(
            pan_frame, from_=PAN_MIN, to=PAN_MAX, variable=self.pan_var,
            command=self.on_pan_move)
        self.pan_scale.pack(side="left", fill="x", expand=True, padx=10, pady=10)

        # Tilt slider
        tilt_frame = ttk.LabelFrame(self.root, text="Tilt / Pitch (camera) - GPIO 18")
        tilt_frame.pack(fill="x", **pad)
        self.tilt_val_lbl = ttk.Label(tilt_frame, text=f"{TILT_INIT}°", width=6, font=("Segoe UI", 12, "bold"))
        self.tilt_val_lbl.pack(side="right", padx=10)
        self.tilt_scale = ttk.Scale(
            tilt_frame, from_=TILT_MIN, to=TILT_MAX, variable=self.tilt_var,
            command=self.on_tilt_move)
        self.tilt_scale.pack(side="left", fill="x", expand=True, padx=10, pady=10)

        # Quick buttons
        btns = ttk.LabelFrame(self.root, text="Quick Actions")
        btns.pack(fill="x", **pad)
        ttk.Button(btns, text=f"Center Both ({PAN_INIT}, {TILT_INIT})",
                   command=self.center_both).pack(side="left", padx=8, pady=8)
        ttk.Button(btns, text=f"Pan -> {PAN_INIT}",
                   command=lambda: self.set_angle(pan=PAN_INIT)).pack(side="left", padx=8)
        ttk.Button(btns, text=f"Tilt -> {TILT_INIT}",
                   command=lambda: self.set_angle(tilt=TILT_INIT)).pack(side="left", padx=8)

        # Serial log
        log_frame = ttk.LabelFrame(self.root, text="ESP32 Serial Log")
        log_frame.pack(fill="both", expand=True, **pad)
        self.log_text = tk.Text(log_frame, height=8, state="disabled", wrap="word")
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)

        self._set_controls_enabled(False)

    # Enable or disable the sliders
    def _set_controls_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        self.pan_scale.configure(state=state)
        self.tilt_scale.configure(state=state)

    # Refresh the COM port list
    def _refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
            self.port_var.set(find_esp32_port() or ports[0])

    # Add a line to the log box
    def _log(self, msg):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", msg + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # Connect or disconnect the serial port
    def toggle_connect(self):
        if self.ser and self.ser.is_open:
            self.disconnect()
        else:
            self.connect()

    # Open the serial port
    def connect(self):
        port = self.port_var.get().strip()
        if not port:
            self._log("[ERROR] No COM port selected.")
            return
        try:
            self.ser = serial.Serial(port, BAUD_RATE, timeout=0.2)
        except serial.SerialException as e:
            self._log(f"[ERROR] Could not open {port}: {e}")
            self.status_var.set("Connection failed")
            return

        self.connect_btn.configure(text="Disconnect")
        self.status_var.set(f"Connected to {port}")
        self._log(f"[SERIAL] Connected to {port}")
        self._set_controls_enabled(True)

        self.stop_reader.clear()
        self.reader_thread = threading.Thread(target=self._serial_reader, daemon=True)
        self.reader_thread.start()

        # Wait for ESP32 reset, then send the current slider positions
        self.root.after(1900, self._send_current)

    # Close the serial port
    def disconnect(self):
        self.stop_reader.set()
        if self.ser:
            try:
                if self.ser.is_open:
                    self.ser.close()
            except Exception:
                pass
            self.ser = None
        self.connect_btn.configure(text="Connect")
        self.status_var.set("Disconnected")
        self._set_controls_enabled(False)
        self._log("[SERIAL] Disconnected.")

    # Read serial messages in the background
    def _serial_reader(self):
        while not self.stop_reader.is_set():
            ser = self.ser
            if ser is None or not ser.is_open:
                time.sleep(0.1)
                continue
            try:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                if line:
                    self.rx_queue.put(line)
            except Exception as e:
                self.rx_queue.put(f"[SERIAL ERROR] {e}")
                break

    # Show received serial messages in the log
    def _poll_rx(self):
        try:
            while True:
                self._log(f"  [ESP32] {self.rx_queue.get_nowait()}")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_rx)

    # Limit slider send rate
    def _queue_send(self):
        self.pending_send = True
        if self.send_job is None:
            self.send_job = self.root.after(40, self._do_send)

    # Send after the short delay
    def _do_send(self):
        self.send_job = None
        if not self.pending_send:
            return
        self.pending_send = False
        self._send_current()

    # Send current slider angles
    def _send_current(self):
        if not (self.ser and self.ser.is_open):
            return
        pan = int(round(self.pan_var.get()))
        tilt = int(round(self.tilt_var.get()))
        packet = format_angle_packet(pan, tilt)
        try:
            self.ser.write(packet.encode("ascii"))
            self._log(f"[SEND] {packet.strip()}")
        except Exception as e:
            self._log(f"[ERROR] Serial write failed: {e}")

    # Pan slider moved
    def on_pan_move(self, _value=None):
        val = int(round(float(self.pan_var.get())))
        self.pan_val_lbl.configure(text=f"{val}°")
        self._queue_send()

    # Tilt slider moved
    def on_tilt_move(self, _value=None):
        val = int(round(float(self.tilt_var.get())))
        self.tilt_val_lbl.configure(text=f"{val}°")
        self._queue_send()

    # Set pan and/or tilt from buttons
    def set_angle(self, pan=None, tilt=None):
        if pan is not None:
            self.pan_var.set(pan)
            self.pan_val_lbl.configure(text=f"{int(pan)}°")
        if tilt is not None:
            self.tilt_var.set(tilt)
            self.tilt_val_lbl.configure(text=f"{int(tilt)}°")
        self._queue_send()

    # Center both servos
    def center_both(self):
        self.set_angle(pan=PAN_INIT, tilt=TILT_INIT)

    # Close the window and serial port
    def on_close(self):
        if self.ser:
            try:
                if self.ser.is_open:
                    self.ser.close()
            except Exception:
                pass
        self.root.destroy()


# Start the GUI
def main():
    parser = argparse.ArgumentParser(description="ESP32 Pan-Tilt Manual Servo GUI")
    parser.add_argument("--port", type=str, default=None, help="Serial COM port (e.g. COM4)")
    args = parser.parse_args()

    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    ServoGui(root, initial_port=args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
