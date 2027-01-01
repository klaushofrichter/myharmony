#include "net.h"

#include <Arduino.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WiFi.h>
#include <cJSON.h>
#include <esp_http_server.h>
#include <esp_ota_ops.h>
#include <lwip/sockets.h>

#include <atomic>
#include <memory>
#include <mutex>

#include "boards.h"
#include "messages.h"
#include "protocol.h"

// The core would otherwise accept a new version before it has shown that it works.
extern "C" bool verifyRollbackLater() { return true; }

namespace {

constexpr size_t MAX_MESSAGE = 16384;
constexpr uint32_t PING_MS = 5000, SILENCE_MS = 15000,
                   HOLD_SILENCE_MS = 2500, RETRY_WIFI_MS = 20000;
constexpr uint32_t PROVE_MS = 60000;  // a new version must be on the Wi-Fi by then
const char BOARD_TAG[] = "myharmony-board:" BOARD_NAME ";";  // in every image, see update()

httpd_handle_t server = nullptr;
std::mutex settingsLock;
std::string ssid, password, token;
bool unproven = false;
std::atomic<uint32_t> restartAt{0};

// Changed in the web server's task only. The number tells a client from a later one that
// happens to get the same socket.
int client = -1;
std::atomic<uint32_t> clientNumber{0}, lastHeard{0};  // also read by the infrared task

bool rightToken(const std::string& given) {
  std::lock_guard<std::mutex> lock(settingsLock);
  return sameToken(token, given);
}

bool allowed(httpd_req_t* request) {
  char header[160];
  if (httpd_req_get_hdr_value_str(request, "Authorization", header, sizeof header) != ESP_OK) {
    return false;
  }
  std::string given = header, scheme = "Bearer ";
  return given.compare(0, scheme.size(), scheme) == 0 && rightToken(given.substr(scheme.size()));
}

void sendFrame(httpd_ws_type_t type, const uint8_t* data, size_t size) {
  httpd_ws_frame_t frame = {};
  frame.type = type;
  frame.payload = const_cast<uint8_t*>(data);
  frame.len = size;
  if (httpd_ws_send_frame_async(server, client, &frame) != ESP_OK) {
    httpd_sess_trigger_close(server, client);
  }
}

// Answers come from the infrared tasks too: hand them to the web server's task.
void answer(uint32_t number, const std::string& text) {
  struct Work { uint32_t number; std::string text; };
  auto* work = new Work{number, text};
  auto run = [](void* arg) {
    std::unique_ptr<Work> w(static_cast<Work*>(arg));
    if (client >= 0 && w->number == clientNumber) {
      sendFrame(HTTPD_WS_TYPE_TEXT, (const uint8_t*)w->text.data(), w->text.size());
    }
  };
  if (httpd_queue_work(server, run, work) != ESP_OK) delete work;
}

// The web server answers the handshake without asking us, and its headers are gone by the
// time a message arrives. So the first message must be "hello" with the token; until then
// the connection gets no answer and changes nothing.
bool isHello(const char* text) {
  if (!shallow(text)) return false;
  cJSON* message = cJSON_Parse(text);
  const cJSON* type = cJSON_GetObjectItemCaseSensitive(message, "type");
  const cJSON* given = cJSON_GetObjectItemCaseSensitive(message, "token");
  bool ok = cJSON_IsString(type) && strcmp(type->valuestring, "hello") == 0 &&
            cJSON_IsString(given) && rightToken(given->valuestring);
  cJSON_Delete(message);
  return ok;
}

void newClient(int fd) {
  int old = client;
  client = fd;
  clientNumber++;
  lastHeard = millis();
  if (old >= 0) {
    handleDisconnect();
    httpd_sess_trigger_close(server, old);
  }
}

esp_err_t webSocket(httpd_req_t* request) {
  if (request->method == HTTP_GET) {  // an ordinary page request
    httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "this is a WebSocket");
    return ESP_FAIL;
  }
  int fd = httpd_req_to_sockfd(request);
  bool known = fd == client;
  httpd_ws_frame_t frame = {};
  if (httpd_ws_recv_frame(request, &frame, 0) != ESP_OK) return ESP_FAIL;
  if (frame.len > (known ? MAX_MESSAGE : 512)) return ESP_FAIL;  // ESP_FAIL closes
  std::vector<uint8_t> data(frame.len + 1);  // ends with a 0
  frame.payload = data.data();
  if (frame.len && httpd_ws_recv_frame(request, &frame, frame.len) != ESP_OK) return ESP_FAIL;
  if (!known) {
    if (frame.type != HTTPD_WS_TYPE_TEXT || !isHello((const char*)data.data())) return ESP_FAIL;
    newClient(fd);
  }
  lastHeard = millis();
  switch (frame.type) {
    case HTTPD_WS_TYPE_TEXT: {
      if (!frame.final) return ESP_FAIL;
      uint32_t number = clientNumber;
      handleMessage((const char*)data.data(), false,
                    [number](const std::string& text) { answer(number, text); },
                    [number] {  // when the Wi-Fi vanishes nobody closes the connection
                      uint32_t heard = lastHeard;  // before the clock, or it could be "later"
                      return number == clientNumber && millis() - heard < HOLD_SILENCE_MS;
                    });
      return ESP_OK;
    }
    case HTTPD_WS_TYPE_PING:
      sendFrame(HTTPD_WS_TYPE_PONG, data.data(), frame.len);
      return ESP_OK;
    case HTTPD_WS_TYPE_PONG:
      return ESP_OK;
    case HTTPD_WS_TYPE_CLOSE:
      sendFrame(HTTPD_WS_TYPE_CLOSE, data.data(), min<size_t>(frame.len, 2));
      return ESP_FAIL;
    default:
      return ESP_FAIL;
  }
}

