#!/usr/bin/env python3
"""
pi_lora.py - SX1278 (433 MHz) LoRa test program for a Raspberry Pi Zero 2 W.

A small register-level driver written against the Semtech SX1276/77/78/79
datasheet (Rev. 4, March 2015), using spidev (SPI0, CE0) and gpiozero (RST).

Modes
  ping    Send "PING <n>" every --interval seconds and wait for a reply.
  listen  Receive and print every packet. With --ack, reply "ACK:<payload>".

Radio settings (must be identical on both nodes; they match the ESP32 sketch):
  433.0 MHz, BW 125 kHz, SF9, CR 4/5, sync word 0x12, preamble 8 symbols,
  explicit header, payload CRC on, 10 dBm on PA_BOOST.

Wiring (module pin -> Pi physical pin / BCM GPIO):
  3V3 -> 1 | GND -> 6 | SCK -> 23 (GPIO11) | MISO -> 21 (GPIO9)
  MOSI -> 19 (GPIO10) | NSS -> 24 (GPIO8 / CE0) | RST -> 22 (GPIO25)
  DIO0 -> 18 (GPIO24)  [optional - this script polls RegIrqFlags instead]
"""
import argparse
import sys
import time

import spidev
from gpiozero import LED, OutputDevice

# --- Register map (LoRa mode), from the SX1276/77/78/79 datasheet ----------
REG_FIFO = 0x00
REG_OP_MODE = 0x01
REG_FRF_MSB = 0x06
REG_FRF_MID = 0x07
REG_FRF_LSB = 0x08
REG_PA_CONFIG = 0x09
REG_FIFO_ADDR_PTR = 0x0D
REG_FIFO_TX_BASE = 0x0E
REG_FIFO_RX_BASE = 0x0F
REG_FIFO_RX_CURRENT = 0x10
REG_IRQ_FLAGS = 0x12
REG_RX_NB_BYTES = 0x13
REG_PKT_SNR = 0x19
REG_PKT_RSSI = 0x1A
REG_MODEM_CONFIG1 = 0x1D
REG_MODEM_CONFIG2 = 0x1E
REG_PREAMBLE_MSB = 0x20
REG_PREAMBLE_LSB = 0x21
REG_PAYLOAD_LENGTH = 0x22
REG_MODEM_CONFIG3 = 0x26
REG_SYNC_WORD = 0x39
REG_VERSION = 0x42

MODE_LORA = 0x80
MODE_SLEEP = MODE_LORA | 0x00
MODE_STDBY = MODE_LORA | 0x01
MODE_TX = MODE_LORA | 0x03
MODE_RX_CONT = MODE_LORA | 0x05

IRQ_TX_DONE = 0x08
IRQ_CRC_ERROR = 0x20
IRQ_RX_DONE = 0x40

# --- Pin assignment (BCM numbering) ----------------------------------------
PIN_RST = 25


