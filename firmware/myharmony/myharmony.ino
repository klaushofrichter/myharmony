// myharmony IR device: plays and records infrared for the myharmony server.
// Design: docs/superpowers/specs/2026-12-31-ir-device-design.md. Messages: firmware/README.md.
#include "boards.h"
#include "ir.h"
#include "messages.h"
#include "net.h"

static constexpr size_t MAX_LINE = 16384;
static SemaphoreHandle_t usbLock;
static String line;
static bool tooLong = false;

static void usbReply(const std::string& text) {  // called from several tasks
  xSemaphoreTake(usbLock, portMAX_DELAY);
  Serial.println(text.c_str());
  xSemaphoreGive(usbLock);
}

static void readUsb() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      if (tooLong) usbReply("{\"id\":0,\"ok\":false,\"error\":\"invalid\",\"message\":\"line too long\"}");
      else if (line.length() > 1) handleMessage(line.c_str(), true, usbReply);
      line = "";
      tooLong = false;
    } else if (line.length() < MAX_LINE) {
      line += c;
    } else {
      tooLong = true;
    }
  }
}

void setup() {
  for (int pin : PINS_HIGH) if (pin >= 0) { pinMode(pin, OUTPUT); digitalWrite(pin, HIGH); }
  for (int pin : PINS_LOW) { pinMode(pin, OUTPUT); digitalWrite(pin, LOW); }
  usbLock = xSemaphoreCreateMutex();
  Serial.setRxBufferSize(MAX_LINE);
  Serial.setTxBufferSize(4096);
  Serial.begin(115200);
  irBegin();
  netBegin();
}

void loop() {
  readUsb();
  netLoop();
  delay(2);
}
