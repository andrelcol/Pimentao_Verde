// Isolated K0 V2.1.1 conservative gate — fixtures + benchmark only.
// NOT linked into sample_player. No sin/cos/pow/hypot/sqrt in decision.
#include <cfenv>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <string>
#include <vector>
#include <chrono>
#include <algorithm>
#include <iostream>

#if defined(__GNUC__)
#pragma STDC FENV_ACCESS ON
#endif

namespace {
constexpr double kMargin = 1e-12;
inline double up(double x) {
  if (!std::isfinite(x)) return x;
  return std::nextafter(x, std::numeric_limits<double>::infinity());
}
inline double down(double x) {
  if (!std::isfinite(x)) return x;
  return std::nextafter(x, -std::numeric_limits<double>::infinity());
}

struct Params {
  double tackle_dist = 2.0;
  double tackle_back_dist = 0.0;
  double tackle_width = 1.25;
  double tackle_exponent = 6.0;
  bool valid() const {
    return std::isfinite(tackle_dist) && std::isfinite(tackle_back_dist)
        && std::isfinite(tackle_width) && std::isfinite(tackle_exponent)
        && tackle_dist >= 0 && tackle_back_dist >= 0
        && tackle_width > 0 && tackle_exponent > 0;
  }
};

struct Result {
  const char * decision = "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE";
  double lower_d2 = 0;
  double upper_T2 = 0;
  double threshold = 0;
};

double posRadius(int pos_count, bool ghost) {
  double r = 0.05 + 0.10 * std::min(pos_count, 20);
  if (ghost) r *= 2.0;
  return up(r);
}

Result certify(double ox, double oy, double bx, double by,
               int pos_count, bool ghost, const Params & sp) {
  Result out;
  if (!sp.valid()) { out.decision = "INVALID_SERVER_PARAMS"; return out; }
  if (!std::isfinite(ox) || !std::isfinite(oy) || !std::isfinite(bx) || !std::isfinite(by)) {
    out.decision = "INVALID_OPPONENT_STATE"; return out;
  }
  const double r = posRadius(pos_count, ghost);
  const double ox_lo = down(ox - r), ox_hi = up(ox + r);
  const double oy_lo = down(oy - r), oy_hi = up(oy + r);
  const double dx_lo = down(bx - ox_hi), dx_hi = up(bx - ox_lo);
  const double dy_lo = down(by - oy_hi), dy_hi = up(by - oy_lo);
  auto min_abs = [](double lo, double hi) {
    if (lo <= 0.0 && 0.0 <= hi) return 0.0;
    return std::min(std::fabs(lo), std::fabs(hi));
  };
  const double adx = min_abs(dx_lo, dx_hi);
  const double ady = min_abs(dy_lo, dy_hi);
  const double sx = down(adx * adx);
  const double sy = down(ady * ady);
  const double lower_d2 = down(sx + sy);
  const double Lmax = up(std::max(sp.tackle_dist, sp.tackle_back_dist));
  const double Rc = up(Lmax + sp.tackle_width);
  const double T = up(up(Rc + r) + kMargin);
  const double upper_T2 = up(T * T);
  out.lower_d2 = lower_d2;
  out.upper_T2 = upper_T2;
  out.threshold = T;
  if (!std::isfinite(lower_d2) || !std::isfinite(upper_T2)) {
    out.decision = "NUMERIC_CERTIFICATION_FAILED";
    return out;
  }
  if (lower_d2 > upper_T2) out.decision = "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE";
  else out.decision = "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE";
  return out;
}

double percentile(std::vector<double> v, double p) {
  std::sort(v.begin(), v.end());
  const double k = (v.size() - 1) * p / 100.0;
  const size_t f = (size_t)std::floor(k), c = (size_t)std::ceil(k);
  if (f == c) return v[f];
  return v[f] * (c - k) + v[c] * (k - f);
}
} // namespace

int main(int argc, char ** argv) {
  if (!std::numeric_limits<double>::is_iec559) {
    std::printf("NUMERIC_CERTIFICATION_FAILED not_iec559\n");
    return 2;
  }
  std::fesetround(FE_TONEAREST);
  Params sp;
  int fails = 0;
  auto check = [&](const char * id, bool ok) {
    if (!ok) { std::printf("FAIL %s\n", id); ++fails; }
  };

  check("far", std::strcmp(certify(0,0,10,0,0,false,sp).decision,
                           "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE") == 0);
  check("near", std::strcmp(certify(0,0,2,0,0,false,sp).decision,
                            "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE") == 0);
  check("1218_like", std::strcmp(
      certify(49.603325943137214, -22.140774799560504,
              49.20940201569766, -23.148296626411742, 0, false, sp).decision,
      "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE") == 0);
  check("nan_param", [&]() {
    Params bad = sp; bad.tackle_exponent = std::numeric_limits<double>::quiet_NaN();
    return std::strcmp(certify(0,0,10,0,0,false,bad).decision, "INVALID_SERVER_PARAMS") == 0;
  }());

  // Symbol/audit: this TU must not call forbidden functions — checked by nm below externally.
  if (argc > 1 && std::string(argv[1]) == "bench") {
    std::vector<double> us;
    for (int i = 0; i < 5000; ++i) {
      auto t0 = std::chrono::steady_clock::now();
      volatile auto r = certify(0, 0, 5.0 + (i % 100) * 0.01, 0.1, i % 5, false, sp);
      (void)r;
      us.push_back(std::chrono::duration<double, std::micro>(
                       std::chrono::steady_clock::now() - t0).count());
    }
    // multi opponent worst-ish
    std::vector<double> us2;
    for (int i = 0; i < 2000; ++i) {
      auto t0 = std::chrono::steady_clock::now();
      for (int k = 0; k < 11; ++k)
        (void)certify(k * 0.1, 0, 4.0, 0.2, 0, false, sp);
      us2.push_back(std::chrono::duration<double, std::micro>(
                        std::chrono::steady_clock::now() - t0).count());
    }
    const double p99 = percentile(us, 99);
    const double p99m = percentile(us2, 99);
    const double combined = std::max(p99, p99m);
    std::printf("{\"p50_us\":%.6g,\"p90_us\":%.6g,\"p99_us\":%.6g,\"max_us\":%.6g,"
                "\"multi11_p99_us\":%.6g,\"combined_p99_us\":%.6g,\"budget_us\":400,\"pass\":%s}\n",
                percentile(us, 50), percentile(us, 90), p99, *std::max_element(us.begin(), us.end()),
                p99m, combined, combined <= 400.0 ? "true" : "false");
    return combined <= 400.0 && fails == 0 ? 0 : 1;
  }

  if (fails == 0) std::printf("FIXTURES_OK n=4\n");
  else std::printf("FIXTURES_FAILED nfail=%d\n", fails);
  return fails == 0 ? 0 : 1;
}
