// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0_v21_gate.h
  \brief K0 V2.1 certified same-cycle tackle gate (pure library).
  No PlayerAgent mutation. Shared by runtime / fixtures / replay / benchmark.
*/
#ifndef P9_PRESSURE_RELIEF_TOUCH_K0_V21_GATE_H
#define P9_PRESSURE_RELIEF_TOUCH_K0_V21_GATE_H

#include <rcsc/geom/vector_2d.h>

#include <string>
#include <vector>

namespace P9PressureReliefTouchK0V21 {

constexpr double kEps = 1e-15;
constexpr double kFaultL = 1e-5;
constexpr int kNodeLimit = 2000;
constexpr int kDepthLimit = 24;
constexpr double kMinPosWidth = 1e-6;
constexpr double kMinAngleWidthDeg = 0.01;

struct LiveTackleServerParams {
    double tackle_dist = 0.0;
    double tackle_back_dist = 0.0;
    double tackle_width = 0.0;
    double tackle_exponent = 0.0;
    bool valid() const;
};

struct ObservationUncertainty {
    double pos_radius_m = 0.0;
    double body_halfwidth_deg = 0.0;
    bool full_body_sweep = false;
    bool ghost = false;
    int pos_count = 0;
    int body_count = 0;
};

struct OpponentSnapshot {
    int unum = -1;
    rcsc::Vector2D pos;
    double body_deg = 0.0;
    bool body_valid = true;
    bool valid = true;
    bool ghost = false;
    int pos_count = 0;
    int body_count = 0;
};

struct BallSnapshot {
    rcsc::Vector2D pos;
};

//! Build uncertainty envelope (V2 ageing model; continuous body interval).
ObservationUncertainty uncertaintyFromCounts( int pos_count,
                                              int body_count,
                                              bool ghost,
                                              bool body_valid );

enum class CertificateType {
    CERTIFIED_SAFE_OUTER_RADIUS,
    CERTIFIED_SAFE_INTERVAL,
    NOMINAL_TACKLE_THREAT,
    UNCERTAINTY_TACKLE_THREAT,
    TACKLE_BOUND_UNRESOLVED,
    INVALID_SERVER_PARAMS
};

inline bool isSafeAccept( CertificateType c )
{
    return c == CertificateType::CERTIFIED_SAFE_OUTER_RADIUS
        || c == CertificateType::CERTIFIED_SAFE_INTERVAL;
}

inline const char * certificateTypeName( CertificateType c )
{
    switch ( c )
    {
    case CertificateType::CERTIFIED_SAFE_OUTER_RADIUS: return "CERTIFIED_SAFE_OUTER_RADIUS";
    case CertificateType::CERTIFIED_SAFE_INTERVAL: return "CERTIFIED_SAFE_INTERVAL";
    case CertificateType::NOMINAL_TACKLE_THREAT: return "NOMINAL_TACKLE_THREAT";
    case CertificateType::UNCERTAINTY_TACKLE_THREAT: return "UNCERTAINTY_TACKLE_THREAT";
    case CertificateType::TACKLE_BOUND_UNRESOLVED: return "TACKLE_BOUND_UNRESOLVED";
    case CertificateType::INVALID_SERVER_PARAMS: return "INVALID_SERVER_PARAMS";
    }
    return "INVALID_SERVER_PARAMS";
}

struct CertifiedTackleDecision {
    CertificateType certificate = CertificateType::INVALID_SERVER_PARAMS;
    double nominal_probability = 0.0;
    double certified_upper_probability = 0.0;
    double outer_radius = 0.0;
    double distance_lower_bound = 0.0;
    int nodes_visited = 0;
    int max_depth = 0;
    int front_back_branches = 0;
    int cells_safe = 0;
    int cells_threat = 0;
    int cells_unresolved = 0;
    bool resolved_safe = false;
    std::string threat_or_unresolved_reason;
    double runtime_us = 0.0;
    // optional diagnostics
    double relative_ball_x = 0.0;
    double relative_ball_y = 0.0;
    bool front = true;
};

struct BnBLimits {
    int node_limit = kNodeLimit;
    int depth_limit = kDepthLimit;
    double min_position_width = kMinPosWidth;
    double min_angle_width_deg = kMinAngleWidthDeg;
};

CertifiedTackleDecision evaluateSameCycleTackleThreatV21(
    const OpponentSnapshot & opponent,
    const BallSnapshot & ball,
    const ObservationUncertainty & uncertainty,
    const LiveTackleServerParams & params,
    const BnBLimits & limits = BnBLimits() );

struct K0V1Lite {
    bool eligible = false;
    std::string exclusion_reason;
    std::string candidate_id;
    std::string relief_class;
    double direction_deg = 0.0;
    rcsc::Vector2D touch_target;
    double requested_first_speed = 0.0;
};

struct WorldSnapshot {
    BallSnapshot ball;
    std::vector<OpponentSnapshot> opponents;
};

struct K0V21Decision {
    bool v1_eligible = false;
    bool collision_gate_rejected = false;
    bool v21_eligible = false;
    CertificateType aggregate_certificate = CertificateType::CERTIFIED_SAFE_OUTER_RADIUS;
    int threatening_opponent_unum = -1;
    double maximum_upper_probability = 0.0;
    double maximum_nominal_probability = 0.0;
    std::string exclusion_reason; // OPPONENT_SAME_CYCLE_TACKLE_CAPABLE | ...
    std::vector<CertifiedTackleDecision> per_opponent;
    LiveTackleServerParams params_used;
    double gate_runtime_us = 0.0;
};

K0V21Decision evaluateP9PressureReliefTouchK0V21(
    const K0V1Lite & v1,
    const WorldSnapshot & world,
    const LiveTackleServerParams & params,
    const BnBLimits & limits = BnBLimits() );

double outerRadiusUnion( const LiveTackleServerParams & params );
double nominalTackleProbability( const rcsc::Vector2D & opp_pos,
                                 double body_deg,
                                 const rcsc::Vector2D & ball_pos,
                                 const LiveTackleServerParams & params,
                                 double * out_rel_x = nullptr,
                                 double * out_rel_y = nullptr,
                                 bool * out_front = nullptr );

std::string doubleToHex( double x );

} // namespace P9PressureReliefTouchK0V21

#endif
