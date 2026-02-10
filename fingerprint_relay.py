#!/usr/bin/env python3
"""
Fingerprint Relay Daemon for Raspberry Pi Zero 2 W + R503 Sensor

WIRING (confirmed working):
---------------------------
R503 Sensor:
  - VCC (red)    → Pi Pin 1 (3.3V)  ← NOT 5V! This sensor variant works on 3.3V
  - GND (black)  → Pi Pin 6 (GND)
  - TX (yellow)  → Pi Pin 10 (GPIO15 / RX)  ← crossed!
  - RX (brown)   → Pi Pin 8 (GPIO14 / TX)   ← crossed!
  - WAKEUP/INT   → Not connected (optional, we poll instead)

Relay Module:
  - VCC → Pi Pin 2 or 4 (5V)
  - GND → Pi GND
  - IN  → Pi Pin 15 (GPIO22)
  - COM/NO → Across garage door button terminals (dry contact)

UART Setup (required once):
  - sudo raspi-config → Interface Options → Serial Port
    → Login shell: NO, Hardware: YES
  - Add to /boot/config.txt: dtoverlay=disable-bt
  - sudo systemctl disable hciuart
  - Reboot. Verify: ls -l /dev/serial0 should show -> ttyAMA0
"""
import time
import signal
import sys
from gpiozero import OutputDevice
import serial

import adafruit_fingerprint

# ----------------------------
# User configuration
# ----------------------------
SERIAL_PORT = "/dev/serial0"   # Pi UART (must be ttyAMA0, not ttyS0)
BAUDRATE = 57600               # R503 default baud rate
RELAY_GPIO = 22                # GPIO pin driving relay IN (Pin 15)
RELAY_ACTIVE_LOW = True        # Many relay modules are "LOW trigger". Set False if yours is HIGH trigger.

# Timings (seconds)
RELAY_PULSE_S = 1.0
SUCCESS_LED_S = 3.0
FAIL_LED_S = 3.0

IDLE_BLUE_S = 3.0
IDLE_OFF_S = 6.0

# Aura LED modes per Adafruit library:
# mode: 1=breathe, 2=flash, 3=on, 4=off, 5=fade_on, 6=fade_off
LED_MODE_ON = 3
LED_MODE_OFF = 4
LED_SPEED_DEFAULT = 0x80
LED_CYCLES_ONCE = 1  # we'll do our own timing, so "once" is fine

# Adafruit library color indexes:
# 1=red, 2=blue, 3=purple  (many R503 variants)
COLOR_RED = 1
COLOR_BLUE = 2
COLOR_PURPLE = 3

# User requested "green" - may not exist on many R503s.
# We'll try 4 first, then fall back to purple.
COLOR_GREEN_TRY = 4

# ----------------------------
# Helpers
# ----------------------------
running: bool = True


def handle_signal(signum: int, frame) -> None:
    global running
    running = False


signal.signal(signal.SIGINT, handle_signal)
signal.signal(signal.SIGTERM, handle_signal)

def safe_set_led(finger: adafruit_fingerprint.Adafruit_Fingerprint, color: int, mode: int) -> bool:
    """
    Attempts to set the R503 Aura LED. If unsupported color is used, sensor may error.
    We don't want the whole daemon to crash, so we catch RuntimeError / generic exceptions.
    """
    try:
        finger.set_led(color=color, mode=mode, speed=LED_SPEED_DEFAULT, cycles=LED_CYCLES_ONCE)
        return True
    except Exception:
        return False

def led_off(finger: adafruit_fingerprint.Adafruit_Fingerprint) -> None:
    safe_set_led(finger, color=COLOR_BLUE, mode=LED_MODE_OFF)


def led_red(finger: adafruit_fingerprint.Adafruit_Fingerprint) -> None:
    safe_set_led(finger, color=COLOR_RED, mode=LED_MODE_ON)


def led_blue(finger: adafruit_fingerprint.Adafruit_Fingerprint) -> None:
    safe_set_led(finger, color=COLOR_BLUE, mode=LED_MODE_ON)