class SX1278:
    def __init__(self, freq_mhz=433.0, sf=9, power_dbm=10, sync_word=0x12):
        self.spi = spidev.SpiDev()
        self.spi.open(0, 0)              # /dev/spidev0.0  (CE0 = NSS)
        self.spi.max_speed_hz = 1_000_000
        self.spi.mode = 0
        self.rst = OutputDevice(PIN_RST, initial_value=True)
        self._rx_active = False
        self._begin(freq_mhz, sf, power_dbm, sync_word)

    # -- low-level access ----------------------------------------------------
    def read(self, addr):
        return self.spi.xfer2([addr & 0x7F, 0x00])[1]

    def write(self, addr, value):
        self.spi.xfer2([addr | 0x80, value & 0xFF])

    # -- configuration -------------------------------------------------------
    def _begin(self, freq_mhz, sf, power_dbm, sync_word):
        self.rst.off()
        time.sleep(0.01)
        self.rst.on()
        time.sleep(0.02)

        version = self.read(REG_VERSION)
        if version != 0x12:
            raise RuntimeError(
                "RegVersion = 0x%02X (expected 0x12). Check wiring, power and "
                "that SPI is enabled." % version
            )

        # LoRa mode can only be selected while in Sleep.
        self.write(REG_OP_MODE, 0x00)
        time.sleep(0.01)
        self.write(REG_OP_MODE, MODE_SLEEP)
        time.sleep(0.01)

        # Frf = freq * 2^19 / FXOSC (32 MHz)
        frf = int(round(freq_mhz * 1e6 * (1 << 19) / 32e6))
        self.write(REG_FRF_MSB, (frf >> 16) & 0xFF)
        self.write(REG_FRF_MID, (frf >> 8) & 0xFF)
        self.write(REG_FRF_LSB, frf & 0xFF)

        # PA_BOOST: Pout = 17 - (15 - OutputPower), valid range +2 .. +17 dBm
        power_dbm = max(2, min(17, power_dbm))
        self.write(REG_PA_CONFIG, 0x80 | (power_dbm - 2))

        # BW 125 kHz (0111), CR 4/5 (001), explicit header (0)
        self.write(REG_MODEM_CONFIG1, (0x7 << 4) | (0x1 << 1) | 0x0)
        # SF, TxContinuous off, payload CRC on
        self.write(REG_MODEM_CONFIG2, (sf << 4) | (1 << 2))
        # LowDataRateOptimize off (symbol time < 16 ms), AgcAutoOn
        self.write(REG_MODEM_CONFIG3, 0x04)

        self.write(REG_PREAMBLE_MSB, 0x00)
        self.write(REG_PREAMBLE_LSB, 0x08)
        self.write(REG_SYNC_WORD, sync_word)
        self.write(REG_FIFO_TX_BASE, 0x00)
        self.write(REG_FIFO_RX_BASE, 0x00)
        self.write(REG_OP_MODE, MODE_STDBY)

    # -- transmit ------------------------------------------------------------
    def send(self, payload: bytes, timeout=10.0):
        if not 0 < len(payload) <= 255:
            raise ValueError("payload must be 1..255 bytes")
        self._rx_active = False
        self.write(REG_OP_MODE, MODE_STDBY)
        self.write(REG_FIFO_ADDR_PTR, 0x00)
        self.spi.xfer2([REG_FIFO | 0x80] + list(payload))   # FIFO burst write
        self.write(REG_PAYLOAD_LENGTH, len(payload))
        self.write(REG_IRQ_FLAGS, 0xFF)
        self.write(REG_OP_MODE, MODE_TX)

        deadline = time.monotonic() + timeout
        while not (self.read(REG_IRQ_FLAGS) & IRQ_TX_DONE):
            if time.monotonic() > deadline:
                self.write(REG_OP_MODE, MODE_STDBY)
                raise TimeoutError("TxDone not received")
            time.sleep(0.002)
        self.write(REG_IRQ_FLAGS, 0xFF)
        self.write(REG_OP_MODE, MODE_STDBY)

    # -- receive -------------------------------------------------------------
    def receive(self, timeout=None):
        """Return (payload, rssi_dbm, snr_db) or None on timeout."""
        if not self._rx_active:
            self.write(REG_IRQ_FLAGS, 0xFF)
            self.write(REG_OP_MODE, MODE_RX_CONT)
            self._rx_active = True

        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            irq = self.read(REG_IRQ_FLAGS)
            if irq & IRQ_RX_DONE:
                self.write(REG_IRQ_FLAGS, 0xFF)
                if irq & IRQ_CRC_ERROR:
                    print("  [CRC error - packet discarded]")
                    continue
                n = self.read(REG_RX_NB_BYTES)
                self.write(REG_FIFO_ADDR_PTR, self.read(REG_FIFO_RX_CURRENT))
                data = bytes(self.spi.xfer2([REG_FIFO] + [0] * n)[1:])
                raw_snr = self.read(REG_PKT_SNR)
                if raw_snr > 127:
                    raw_snr -= 256
                snr = raw_snr / 4.0
                rssi = -164 + self.read(REG_PKT_RSSI)   # LF port (< 525 MHz)
                if snr < 0:
                    rssi += snr
                return data, rssi, snr
            if deadline is not None and time.monotonic() > deadline:
                return None
            time.sleep(0.005)

    def close(self):
        self.write(REG_OP_MODE, MODE_SLEEP)
        self.spi.close()
        self.rst.close()


def main():
    ap = argparse.ArgumentParser(description="SX1278 LoRa test on Raspberry Pi")
    ap.add_argument("--mode", choices=["ping", "listen"], default="ping")
    ap.add_argument("--interval", type=float, default=5.0, help="ping period (s)")
    ap.add_argument("--ack", action="store_true", help="listen mode: reply ACK:<msg>")
    ap.add_argument("--power", type=int, default=10, help="TX power, 2..17 dBm")
    ap.add_argument("--led", type=int, default=None, help="optional BCM pin of an LED")
    args = ap.parse_args()

    led = LED(args.led) if args.led is not None else None
    radio = SX1278(power_dbm=args.power)
    print("SX1278 detected (RegVersion 0x12). Mode: %s. Ctrl+C to stop." % args.mode)

    def blink():
        if led:
            led.on()
            time.sleep(0.05)
            led.off()

    try:
        seq = 0
        while True:
            if args.mode == "ping":
                msg = "PING %d" % seq
                seq += 1
                t0 = time.monotonic()
                radio.send(msg.encode())
                print("TX  %r" % msg)
                reply = radio.receive(timeout=3.0)
                if reply is None:
                    print("    no reply within 3 s")
                else:
                    data, rssi, snr = reply
                    rtt = time.monotonic() - t0
                    print("RX  %r  RSSI %.1f dBm  SNR %.1f dB  round trip %.2f s"
                          % (data.decode("utf-8", "replace"), rssi, snr, rtt))
                    blink()
                time.sleep(args.interval)
            else:
                pkt = radio.receive(timeout=None)
                data, rssi, snr = pkt
                text = data.decode("utf-8", "replace")
                print("RX  %r  RSSI %.1f dBm  SNR %.1f dB" % (text, rssi, snr))
                blink()
                if args.ack:
                    time.sleep(0.15)          # let the sender switch to receive
                    radio.send(("ACK:" + text).encode())
                    print("TX  'ACK:%s'" % text)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        radio.close()


if __name__ == "__main__":
    sys.exit(main())
