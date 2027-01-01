// What differs between the supported boards. build.sh picks one.
#pragma once

#define FIRMWARE_VERSION "0.1.0"

#if defined(BOARD_T_EMBED)  // LILYGO T-Embed CC1101 Plus
  #define BOARD_NAME "t-embed"
  constexpr int PIN_IR_SEND = 2, PIN_IR_RECEIVE = 1;
  constexpr int PINS_HIGH[] = {15,               // power for the parts on the board
                               12, 13, 41, 44};  // radio, SD card, screen, nRF24: not selected
  constexpr int PINS_LOW[] = {43};               // nRF24 CE: that radio stays quiet
#elif defined(BOARD_ATOMS3_LITE)  // M5Stack AtomS3 Lite with the IR Unit on its Grove port
  #define BOARD_NAME "atoms3-lite"
  constexpr int PIN_IR_SEND = 2, PIN_IR_RECEIVE = 1;
  constexpr int PINS_HIGH[] = {-1};
  constexpr int PINS_LOW[] = {4};                // the built-in infrared LED: not used
#else
  #error "build with firmware/build.sh: it selects the board"
#endif
