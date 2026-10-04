// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0_v212_gate.h
  \brief K0 V2.1.2 conservative orientation-independent tackle gate (pure).
  Geometry identical to V2.1.1; empty evaluated set → NO_VALID_OPPONENT.
  No PlayerAgent / WorldModel / intention mutation.
*/
#ifndef P9_PRESSURE_RELIEF_TOUCH_K0_V212_GATE_H
#define P9_PRESSURE_RELIEF_TOUCH_K0_V212_GATE_H

#include <rcsc/geom/vector_2d.h>

#include <string>
#include <vector>

namespace P9PressureReliefTouchK0V212 {

constexpr double kNumericMargin = 1e-12;

struct LiveTackleServerParams {
    double tackle_dist = 0.0;
    double tackle_back_dist = 0.0;
    double tackle_width = 0.0;
    double tackle_exponent = 0.0;
    bool valid() const;
};

struct OpponentSnapshot {
    int unum = -1;
    rcsc::Vector2D pos;
    bool valid = true;
    bool ghost = false;
    int pos_count = 0;
    //! Diagnostic only — not used in decision.
    double body_deg = 0.0;
    bool body_valid = true;
    int body_count = 0;
};

struct BallSnapshot {
    rcsc::Vector2D pos;
};

struct WorldSnapshot {
    BallSnapshot ball;
    std::vector<OpponentSnapshot> opponents;
};

struct K0V1Lite {
    bool eligible = false;
    std::string exclusion_reason;
    std::string candidate_id;
    std::string relief_class;
    double direction_deg = 0.0;
    rcsc::Vector2D touch_target;
    double requested_first_speed = 0.0;
};

enum class CertificateType {
    INVALID_SERVER_PARAMS = 0,
    INVALID_OPPONENT_STATE = 1,
    NUMERIC_CERTIFICATION_FAILED = 2,
    NO_VALID_OPPONENT = 3,
    WITHIN_CONSERVATIVE_TACKLE_ENVELOPE = 4,
    CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE = 5,
};

inline bool isSafeAccept( CertificateType c )
{
    return c == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE;
}

inline const char * certificateTypeName( CertificateType c )
{
    switch ( c )
    {
    case CertificateType::INVALID_SERVER_PARAMS: return "INVALID_SERVER_PARAMS";
    case CertificateType::INVALID_OPPONENT_STATE: return "INVALID_OPPONENT_STATE";
    case CertificateType::NUMERIC_CERTIFICATION_FAILED: return "NUMERIC_CERTIFICATION_FAILED";
    case CertificateType::NO_VALID_OPPONENT: return "NO_VALID_OPPONENT";
    case CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE: return "WITHIN_CONSERVATIVE_TACKLE_ENVELOPE";
    case CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE:
        return "CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE";
    }
    return "INVALID_SERVER_PARAMS";
}

struct PerOpponentDecision {
    int unum = -1;
    bool evaluated = false;
    bool skipped_invalid = false;
    std::string inclusion_or_exclusion;
    CertificateType certificate = CertificateType::NO_VALID_OPPONENT;
    double pos_radius = 0.0;
    double Lmax = 0.0;
    double R_conservative = 0.0;
    double threshold = 0.0;
    double lower_d2 = 0.0;
    double upper_threshold_d2 = 0.0;
    //! Diagnostic: lower_d2 - upper_threshold_d2 (binary). Valid when evaluated
    //! and certificate is SAFE or WITHIN.
    double signed_margin_d2 = 0.0;
    bool has_signed_margin = false;
    bool ghost = false;
    int pos_count = 0;
    double runtime_us = 0.0;
};

struct K0V212Decision {
    bool v1_eligible = false;
    bool v212_eligible = false;
    bool reject = true;
    CertificateType certificate = CertificateType::NO_VALID_OPPONENT;
    int evaluated_valid_opponent_count = 0;
    //! Diagnostic argmin(signed_margin); -1 means null / not applicable.
    int limiting_opponent_unum = -1;
    //! Validation-failure opponent; never overloaded onto limiting_opponent_unum.
    int failure_opponent_unum = -1;
    bool has_limiting_margin = false;
    double limiting_lower_d2 = 0.0;
    double limiting_upper_threshold_d2 = 0.0;
    double certificate_margin_lower_d2_minus_upper_T2 = 0.0;
    std::string exclusion_reason;
    std::vector<PerOpponentDecision> per_opponent;
    LiveTackleServerParams params_used;
    double Lmax = 0.0;
    double R_conservative = 0.0;
    int rounding_mode = 0; // fegetround() value observed
    bool rounding_ok = false;
    double gate_runtime_us = 0.0;
};

double upward( double x );
double downward( double x );
double posRadius( int pos_count, bool ghost );
double LmaxOf( const LiveTackleServerParams & sp );
double Rconservative( const LiveTackleServerParams & sp );

PerOpponentDecision certifyOpponent( const OpponentSnapshot & opp,
                                     const BallSnapshot & ball,
                                     const LiveTackleServerParams & sp );

K0V212Decision evaluateP9PressureReliefTouchK0V212(
    const K0V1Lite & v1,
    const WorldSnapshot & world,
    const LiveTackleServerParams & params );

std::string doubleToHex( double x );

} // namespace P9PressureReliefTouchK0V212

#endif
