// Rules for signals and tokens. No Arduino code here: tested on the computer (../test).
#pragma once
#include <string>
#include <vector>

constexpr long MIN_CARRIER = 30000, MAX_CARRIER = 60000;
constexpr size_t MAX_TIMES = 512;  // per list
constexpr long MAX_COUNT = 20;
constexpr long MAX_ON = 20000, MAX_OFF = 500000;  // microseconds
constexpr long PAUSE_FROM = 10000;  // an off time this long is a pause between frames

// Times are microseconds: on, off, on, off, ...
bool checkSignal(long carrier, const std::vector<long>& intro, const std::vector<long>& repeat,
                 long count, std::string& error);

struct Chunk {
  std::vector<long> times;  // on, off, ..., on: played by the RMT hardware in one go
  long pause;               // off time that follows
};
std::vector<Chunk> chunks(const std::vector<long>& times);

// Takes equally long wherever the difference is. An empty expected token matches nothing.
bool sameToken(const std::string& expected, const std::string& given);

// False if brackets are nested deeper than any message needs. Checked before parsing: the
// JSON parser calls itself for each level, and a few hundred would overflow the stack.
bool shallow(const char* json);

// Looks for a text in data that arrives in pieces.
class Finder {
 public:
  explicit Finder(std::string text) : text_(std::move(text)) {}
  void add(const char* data, size_t size);
  bool found() const { return found_; }

 private:
  std::string text_, tail_;
  bool found_ = false;
};
