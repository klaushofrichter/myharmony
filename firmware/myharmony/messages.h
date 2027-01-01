// The JSON messages, the same over Wi-Fi and USB.
#pragma once
#include <functional>
#include <string>

using Reply = std::function<void(const std::string&)>;  // may be called later, from any task

// Handles one message. `usb`: came over the cable, which alone may set up the Wi-Fi.
void handleMessage(const char* text, bool usb, Reply reply);
// The client went away: nothing may go on without it.
void handleDisconnect();
