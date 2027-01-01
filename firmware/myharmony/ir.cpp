#include "ir.h"

#include <Arduino.h>
#include <atomic>

#include "boards.h"
#include "protocol.h"

namespace {

constexpr int64_t MAX_HOLD_US = 10 * 1000000LL;  // whatever happens, a hold ends here
constexpr int64_t BETWEEN_SIGNALS_US = 40000;    // so receivers tell two signals apart
// Silence that ends one reading of the hardware. Some remotes pause only 11 ms between
// frames, too short to get ready again, and a single flash can last 9 ms. So one reading
// may hold several frames, and the pauses inside it are found afterwards.
constexpr int READING_END_US = 30000;
constexpr int64_t PRESS_END_US = 250000;         // silence that ends a button press
constexpr int64_t OWN_ECHO_US = 100000;
constexpr size_t MAX_FRAMES = 4, MIN_FRAME_TIMES = 6;

struct Job {
  enum Kind { SEND, HOLD, STOP } kind;
  Signal signal;
  int count = 0;
  Done done;
  std::function<bool()> wanted;
};

QueueHandle_t jobs;
std::atomic<int64_t> lightUntil{0};  // when this board last sent
std::atomic<bool> playing{false};

int64_t now() { return esp_timer_get_time(); }

// Sleeps until `end`. With `interruptible`, returns true as soon as another job waits.
bool pauseUntil(int64_t end, bool interruptible) {
  for (;;) {
    int64_t left = end - now();
    if (left <= 0) return interruptible && uxQueueMessagesWaiting(jobs) > 0;
    if (left < 2000) {
      delayMicroseconds(left);
    } else if (interruptible) {
      Job* next;
      if (xQueuePeek(jobs, &next, pdMS_TO_TICKS((left - 1000) / 1000)) == pdTRUE) return true;
    } else {
      vTaskDelay(pdMS_TO_TICKS((left - 1000) / 1000));
    }
  }
}

void burst(const std::vector<long>& times) {
  std::vector<rmt_data_t> symbols((times.size() + 1) / 2);
  for (size_t i = 0; i < symbols.size(); i++) {
    bool last = 2 * i + 1 >= times.size();
    symbols[i].level0 = 1;
    symbols[i].duration0 = times[2 * i];
    symbols[i].level1 = 0;
    symbols[i].duration1 = last ? 1 : times[2 * i + 1];  // 0 would end the symbol early
  }
  playing = true;
  rmtWrite(PIN_IR_SEND, symbols.data(), symbols.size(), RMT_WAIT_FOR_EVER);
  lightUntil = now();
  playing = false;
}

// Plays one list of times. Returns true if it was cut short, which only happens in a pause.
bool play(const std::vector<Chunk>& list, bool interruptible, int64_t deadline) {
  for (const Chunk& c : list) {
    burst(c.times);
    int64_t end = lightUntil + c.pause;
    if (pauseUntil(min(end, deadline), interruptible)) return true;
    if (now() >= deadline) return true;
  }
  return false;
}

void playJob(Job& job) {
  if (job.kind == Job::STOP) {
    if (job.done) job.done();
    return;
  }
  pauseUntil(lightUntil + BETWEEN_SIGNALS_US, false);
  rmtSetCarrier(PIN_IR_SEND, true, false, job.signal.carrier, 0.33);
  auto intro = chunks(job.signal.intro), repeat = chunks(job.signal.repeat);
  int64_t deadline = now() + MAX_HOLD_US;
  if (job.kind == Job::SEND) {
    play(intro, false, INT64_MAX);
    for (int i = 0; i < job.count; i++) play(repeat, false, INT64_MAX);
    if (job.done) job.done();
    return;
  }
  if (job.done) job.done();  // a hold answers when it starts
  // The first frames always go out whole: that is the shortest possible press.
  if (play(intro, false, deadline) || uxQueueMessagesWaiting(jobs)) return;
  while ((!job.wanted || job.wanted()) && !play(repeat, true, deadline)) {}
}

void playTask(void*) {
  for (;;) {
    Job* job;
    xQueueReceive(jobs, &job, portMAX_DELAY);
    playJob(*job);
    delete job;
  }
}

bool add(Job* job) {
  if (xQueueSend(jobs, &job, 0) == pdTRUE) return true;
  delete job;
  return false;
}

// ---- recording ----------------------------------------------------------------

struct LearnRequest {
  long timeoutMs;
  Recorded done;
};
std::atomic<bool> learning{false}, cancelled{false};

Recording record(long timeoutMs) {
  static rmt_data_t buffer[RMT_MEM_NUM_BLOCKS_4 * RMT_SYMBOLS_PER_CHANNEL_BLOCK];
  Recording out;
  int64_t giveUp = now() + timeoutMs * 1000LL, lastEnd = 0;
  rmtInit(PIN_IR_RECEIVE, RMT_RX_MODE, RMT_MEM_NUM_BLOCKS_4, 1000000);
  rmtSetRxMinThreshold(PIN_IR_RECEIVE, 2);
  rmtSetRxMaxThreshold(PIN_IR_RECEIVE, READING_END_US);
  size_t n = RMT_SYMBOLS_OF(buffer);
  rmtReadAsync(PIN_IR_RECEIVE, buffer, &n);
  for (;;) {
    if (cancelled) { out.error = "cancelled"; break; }
    if (out.frames.empty() ? now() > giveUp : now() > lastEnd + PRESS_END_US) break;
    if (!rmtReceiveCompleted(PIN_IR_RECEIVE)) { vTaskDelay(1); continue; }
    int64_t end = now() - READING_END_US, length = 0;
    std::vector<long> times;
    for (size_t i = 0; i < n; i++) {
      // the receiver's output is low while it sees light; the first time is therefore "on"
      for (long t : {(long)buffer[i].duration0, (long)buffer[i].duration1}) {
        if (t == 0) break;
        times.push_back(t);
        length += t;
      }
    }
    if (times.size() % 2 == 0 && !times.empty()) times.pop_back();
    n = RMT_SYMBOLS_OF(buffer);
    rmtReadAsync(PIN_IR_RECEIVE, buffer, &n);
    bool own = playing || end - length < lightUntil + OWN_ECHO_US;
    if (own || times.empty()) continue;
    times.push_back(1);  // the last pause isn't over: chunks() needs one, its length is unused
    long before = max<int64_t>(end - length - lastEnd, 1);
    for (const Chunk& c : chunks(times)) {
      if (out.frames.size() == MAX_FRAMES) break;
      if (out.frames.empty() && c.times.size() < MIN_FRAME_TIMES) continue;  // noise
      if (!out.frames.empty()) out.gaps.push_back(before);
      out.frames.push_back(c.times);
      before = c.pause;
      lastEnd = end;
    }
    if (out.frames.size() == MAX_FRAMES) break;
  }
  rmtDeinit(PIN_IR_RECEIVE);
  if (out.error.empty() && out.frames.empty()) out.error = "timeout";
  if (!out.frames.empty()) out.gaps.push_back(out.gaps.empty() ? 100000 : out.gaps.back());
  return out;
}

void learnTask(void* arg) {
  auto* request = static_cast<LearnRequest*>(arg);
  Recording result = record(request->timeoutMs);
  learning = false;
  request->done(result);
  delete request;
  vTaskDelete(nullptr);
}

}  // namespace

