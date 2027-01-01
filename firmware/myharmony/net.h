// Wi-Fi, the WebSocket the server connects to, and updates.
#pragma once
#include <string>

void netBegin();
void netLoop();
// Kept over restarts. False: could not be stored.
bool wifiSet(const char* ssid, const char* password, const char* token);
bool wifiUp();
int wifiSignal();
std::string wifiAddress();
std::string macAddress();
std::string hostName();
