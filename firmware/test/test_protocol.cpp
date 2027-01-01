// Runs on the computer, not the board: firmware/test/run.sh
#include "../myharmony/protocol.h"

#include <cstdio>
#include <cstdlib>

static int checks = 0;
#define CHECK(x) do { checks++; if (!(x)) { printf("line %d failed: %s\n", __LINE__, #x); exit(1); } } while (0)

static bool good(long carrier, std::vector<long> intro, std::vector<long> repeat, long count) {
  std::string error;
  bool ok = checkSignal(carrier, intro, repeat, count, error);
  CHECK(ok == error.empty());
  return ok;
}

int main() {
  std::vector<long> ok{500, 20000}, full(512, 500), over(514, 500);
  CHECK(good(38000, ok, ok, 0));
  CHECK(good(30000, full, full, 20));
  CHECK(good(60000, ok, ok, 0));
  CHECK(!good(29999, ok, ok, 0));
  CHECK(!good(60001, ok, ok, 0));
  CHECK(!good(38000, ok, ok, -1));
  CHECK(!good(38000, ok, ok, 21));
  CHECK(!good(38000, over, ok, 0));
  CHECK(!good(38000, ok, over, 0));
  CHECK(!good(38000, {}, ok, 0));
  CHECK(!good(38000, {500}, ok, 0));
  CHECK(!good(38000, {500, 0}, ok, 0));
  CHECK(!good(38000, ok, {-5, 500}, 0));
  CHECK(good(38000, {20000, 500000}, ok, 0));   // the longest times allowed
  CHECK(!good(38000, {20001, 500}, ok, 0));     // the LED must not stay on
  CHECK(!good(38000, {500, 500001}, ok, 0));

  auto c = chunks({9000, 4500, 560, 40000, 9000, 2250, 560, 97000});
  CHECK(c.size() == 2);
  CHECK((c[0].times == std::vector<long>{9000, 4500, 560}) && c[0].pause == 40000);
  CHECK((c[1].times == std::vector<long>{9000, 2250, 560}) && c[1].pause == 97000);
  c = chunks({500, 700, 500, 300});             // a short last pause is a pause too
  CHECK(c.size() == 1 && c[0].times.size() == 3 && c[0].pause == 300);
  c = chunks({12000, 9999, 500, 10000});        // a long on time never splits
  CHECK(c.size() == 1 && c[0].times.size() == 3 && c[0].pause == 10000);

  CHECK(sameToken("abc", "abc"));
  CHECK(!sameToken("abc", "abd"));
  CHECK(!sameToken("abc", "ab"));
  CHECK(!sameToken("", ""));                    // no token set: nobody gets in
  CHECK(shallow("{\"a\":[[1],[2]]}"));
  CHECK(shallow("{\"a\":\"[[[[[[ \\\" [[[[[[\"}"));  // brackets in a text don't count
  CHECK(!shallow("[[[[[1]]]]]"));
  CHECK(!shallow(std::string(512, '[').c_str()));
  CHECK(!shallow("{\"a\":\"x\\\\\",\"b\":[[[[{"));   // the text ends after two backslashes

  for (size_t step = 1; step < 9; step++) {      // found however the text is cut up
    std::string text = "xxboard:board:one;yy";
    Finder one("board:one;"), two("board:two;");
    for (size_t i = 0; i < text.size(); i += step) {
      std::string part = text.substr(i, step);
      one.add(part.data(), part.size());
      two.add(part.data(), part.size());
    }
    CHECK(one.found() && !two.found());
  }
  printf("%d checks passed\n", checks);
}
