// Isolated K0 V2.1.2 conservative gate + NO_VALID_OPPONENT contract.
// NOT linked into sample_player. Decision TU: no sin/cos/pow/hypot/sqrt.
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

namespace k0v212 {
constexpr double kMargin = 1e-12;

inline double up(double x) {
  if (!std::isfinite(x)) return x;
  return std::nextafter(x, std::numeric_limits<double>::infinity());
}
inline double down(double x) {
  if (!std::isfinite(x)) return x;
  return std::nextafter(x, -std::numeric_limits<double>::infinity());
}

enum class Code {
  INVALID_SERVER_PARAMS = 0,
  INVALID_OPPONENT_STATE = 1,
  NUMERIC_CERTIFICATION_FAILED = 2,
  NO_VALID_OPPONENT = 3,
  WITHIN_CONSERVATIVE_TACKLE_ENVELOPE = 4,
  CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE = 5,
};

inline const char * codeName(Code c) {
  switch (c) {
  case Code::INVALID_SERVER_PARAMS: return "INVALID_SERVER_PARAMS";
  case Code::INVALID_OPPONENT_STATE: return "INVALID_OPPONENT_STATE";
  case Code::NUMERIC_CERTIFICATION_FAILED: return "NUMERIC_CERTIFICATION_FAILED";
  case Code::NO_VALID_OPPONENT: return "NO_VALID_OPPONENT";
  case Code::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE: return "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE";
  case Code::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE: return "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE";
  }
  return "INVALID_SERVER_PARAMS";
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

struct Opp {
  int unum = -1;
  double x = 0, y = 0;
  int pos_count = 0;
  bool ghost = false;
  bool valid = true;
};

struct GateResult {
  Code certificate = Code::NO_VALID_OPPONENT;
  int evaluated = 0;
  int limiting_unum = -1;
  double lower_d2 = 0;
  double upper_T2 = 0;
  double threshold = 0;
};

double posRadius(int pos_count, bool ghost) {
  double r = 0.05 + 0.10 * std::min(pos_count, 20);
  if (ghost) r *= 2.0;
  return up(r);
}

Code certifyOne(double ox, double oy, double bx, double by,
                int pos_count, bool ghost, const Params & sp,
                double * out_lower_d2, double * out_upper_T2, double * out_T) {
  if (!std::isfinite(ox) || !std::isfinite(oy) || !std::isfinite(bx) || !std::isfinite(by))
    return Code::INVALID_OPPONENT_STATE;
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
  if (out_lower_d2) *out_lower_d2 = lower_d2;
  if (out_upper_T2) *out_upper_T2 = upper_T2;
  if (out_T) *out_T = T;
  if (!std::isfinite(lower_d2) || !std::isfinite(upper_T2))
    return Code::NUMERIC_CERTIFICATION_FAILED;
  if (lower_d2 > upper_T2) return Code::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE;
  return Code::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE;
}

GateResult gate(double bx, double by, std::vector<Opp> opps, const Params & sp) {
  GateResult out;
  if (!sp.valid()) {
    out.certificate = Code::INVALID_SERVER_PARAMS;
    return out;
  }
  if (!std::isfinite(bx) || !std::isfinite(by)) {
    out.certificate = Code::INVALID_OPPONENT_STATE;
    return out;
  }
  std::sort(opps.begin(), opps.end(),
            [](const Opp & a, const Opp & b) { return a.unum < b.unum; });

  Code best = Code::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE;
  bool have = false;
  int best_unum = -1;
  for (const Opp & o : opps) {
    if (!o.valid) continue;
    double ld2 = 0, ut2 = 0, T = 0;
    Code c = certifyOne(o.x, o.y, bx, by, o.pos_count, o.ghost, sp, &ld2, &ut2, &T);
    if (c == Code::INVALID_OPPONENT_STATE || c == Code::NUMERIC_CERTIFICATION_FAILED) {
      // still counts? taxonomy: nonfinite → INVALID, do not increment evaluated
      // but if valid=true with nonfinite, reject INVALID without increment
      if (!have || static_cast<int>(c) < static_cast<int>(best)) {
        best = c; best_unum = o.unum; have = true;
      } else if (static_cast<int>(c) == static_cast<int>(best) && (best_unum < 0 || o.unum < best_unum)) {
        best_unum = o.unum;
      }
      continue;
    }
    ++out.evaluated;
    out.lower_d2 = ld2;
    out.upper_T2 = ut2;
    out.threshold = T;
    if (!have || static_cast<int>(c) < static_cast<int>(best)) {
      best = c; best_unum = o.unum; have = true;
    } else if (static_cast<int>(c) == static_cast<int>(best) && o.unum < best_unum) {
      best_unum = o.unum;
    }
  }
  if (out.evaluated == 0) {
    // Prefer INVALID_* already seen; else NO_VALID_OPPONENT
    if (have && (best == Code::INVALID_OPPONENT_STATE
                 || best == Code::NUMERIC_CERTIFICATION_FAILED
                 || best == Code::INVALID_SERVER_PARAMS)) {
      out.certificate = best;
      out.limiting_unum = best_unum;
    } else {
      out.certificate = Code::NO_VALID_OPPONENT;
      out.limiting_unum = -1;
    }
    return out;
  }
  out.certificate = best;
  out.limiting_unum = best_unum;
  return out;
}

double percentile(std::vector<double> v, double p) {
  std::sort(v.begin(), v.end());
  const double k = (v.size() - 1) * p / 100.0;
  const size_t f = (size_t)std::floor(k), c = (size_t)std::ceil(k);
  if (f == c) return v[f];
  return v[f] * (c - k) + v[c] * (k - f);
}
} // namespace k0v212

int main(int argc, char ** argv) {
  using namespace k0v212;
  if (!std::numeric_limits<double>::is_iec559) {
    std::printf("NUMERIC_CERTIFICATION_FAILED not_iec559\n");
    return 2;
  }
  if (std::fegetround() != FE_TONEAREST) {
    std::fesetround(FE_TONEAREST);
  }
  if (std::fegetround() != FE_TONEAREST) {
    std::printf("REJECT FE_TONEAREST unavailable\n");
    return 2;
  }

  Params sp;
  int fails = 0;
  auto check = [&](const char * id, bool ok) {
    if (!ok) { std::printf("FAIL %s\n", id); ++fails; }
  };

  check("empty", gate(10, 0, {}, sp).certificate == Code::NO_VALID_OPPONENT);
  check("only_invalid", gate(10, 0, {Opp{1,0,0,0,false,false}}, sp).certificate
        == Code::NO_VALID_OPPONENT);
  check("ghost_far", gate(10, 0, {Opp{5,0,0,0,true,true}}, sp).certificate
        == Code::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE);
  check("near", gate(2, 0, {Opp{2,0,0,0,false,true}}, sp).certificate
        == Code::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE);
  check("nan", gate(10, 0, {Opp{4,std::numeric_limits<double>::quiet_NaN(),0,0,false,true}}, sp)
        .certificate == Code::INVALID_OPPONENT_STATE);
  Params bad = sp; bad.tackle_exponent = std::numeric_limits<double>::quiet_NaN();
  check("bad_params", gate(10, 0, {}, bad).certificate == Code::INVALID_SERVER_PARAMS);
  check("1218", gate(49.20940201569766, -23.148296626411742,
                     {Opp{5, 49.603325943137214, -22.140774799560504, 0, false, true}}, sp)
        .certificate == Code::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE);

  // permutation
  std::vector<Opp> a = {Opp{9,9.5,0,0,false,true}, Opp{1,0,0,0,false,true}, Opp{5,0,0,0,false,false}};
  std::vector<Opp> b = a; std::reverse(b.begin(), b.end());
  auto ga = gate(10, 0, a, sp); auto gb = gate(10, 0, b, sp);
  check("perm", ga.certificate == gb.certificate && ga.limiting_unum == gb.limiting_unum);

  if (argc > 1 && std::string(argv[1]) == "bench") {
    std::vector<double> us0, us1, us11;
    for (int i = 0; i < 3000; ++i) {
      auto t0 = std::chrono::steady_clock::now();
      volatile auto r = gate(5.0, 0.1, {}, sp);
      (void)r;
      us0.push_back(std::chrono::duration<double, std::micro>(
                        std::chrono::steady_clock::now() - t0).count());
    }
    for (int i = 0; i < 3000; ++i) {
      auto t0 = std::chrono::steady_clock::now();
      volatile auto r = gate(5.0 + (i % 50) * 0.01, 0.1,
                             {Opp{1, 0, 0, i % 5, false, true}}, sp);
      (void)r;
      us1.push_back(std::chrono::duration<double, std::micro>(
                        std::chrono::steady_clock::now() - t0).count());
    }
    for (int i = 0; i < 2000; ++i) {
      std::vector<Opp> ops;
      for (int k = 0; k < 11; ++k)
        ops.push_back(Opp{k + 1, k * 0.1, 0, 0, false, true});
      auto t0 = std::chrono::steady_clock::now();
      volatile auto r = gate(4.0, 0.2, ops, sp);
      (void)r;
      us11.push_back(std::chrono::duration<double, std::micro>(
                         std::chrono::steady_clock::now() - t0).count());
    }
    const double p99 = std::max({percentile(us0, 99), percentile(us1, 99), percentile(us11, 99)});
    std::printf("{\"empty_p99_us\":%.6g,\"one_p99_us\":%.6g,\"eleven_p99_us\":%.6g,"
                "\"combined_p99_us\":%.6g,\"budget_us\":400,\"pass\":%s}\n",
                percentile(us0, 99), percentile(us1, 99), percentile(us11, 99), p99,
                p99 <= 400.0 ? "true" : "false");
    return (p99 <= 400.0 && fails == 0) ? 0 : 1;
  }

  if (fails == 0) std::printf("FIXTURES_OK n=8\n");
  else std::printf("FIXTURES_FAILED nfail=%d\n", fails);
  return fails == 0 ? 0 : 1;
}