def led_green_or_fallback(finger: adafruit_fingerprint.Adafruit_Fingerprint) -> None:
    # Try "green" (variant-dependent); if it fails, use purple.
    if not safe_set_led(finger, color=COLOR_GREEN_TRY, mode=LED_MODE_ON):
        safe_set_led(finger, color=COLOR_PURPLE, mode=LED_MODE_ON)


def pulse_relay(relay: OutputDevice, seconds: float) -> None:
    relay.on()
    time.sleep(seconds)
    relay.off()

# ----------------------------
# Main logic
# ----------------------------
def main() -> int:
    # Relay output
    relay = OutputDevice(RELAY_GPIO, active_high=not RELAY_ACTIVE_LOW, initial_value=False)

    # UART - clear buffer before initializing sensor
    uart = serial.Serial(SERIAL_PORT, baudrate=BAUDRATE, timeout=1)
    time.sleep(0.1)
    uart.reset_input_buffer()

    # Initialize sensor (Adafruit_Fingerprint.__init__ calls verify_password internally)
    try:
        finger = adafruit_fingerprint.Adafruit_Fingerprint(uart)
    except RuntimeError as e:
        print(f"ERROR: Could not communicate with sensor: {e}")
        print("Check wiring: VCC→3.3V, TX→Pin10, RX→Pin8, GND→GND")
        uart.close()
        return 2

    # Idle animation state
    idle_phase = "blue"  # "blue" or "off"
    idle_phase_start = time.monotonic()
    led_blue(finger)

    # If we're in a "feedback" window (success/fail), we suppress scanning until it ends.
    feedback_until = 0.0

    print("Fingerprint relay daemon started.")
    while running:
        now = time.monotonic()

        # If we're showing success/fail feedback, just wait it out (but keep loop responsive).
        if now < feedback_until:
            time.sleep(0.05)
            continue

        # Idle LED pattern (blue 3s, off 6s, repeat)
        if idle_phase == "blue" and (now - idle_phase_start) >= IDLE_BLUE_S:
            led_off(finger)
            idle_phase = "off"
            idle_phase_start = now
        elif idle_phase == "off" and (now - idle_phase_start) >= IDLE_OFF_S:
            led_blue(finger)
            idle_phase = "blue"
            idle_phase_start = now

        # Check for finger
        try:
            r = finger.get_image()
        except Exception:
            # Sensor read glitch; don't crash, just retry
            time.sleep(0.1)
            continue

        if r == adafruit_fingerprint.NOFINGER:
            time.sleep(0.05)
            continue

        if r != adafruit_fingerprint.OK:
            # Something happened (imaging error). Treat as failure feedback.
            print(f"[AUTH ERROR] Image capture failed (code: {r})")
            led_red(finger)
            feedback_until = time.monotonic() + FAIL_LED_S
            continue

        print("[AUTH] Finger detected, processing...")

        # Convert image to template
        if finger.image_2_tz(1) != adafruit_fingerprint.OK:
            led_red(finger)
            feedback_until = time.monotonic() + FAIL_LED_S
            continue

        # Search enrolled templates
        if finger.finger_search() == adafruit_fingerprint.OK:
            # Recognized
            print(f"[AUTH SUCCESS] Finger ID #{finger.finger_id} matched (confidence: {finger.confidence})")
            pulse_relay(relay, RELAY_PULSE_S)
            led_green_or_fallback(finger)
            feedback_until = time.monotonic() + SUCCESS_LED_S
        else:
            # Not recognized
            print("[AUTH FAILED] Finger not recognized")
            led_red(finger)
            feedback_until = time.monotonic() + FAIL_LED_S

        # After feedback, return to idle phase cleanly
        # (We don't force a phase reset; it will naturally resume.)

        time.sleep(0.05)

    # Cleanup
    led_off(finger)
    relay.off()
    try:
        uart.close()
    except Exception:
        pass
    print("Fingerprint relay daemon stopped.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