void checkClient(void*) {
  if (client < 0) return;
  if (millis() - lastHeard > SILENCE_MS) httpd_sess_trigger_close(server, client);
  else sendFrame(HTTPD_WS_TYPE_PING, nullptr, 0);
}

esp_err_t opened(httpd_handle_t, int fd) {
  // An answer goes out in two small parts; without this the second waits up to 0.25 s.
  int yes = 1;
  setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof yes);
  // When connections run out the least recently used is closed: never the client.
  if (client >= 0) httpd_sess_update_lru_counter(server, client);
  return ESP_OK;
}

void closed(httpd_handle_t, int fd) {
  if (fd == client) {
    client = -1;
    handleDisconnect();
  }
  close(fd);
}

// ---- updates --------------------------------------------------------------------

const char* receive(httpd_req_t* request) {  // nullptr: done; otherwise what went wrong
  const esp_partition_t* slot = esp_ota_get_next_update_partition(nullptr);
  size_t left = request->content_len;
  if (!slot || left == 0 || left > slot->size) return "wrong size";
  esp_ota_handle_t ota;
  if (esp_ota_begin(slot, OTA_WITH_SEQUENTIAL_WRITES, &ota) != ESP_OK) {
    return "cannot update now, try again in a minute";
  }
  Finder tag(BOARD_TAG);
  std::vector<char> buffer(4096);
  int silent = 0;
  while (left > 0) {
    int n = httpd_req_recv(request, buffer.data(), min(left, buffer.size()));
    if (n == HTTPD_SOCK_ERR_TIMEOUT && ++silent < 3) continue;
    if (n <= 0 || esp_ota_write(ota, buffer.data(), n) != ESP_OK) {
      esp_ota_abort(ota);
      return "the transfer failed";
    }
    silent = 0;
    tag.add(buffer.data(), n);
    left -= n;
  }
  if (!tag.found()) {
    esp_ota_abort(ota);
    return "not a myharmony image for this board";
  }
  if (esp_ota_end(ota) != ESP_OK) return "the image is damaged";
  if (esp_ota_set_boot_partition(slot) != ESP_OK) return "cannot select the new version";
  return nullptr;
}

esp_err_t update(httpd_req_t* request) {
  if (!allowed(request)) {
    httpd_resp_send_err(request, HTTPD_401_UNAUTHORIZED, "wrong token");
    return ESP_FAIL;
  }
  handleDisconnect();  // no signal may play while the flash is busy
  const char* problem = receive(request);
  if (problem) {
    httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, problem);
    return ESP_FAIL;
  }
  httpd_resp_sendstr(request, "updated");
  restartAt = millis() + 1000;
  return ESP_OK;
}

