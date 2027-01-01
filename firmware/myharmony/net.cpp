#include "net.h"

#include <Arduino.h>

void netBegin() {}
void netLoop() {}
void wifiSet(const char*, const char*, const char*) {}
bool wifiUp() { return false; }
int wifiSignal() { return 0; }
std::string wifiAddress() { return ""; }
std::string macAddress() {
  uint64_t m = ESP.getEfuseMac();
  char s[18];
  snprintf(s, sizeof s, "%02x:%02x:%02x:%02x:%02x:%02x", (int)(m & 255), (int)(m >> 8 & 255),
           (int)(m >> 16 & 255), (int)(m >> 24 & 255), (int)(m >> 32 & 255), (int)(m >> 40 & 255));
  return s;
}
std::string hostName() { return "myharmony"; }
