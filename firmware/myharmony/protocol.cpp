#include "protocol.h"

static bool checkTimes(const char* name, const std::vector<long>& times, std::string& error) {
  if (times.empty() || times.size() % 2 || times.size() > MAX_TIMES) {
    error = std::string(name) + ": must be on/off pairs, at most 512 times";
    return false;
  }
  for (size_t i = 0; i < times.size(); i++) {
    if (times[i] <= 0 || times[i] > (i % 2 ? MAX_OFF : MAX_ON)) {
      error = std::string(name) + ": a time is out of range";
      return false;
    }
  }
  return true;
}

bool checkSignal(long carrier, const std::vector<long>& intro, const std::vector<long>& repeat,
                 long count, std::string& error) {
  if (carrier < MIN_CARRIER || carrier > MAX_CARRIER) {
    error = "carrier is out of range";
    return false;
  }
  if (count < 0 || count > MAX_COUNT) {
    error = "count is out of range";
    return false;
  }
  return checkTimes("intro", intro, error) && checkTimes("repeat", repeat, error);
}

std::vector<Chunk> chunks(const std::vector<long>& times) {
  std::vector<Chunk> out;
  Chunk current;
  for (size_t i = 0; i < times.size(); i++) {
    bool off = i % 2;
    if (off && (times[i] >= PAUSE_FROM || i + 1 == times.size())) {
      current.pause = times[i];
      out.push_back(current);
      current = Chunk();
    } else {
      current.times.push_back(times[i]);
    }
  }
  return out;
}

bool sameToken(const std::string& expected, const std::string& given) {
  if (expected.empty() || expected.size() != given.size()) return false;
  unsigned char diff = 0;
  for (size_t i = 0; i < expected.size(); i++) diff |= expected[i] ^ given[i];
  return diff == 0;
}

void Finder::add(const char* data, size_t size) {
  if (found_) return;
  tail_.append(data, size);
  found_ = tail_.find(text_) != std::string::npos;
  if (tail_.size() >= text_.size()) tail_.erase(0, tail_.size() - text_.size() + 1);
}

bool shallow(const char* json) {
  int depth = 0;
  bool inText = false;
  for (const char* c = json; *c; c++) {
    if (inText) {
      if (*c == '\\' && c[1]) c++;
      else if (*c == '"') inText = false;
    } else if (*c == '"') {
      inText = true;
    } else if (*c == '[' || *c == '{') {
      if (++depth > 4) return false;
    } else if (*c == ']' || *c == '}') {
      depth--;
    }
  }
  return true;
}
