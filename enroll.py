#!/usr/bin/env python3
import time
import subprocess
import sys

from gpiozero import OutputDevice  # not required, but fine to keep same venv deps
import serial
import adafruit_fingerprint
import RPi.GPIO as GPIO

SERIAL_PORT = "/dev/serial0"
BAUDRATE = 57600

SERVICE_NAME = "garage-fingerprint.service"

# LED helpers (same limitations: commonly red/blue/purple only) :contentReference[oaicite:2]{index=2}
LED_MODE_ON = 3
LED_MODE_OFF = 4
LED_SPEED_DEFAULT = 0x80
LED_CYCLES_ONCE = 1

COLOR_RED = 1
COLOR_BLUE = 2
COLOR_PURPLE = 3

# Note: R503 WAKEUP pin is an OUTPUT from the sensor (signals finger touch).
# Don't drive it as an output from the Pi - leave it disconnected or read as input.
# GPIO.setmode(GPIO.BCM)
# GPIO.setup(17, GPIO.OUT)
# GPIO.output(17, GPIO.HIGH)

def safe_set_led(finger, color, mode):
    try:
        finger.set_led(color=color, mode=mode, speed=LED_SPEED_DEFAULT, cycles=LED_CYCLES_ONCE)
        return True
    except Exception:
        return False

def led_off(finger):
    safe_set_led(finger, color=COLOR_BLUE, mode=LED_MODE_OFF)

def led_blue(finger):
    safe_set_led(finger, color=COLOR_BLUE, mode=LED_MODE_ON)

def led_red(finger):
    safe_set_led(finger, color=COLOR_RED, mode=LED_MODE_ON)

def led_purple(finger):
    safe_set_led(finger, color=COLOR_PURPLE, mode=LED_MODE_ON)

def stop_service():
    subprocess.run(["sudo", "systemctl", "stop", SERVICE_NAME], check=False)

def is_service_running(service_name):
    return subprocess.run(["sudo", "systemctl", "is-active", service_name], check=False).returncode == 0

def start_service():
    subprocess.run(["sudo", "systemctl", "start", SERVICE_NAME], check=False)

def find_next_free_slot(finger):
    """
    Uses read_templates() which populates finger.templates with used locations. :contentReference[oaicite:3]{index=3}
    Then pick the smallest free slot in [1, library_size].
    """
    finger.read_sysparam()
    capacity = finger.library_size

    finger.read_templates()
    used = set(finger.templates) if hasattr(finger, "templates") else set()

    for slot in range(1, capacity + 1):
        if slot not in used:
            return slot

    return None

def enroll(finger, location):
    print(f"Enrolling into slot/location: {location}")

    # Step 1: capture first image
    print("Place finger on sensor...")
    led_blue(finger)
    start_time = time.time()
    warning_showed = False
    while True:
        r = finger.get_image()
        print(f"Image capture result: {r}")
        if r == adafruit_fingerprint.OK:
            break
        if r != adafruit_fingerprint.NOFINGER:
            # imaging error - keep trying
            time.sleep(0.1)
        if time.time() - start_time > 10 and not warning_showed:
            print("No finger detected after 10s. Continuing...")
            warning_showed = True
        if time.time() - start_time > 20:
            raise RuntimeError("Timeout waiting for first image")

    if finger.image_2_tz(1) != adafruit_fingerprint.OK:
        raise RuntimeError("Failed to convert first image")

    print("Remove finger...")
    led_off(finger)
    time.sleep(1.0)
    while finger.get_image() != adafruit_fingerprint.NOFINGER:
        time.sleep(0.05)

    # Step 2: capture second image
    print("Place the SAME finger again...")
    led_blue(finger)
    while True:
        r = finger.get_image()
        if r == adafruit_fingerprint.OK:
            break
        if r != adafruit_fingerprint.NOFINGER:
            time.sleep(0.1)

    if finger.image_2_tz(2) != adafruit_fingerprint.OK:
        raise RuntimeError("Failed to convert second image")

    # Create model from the two templates
    if finger.create_model() != adafruit_fingerprint.OK:
        raise RuntimeError("Failed to create model (fingerprints did not match?)")

    # Store
    if finger.store_model(location) != adafruit_fingerprint.OK:
        raise RuntimeError("Failed to store model")

    led_purple(finger)
    print("Enrollment SUCCESS.")
    time.sleep(1.0)
    led_off(finger)

def main():
    # Stop daemon so it doesn't fight the UART
    print(f"Stopping {SERVICE_NAME} ...")
    stop_service()
    time.sleep(2.5)
    # ensure that the service is stopped, if not exit with error
    if is_service_running(SERVICE_NAME):
        print(f"ERROR: {SERVICE_NAME} is still running. Please stop it manually.")
        return 1
    else:
        print(f"{SERVICE_NAME} is not running. Continuing...")

    uart = serial.Serial(SERIAL_PORT, baudrate=BAUDRATE, timeout=3)
    time.sleep(0.1)
    uart.reset_input_buffer()  # Clear any stale data

    try:
        finger = adafruit_fingerprint.Adafruit_Fingerprint(uart)
        # Note: Adafruit_Fingerprint.__init__ already calls verify_password()
        # and raises RuntimeError if it fails, so no need to check again
        print("Sensor connected successfully.")

        slot = find_next_free_slot(finger)
        if slot is None:
            print("ERROR: No free slots left in the sensor library.")
            return 3

        enroll(finger, slot)
        print(f"Enrolled finger at location {slot}")

    except KeyboardInterrupt:
        print("\nCancelled.")
    except RuntimeError as e:
        if "Failed to read data from sensor" in str(e):
            print("ERROR: verify_password failed (check wiring/baud/UART).")
        else:
            print(f"ERROR: {e}")
        try:
            led_red(finger)
            time.sleep(2.0)
        except Exception:
            pass
    except Exception as e:
        print(f"ERROR: {e}")
        try:
            led_red(finger)
            time.sleep(2.0)
        except Exception:
            pass
    finally:
        if 'finger' in locals():
            try:
                led_off(finger)
            except Exception:
                pass
        try:
            uart.close()
        except Exception:
            pass

        print(f"Starting {SERVICE_NAME} ...")
        start_service()

    return 0

if __name__ == "__main__":
    sys.exit(main())
