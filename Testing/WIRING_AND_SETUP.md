# SX1278 433 MHz LoRa test link: wiring and setup

Module silkscreen (both boards, 2 x 4 header, as photographed):

```
  MISO  DIO0
  SCK   MOSI
  RST   NSS
  GND   3V3
```

Assumption: the left pin of each row carries the left label and the right pin
carries the right label. Verify GND/3V3 with a multimeter (GND should be
continuous with the module's metal shield) BEFORE applying power.

The modules are 3.3 V devices. The datasheet gives an operating supply of
1.8 to 3.7 V and an absolute maximum of 3.9 V. Never connect them to 5 V.
Attach the antenna before any transmission.

## A. Module -> ESP32-C6

| Module pin | ESP32-C6 | Note                          |
|------------|----------|-------------------------------|
| 3V3        | 3V3      |                               |
| GND        | GND      |                               |
| SCK        | GPIO6    | FSPICLK                       |
| MISO       | GPIO2    | FSPIQ                         |
| MOSI       | GPIO7    | FSPID                         |
| NSS        | GPIO0    | software chip select          |
| RST        | GPIO1    |                               |
| DIO0       | GPIO3    | interrupt (RxDone / TxDone)   |
| LED (opt.) | GPIO20   | via 330 ohm to GND            |

```
 SX1278 module                ESP32-C6 DevKit
 +---------------+            +----------------+
 | 3V3  ---------+------------+ 3V3            |
 | GND  ---------+------------+ GND            |
 | SCK  ---------+------------+ GPIO6          |
 | MISO ---------+------------+ GPIO2          |
 | MOSI ---------+------------+ GPIO7          |
 | NSS  ---------+------------+ GPIO0          |
 | RST  ---------+------------+ GPIO1          |
 | DIO0 ---------+------------+ GPIO3          |
 +---------------+            +----------------+
```

## B. Module -> Raspberry Pi Zero 2 W (40-pin header)

| Module pin | Pi physical pin | BCM GPIO        | Note                 |
|------------|-----------------|-----------------|----------------------|
| 3V3        | 1               | 3V3             |                      |
| GND        | 6               | GND             |                      |
| SCK        | 23              | GPIO11 (SCLK)   |                      |
| MISO       | 21              | GPIO9  (MISO)   |                      |
| MOSI       | 19              | GPIO10 (MOSI)   |                      |
| NSS        | 24              | GPIO8  (CE0)    | hardware chip select |
| RST        | 22              | GPIO25          | set in pi_lora.py    |
| DIO0       | 18              | GPIO24          | optional, unused     |
| LED (opt.) | 11              | GPIO17          | `--led 17`           |

```
 SX1278 module               Raspberry Pi Zero 2 W header
 +---------------+           +-------------------------+
 | 3V3  ---------+-----------+ pin 1  (3V3)            |
 | GND  ---------+-----------+ pin 6  (GND)            |
 | SCK  ---------+-----------+ pin 23 (GPIO11 / SCLK)  |
 | MISO ---------+-----------+ pin 21 (GPIO9  / MISO)  |
 | MOSI ---------+-----------+ pin 19 (GPIO10 / MOSI)  |
 | NSS  ---------+-----------+ pin 24 (GPIO8  / CE0)   |
 | RST  ---------+-----------+ pin 22 (GPIO25)         |
 | DIO0 ---------+-----------+ pin 18 (GPIO24) [opt.]  |
 +---------------+           +-------------------------+
```

## C. Setup

Raspberry Pi:

1. `sudo raspi-config` -> Interface Options -> SPI -> Enable, then reboot.
2. `sudo apt install python3-spidev python3-gpiozero`
3. `ls /dev/spidev0.0` must exist.
4. `python3 pi_lora.py --mode ping`

ESP32-C6:

1. Arduino IDE: install the Espressif ESP32 board package (with ESP32-C6
   support) and the RadioLib library.
2. Board: "ESP32C6 Dev Module"; enable "USB CDC On Boot" if the serial monitor
   stays empty.
3. Open `esp32c6_lora_node.ino`, upload, open the serial monitor at 115200.

First test: Pi in `ping` mode, ESP32 with `ROLE_PINGER 0`. Expected Pi output:
`TX 'PING 0'` followed by `RX 'ACK:PING 0' RSSI ... SNR ...`.
Reverse test: set `ROLE_PINGER 1`, upload, run
`python3 pi_lora.py --mode listen --ack` on the Pi.

If the Pi reports `RegVersion = 0x.. (expected 0x12)`, the SPI wiring, power or
SPI enablement is wrong. This check is the quickest wiring test available.
