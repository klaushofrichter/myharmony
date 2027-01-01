// Wi-Fi, the WebSocket the server connects to, and updates.
#pragma once
#include <string>

void netBegin();
void netLoop();
void wifiSet(const char* ssid, const char* password, const char* token);  // kept over restarts
bool wifiUp();
int wifiSignal();
std::string wifiAddress();
std::string macAddress();
std::string hostName();
