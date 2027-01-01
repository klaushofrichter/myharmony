#include "messages.h"

#include <Arduino.h>
#include <cJSON.h>
#include <cmath>

#include "boards.h"
#include "ir.h"
#include "net.h"
#include "protocol.h"

namespace {

struct Json {  // frees itself
  cJSON* p;
  explicit Json(cJSON* p) : p(p) {}
  ~Json() { cJSON_Delete(p); }
  Json(const Json&) = delete;
  std::string text() const {
    char* s = cJSON_PrintUnformatted(p);
    std::string out = s ? s : "{}";
    cJSON_free(s);
    return out;
  }
};

long idOf(const cJSON* message) {
  const cJSON* id = cJSON_GetObjectItemCaseSensitive(message, "id");
  return cJSON_IsNumber(id) ? (long)id->valuedouble : 0;
}

cJSON* answer(long id) {
  cJSON* o = cJSON_CreateObject();
  cJSON_AddNumberToObject(o, "id", id);
  cJSON_AddBoolToObject(o, "ok", true);
  return o;
}

void ok(long id, const Reply& reply) { reply(Json(answer(id)).text()); }

void fail(long id, const Reply& reply, const char* error, const std::string& message) {
  Json o(cJSON_CreateObject());
  cJSON_AddNumberToObject(o.p, "id", id);
  cJSON_AddBoolToObject(o.p, "ok", false);
  cJSON_AddStringToObject(o.p, "error", error);
  cJSON_AddStringToObject(o.p, "message", message.c_str());
  reply(o.text());
}

bool whole(const cJSON* item, long& out) {
  if (!cJSON_IsNumber(item) || fabs(item->valuedouble) > 1e9) return false;
  out = (long)item->valuedouble;
  return out == item->valuedouble;
}

bool field(const cJSON* message, const char* name, long& out) {
  return whole(cJSON_GetObjectItemCaseSensitive(message, name), out);
}

bool times(const cJSON* message, const char* name, std::vector<long>& out) {
  const cJSON* list = cJSON_GetObjectItemCaseSensitive(message, name);
  if (!cJSON_IsArray(list)) return false;
  const cJSON* item;
  cJSON_ArrayForEach(item, list) {
    long t;
    if (out.size() > MAX_TIMES || !whole(item, t)) return false;
    out.push_back(t);
  }
  return true;
}

void hello(long id, const Reply& reply) {
  Json o(answer(id));
  cJSON_AddNumberToObject(o.p, "protocol", 1);
  cJSON_AddStringToObject(o.p, "board", BOARD_NAME);
  cJSON_AddStringToObject(o.p, "version", FIRMWARE_VERSION);
  cJSON_AddStringToObject(o.p, "mac", macAddress().c_str());
  cJSON* features = cJSON_AddArrayToObject(o.p, "features");
  cJSON_AddItemToArray(features, cJSON_CreateString("ir"));
  cJSON_AddNumberToObject(o.p, "rssi", wifiSignal());
  cJSON_AddNumberToObject(o.p, "uptime_s", esp_timer_get_time() / 1000000);
  reply(o.text());
}

void play(const cJSON* message, bool hold, long id, const Reply& reply,
          const std::function<bool()>& present) {
  Signal s;
  long count = 0;
  std::string error = "carrier, intro and repeat are needed";
  bool complete = field(message, "carrier", s.carrier) && times(message, "intro", s.intro) &&
                  times(message, "repeat", s.repeat) &&
                  (hold || field(message, "count", count));
  if (!complete || !checkSignal(s.carrier, s.intro, s.repeat, count, error)) {
    return fail(id, reply, "invalid", error);
  }
  Done done = [id, reply] { ok(id, reply); };
  if (!(hold ? irHold(s, done, present) : irSend(s, count, done))) {
    fail(id, reply, "busy", "too many signals are waiting");
  }
}

void learn(const cJSON* message, long id, const Reply& reply) {
  long timeout;
  if (!field(message, "timeout_ms", timeout) || timeout < 100 || timeout > 60000) {
    return fail(id, reply, "invalid", "timeout_ms is out of range");
  }
  bool started = irLearn(timeout, [id, reply](const Recording& r) {
    if (!r.error.empty()) return fail(id, reply, r.error.c_str(), "nothing was recorded");
    Json o(answer(id));
    cJSON* frames = cJSON_AddArrayToObject(o.p, "frames");
    for (auto& frame : r.frames) {
      cJSON* list = cJSON_CreateArray();
      for (long t : frame) cJSON_AddItemToArray(list, cJSON_CreateNumber(t));
      cJSON_AddItemToArray(frames, list);
    }
    cJSON* gaps = cJSON_AddArrayToObject(o.p, "gaps");
    for (long t : r.gaps) cJSON_AddItemToArray(gaps, cJSON_CreateNumber(t));
    reply(o.text());
  });
  if (!started) fail(id, reply, "busy", "already learning");
}

const char* text(const cJSON* message, const char* name) {
  const cJSON* item = cJSON_GetObjectItemCaseSensitive(message, name);
  return cJSON_IsString(item) ? item->valuestring : nullptr;
}

}  // namespace

void handleMessage(const char* input, bool usb, Reply reply, std::function<bool()> present) {
  Json message(shallow(input) ? cJSON_Parse(input) : nullptr);
  const char* type = message.p ? text(message.p, "type") : nullptr;
  long id = message.p ? idOf(message.p) : 0;
  if (!type) return fail(id, reply, "invalid", "not a message");
  std::string t = type;
  if (t == "hello") return hello(id, reply);
  if (t == "ir.send") return play(message.p, false, id, reply, present);
  if (t == "ir.hold") return play(message.p, true, id, reply, present);
  if (t == "ir.keep") return ok(id, reply);  // its arrival is what counts
  if (t == "ir.learn") return learn(message.p, id, reply);
  if (t == "ir.stop") {
    if (!irStop([id, reply] { ok(id, reply); })) fail(id, reply, "busy", "too much is waiting");
    return;
  }
  if (t == "ir.cancel") {
    irCancelLearn();
    return ok(id, reply);
  }
  if (usb && t == "wifi.set") {
    const char *ssid = text(message.p, "ssid"), *password = text(message.p, "password"),
               *token = text(message.p, "token");
    if (!ssid || !*ssid || strlen(ssid) > 32 || !password || strlen(password) > 64 || !token ||
        strlen(token) < 32 || strlen(token) > 128) {
      return fail(id, reply, "invalid",
                  "needed: ssid (up to 32), password (up to 64), token (32 to 128 characters)");
    }
    if (!wifiSet(ssid, password, token)) return fail(id, reply, "invalid", "could not be stored");
    return ok(id, reply);
  }
  if (usb && t == "wifi.status") {
    Json o(answer(id));
    cJSON_AddBoolToObject(o.p, "connected", wifiUp());
    cJSON_AddStringToObject(o.p, "address", wifiAddress().c_str());
    cJSON_AddStringToObject(o.p, "name", hostName().c_str());
    return reply(o.text());
  }
  fail(id, reply, "unknown_type", "unknown type");
}

void handleDisconnect() {
  irDrop();
  irCancelLearn();
}
