#!/usr/bin/env python3
import serial
import time

SERIAL_PORT = "/dev/serial0"
BAUDRATE = 57600

# R503 verify_password packet (default password 0x00000000)
# Header(2) + Addr(4) + PID(1) + Len(2) + Cmd(1) + Password(4) + Checksum(2)
VERIFY_CMD = bytes([
    0xEF, 0x01,              # header
    0xFF, 0xFF, 0xFF, 0xFF,  # address (default)
    0x01,                    # package identifier (command)
    0x00, 0x07,              # length (7 bytes follow)
    0x13,                    # verify password command
    0x00, 0x00, 0x00, 0x00,  # password (default)
    0x00, 0x1B               # checksum
])

try:
    uart = serial.Serial(SERIAL_PORT, baudrate=BAUDRATE, timeout=2)
    print(f"✓ Opened {SERIAL_PORT} at {BAUDRATE} baud")

    uart.reset_input_buffer()
    uart.write(VERIFY_CMD)
    print(f"✓ Sent verify_password command ({len(VERIFY_CMD)} bytes)")

    time.sleep(0.5)
    response = uart.read(12)  # Expected response length

    if len(response) == 0:
        print("✗ No response — check wiring (TX/RX swap?) or power")
    elif response[0:2] == b'\xef\x01':
        print(f"✓ Got valid header! Response: {response.hex()}")
        if len(response) >= 10 and response[9] == 0x00:
            print("✓ Password verified OK!")
        else:
            print(f"✗ Sensor responded but password failed (confirm code: {response[9] if len(response) > 9 else 'N/A'})")
    else:
        print(f"✗ Unexpected response: {response.hex()}")

    uart.close()
except serial.SerialException as e:
    print(f"✗ Serial error: {e}")
except Exception as e:
    print(f"✗ Error: {e}")
