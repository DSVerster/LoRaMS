/*
 * esp32c6_lora_node.ino - SX1278 (433 MHz) LoRa test node for the ESP32-C6.
 *
 * Library : RadioLib (Arduino Library Manager) - SX1278 class
 * Board   : "ESP32C6 Dev Module" (arduino-esp32 core with ESP32-C6 support)
 *
 * ROLE_PINGER = 0 : listen, print every packet, reply "ACK:<payload>"
 *                   (run  python3 pi_lora.py --mode ping  on the Pi)
 * ROLE_PINGER = 1 : send "PING <n>" every 5 s and wait for a reply
 *                   (run  python3 pi_lora.py --mode listen --ack  on the Pi)
 *
 * Radio settings (identical to pi_lora.py):
 *   433.0 MHz, BW 125 kHz, SF9, CR 4/5, sync word 0x12, preamble 8,
 *   10 dBm, explicit header, payload CRC on.
 *
 * Wiring (module pin -> ESP32-C6 GPIO):
 *   3V3 -> 3V3 | GND -> GND | SCK -> 6 | MISO -> 2 | MOSI -> 7
 *   NSS -> 0   | RST -> 1   | DIO0 -> 3 | (optional LED: GPIO20 + 330 ohm)
 *   GPIO 4, 5, 8, 9, 15 (strapping) and 12, 13 (USB) are deliberately avoided.
 */
#include <RadioLib.h>
#include <SPI.h>

#define ROLE_PINGER 0

static const int PIN_SCK  = 6;
static const int PIN_MISO = 2;
static const int PIN_MOSI = 7;
static const int PIN_NSS  = 0;
static const int PIN_RST  = 1;
static const int PIN_DIO0 = 3;
static const int PIN_LED  = 20;

// Module(cs, irq = DIO0, rst, gpio = DIO1 (not broken out on this board), spi)
SX1278 radio = new Module(PIN_NSS, PIN_DIO0, PIN_RST, RADIOLIB_NC, SPI);

volatile bool packetFlag = false;

void IRAM_ATTR onPacket() {
  packetFlag = true;
}

void blinkLed() {
  digitalWrite(PIN_LED, HIGH);
  delay(40);
  digitalWrite(PIN_LED, LOW);
}

void fatal(const char *what, int state) {
  Serial.printf("%s failed, RadioLib code %d\n", what, state);
  while (true) delay(1000);
}

void sendPacket(const String &s) {
  int state = radio.transmit(s);            // blocking
  if (state == RADIOLIB_ERR_NONE) {
    Serial.printf("TX  \"%s\"\n", s.c_str());
  } else {
    Serial.printf("TX failed, code %d\n", state);
  }
  packetFlag = false;                       // discard the TX-done edge on DIO0
  radio.startReceive();
}

void handleRx(bool reply) {
  packetFlag = false;
  String s;
  int state = radio.readData(s);
  if (state == RADIOLIB_ERR_NONE) {
    Serial.printf("RX  \"%s\"  RSSI %.1f dBm  SNR %.1f dB\n",
                  s.c_str(), radio.getRSSI(), radio.getSNR());
    blinkLed();
    if (reply) {
      delay(150);                           // let the sender switch to receive
      sendPacket("ACK:" + s);
      return;                               // sendPacket() re-armed receive
    }
  } else if (state == RADIOLIB_ERR_CRC_MISMATCH) {
    Serial.println("RX  CRC error - packet discarded");
  } else {
    Serial.printf("RX  failed, code %d\n", state);
  }
  radio.startReceive();
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  pinMode(PIN_LED, OUTPUT);

  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI, PIN_NSS);

  Serial.print("Initialising SX1278 ... ");
  // begin(freq MHz, bw kHz, sf, cr denominator, sync word, dBm, preamble, gain)
  int state = radio.begin(433.0, 125.0, 9, 5, 0x12, 10, 8, 0);
  if (state != RADIOLIB_ERR_NONE) fatal("begin()", state);
  radio.setCRC(true);
  Serial.println("OK");

  radio.setPacketReceivedAction(onPacket);
  state = radio.startReceive();
  if (state != RADIOLIB_ERR_NONE) fatal("startReceive()", state);
  Serial.println(ROLE_PINGER ? "Role: PINGER" : "Role: REPLIER");
}

void loop() {
#if ROLE_PINGER
  static uint32_t seq = 0;
  sendPacket("PING " + String(seq++));
  uint32_t t0 = millis();
  while (millis() - t0 < 3000) {
    if (packetFlag) {
      handleRx(false);
      break;
    }
    delay(5);
  }
  delay(5000);
#else
  if (packetFlag) handleRx(true);
#endif
}