void startServer() {
  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.stack_size = 8192;
  config.max_open_sockets = 5;
  config.lru_purge_enable = true;
  config.open_fn = opened;
  config.close_fn = closed;
  if (httpd_start(&server, &config) != ESP_OK) {
    server = nullptr;
    return;
  }
  httpd_uri_t ws = {};
  ws.uri = "/ws";
  ws.method = HTTP_GET;
  ws.handler = webSocket;
  ws.is_websocket = true;
  ws.handle_ws_control_frames = true;
  httpd_register_uri_handler(server, &ws);
  httpd_uri_t up = {};
  up.uri = "/update";
  up.method = HTTP_POST;
  up.handler = update;
  httpd_register_uri_handler(server, &up);
}

void joinWifi() {
  WiFi.disconnect();
  if (!ssid.empty()) WiFi.begin(ssid.c_str(), password.c_str());
}

}  // namespace

void netBegin() {
  Preferences store;
  if (store.begin("wifi", true)) {
    ssid = store.getString("ssid", "").c_str();
    password = store.getString("password", "").c_str();
    token = store.getString("token", "").c_str();
    store.end();
  }
  esp_ota_img_states_t state;
  unproven = esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
             state == ESP_OTA_IMG_PENDING_VERIFY;
  WiFi.persistent(false);  // the settings are kept above
  WiFi.setHostname(hostName().c_str());
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // sleeping adds up to 0.3 s to every button
  joinWifi();
}

void netLoop() {
  static uint32_t lastPing = 0, lastTry = 0;
  static bool named = false;
  uint32_t now = millis();
  if (restartAt && (int32_t)(now - restartAt) >= 0) ESP.restart();
  if (wifiUp()) {
    lastTry = now;
    if (!server) startServer();
    if (!named) named = MDNS.begin(hostName().c_str());
    if (server && unproven) {
      esp_ota_mark_app_valid_cancel_rollback();
      unproven = false;
    }
  } else if (now - lastTry > RETRY_WIFI_MS) {
    lastTry = now;
    joinWifi();
  }
  if (unproven && now > PROVE_MS) esp_ota_mark_app_invalid_rollback_and_reboot();
  if (server && now - lastPing > PING_MS) {
    lastPing = now;
    httpd_queue_work(server, checkClient, nullptr);
  }
}

bool wifiSet(const char* newSsid, const char* newPassword, const char* newToken) {
  Preferences store;
  if (!store.begin("wifi", false)) return false;
  bool saved = store.putString("ssid", newSsid) && store.putString("token", newToken);
  store.putString("password", newPassword);  // returns 0 for an open network's empty one
  saved = saved && store.getString("password", "-") == newPassword;
  store.end();
  {
    std::lock_guard<std::mutex> lock(settingsLock);
    ssid = newSsid;
    password = newPassword;
    token = newToken;
  }
  if (server) {  // a client with the old token has to come back with the new one
    httpd_queue_work(server, [](void*) {
      if (client >= 0) httpd_sess_trigger_close(server, client);
    }, nullptr);
  }
  joinWifi();
  return saved;
}

bool wifiUp() { return WiFi.status() == WL_CONNECTED; }
int wifiSignal() { return wifiUp() ? WiFi.RSSI() : 0; }
std::string wifiAddress() { return wifiUp() ? WiFi.localIP().toString().c_str() : ""; }

std::string macAddress() {
  uint64_t m = ESP.getEfuseMac();
  char s[18];
  snprintf(s, sizeof s, "%02x:%02x:%02x:%02x:%02x:%02x", (int)(m & 255), (int)(m >> 8 & 255),
           (int)(m >> 16 & 255), (int)(m >> 24 & 255), (int)(m >> 32 & 255), (int)(m >> 40 & 255));
  return s;
}

std::string hostName() {
  std::string m = macAddress();
  return "myharmony-" + m.substr(12, 2) + m.substr(15, 2);
}
