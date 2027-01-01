// The JSON messages, the same over Wi-Fi and USB.
#pragma once
#include <functional>
#include <string>

using Reply = std::function<void(const std::string&)>;  // may be called later, from any task

// Handles one message. `usb`: came over the cable, which alone may set up the Wi-Fi.
// `present`: is the sender still there? Asked during a hold; empty means yes.
void handleMessage(const char* text, bool usb, Reply reply,
                   std::function<bool()> present = nullptr);
// The client went away: nothing may go on without it.
void handleDisconnect();