void irBegin() {
  pinMode(PIN_IR_SEND, OUTPUT);
  digitalWrite(PIN_IR_SEND, LOW);
  rmtInit(PIN_IR_SEND, RMT_TX_MODE, RMT_MEM_NUM_BLOCKS_1, 1000000);
  jobs = xQueueCreate(8, sizeof(Job*));
  xTaskCreatePinnedToCore(playTask, "ir", 8192, nullptr, 10, nullptr, 1);
}

bool irSend(const Signal& s, int count, Done finished) {
  return add(new Job{Job::SEND, s, count, finished, nullptr});
}
bool irHold(const Signal& s, Done started, std::function<bool()> wanted) {
  return add(new Job{Job::HOLD, s, 0, started, wanted});
}
bool irStop(Done stopped) { return add(new Job{Job::STOP, {}, 0, stopped, nullptr}); }

void irDrop() {
  Job* job;
  while (xQueueReceive(jobs, &job, 0) == pdTRUE) delete job;
  irStop(nullptr);
}

bool irLearn(long timeoutMs, Recorded done) {
  if (learning.exchange(true)) return false;
  cancelled = false;
  xTaskCreatePinnedToCore(learnTask, "learn", 8192, new LearnRequest{timeoutMs, done}, 9,
                          nullptr, 1);
  return true;
}
void irCancelLearn() { cancelled = true; }
