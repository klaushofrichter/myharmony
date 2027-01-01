// Plays and records infrared signals in tasks of their own, so that neither the network
// nor a long message can stretch a pulse or delay a stop.
#pragma once
#include <functional>
#include <string>
#include <vector>

struct Signal {
  long carrier = 38000;
  std::vector<long> intro, repeat;  // microseconds: on, off, on, off, ...
};

struct Recording {
  std::string error;  // "", "timeout" or "cancelled"
  std::vector<std::vector<long>> frames;
  std::vector<long> gaps;
};

using Done = std::function<void()>;
using Recorded = std::function<void(const Recording&)>;

void irBegin();
// All of these return at once; the callbacks run in the infrared tasks.
bool irSend(const Signal& signal, int count, Done finished);  // false: too much waiting
// Ends with irStop, another signal, after 10 s, or when `wanted` (may be empty) says no.
bool irHold(const Signal& signal, Done started, std::function<bool()> wanted);
bool irStop(Done stopped);
void irDrop();  // stop, and forget whatever is waiting
bool irLearn(long timeoutMs, Recorded done);  // false: already learning
void irCancelLearn();
