sudo apt update
sudo apt install -y python3-pip python3-venv
pip3 install --upgrade pip
pip3 install adafruit-circuitpython-fingerprint pyserial gpiozero


mkdir -p /home/pi/garage_fingerprint
nano /home/pi/garage_fingerprint/fingerprint_relay.py

0) Wiring assumptions
R503 UART (typical)

R503 TX → Pi RX (GPIO15 / pin 10)

R503 RX → Pi TX (GPIO14 / pin 8)

R503 VCC → 3.3V (or 5V if your specific module supports it — check your module)

R503 GND → Pi GND

Relay module

Relay VCC → 5V

Relay GND → Pi GND

Relay IN → Pi GPIO (we’ll use GPIO17 by default)

Relay contacts:

Relay COM + NO → across the two Genie wall button terminals (dry contact closure


Got it. Below is a working, Pi Zero 2 W + R503 (UART) + optocoupled 1-channel 5V relay module setup using the Adafruit CircuitPython fingerprint library, including:

fingerprint_relay.py (daemon loop)

enroll.py (enroll new fingers; stops the service first)

systemd unit to start on boot

One important reality check first:

About “green” on the R503 ring

Many R503 units (including Adafruit’s R503) only support red / blue / purple via the Aura LED command. The library’s set_led() lists only those colors.
So in the code below:

Success “green” will be attempted as color index 4 first (in case your variant supports more colors),

and if that fails, it falls back to purple.

If you must have true green, the reliable way is adding an external green LED in your enclosure.
