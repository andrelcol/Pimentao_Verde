// -*-c++-*-
/*!
  \file k0_v21_fixtures_main.cpp
  \brief C++ fixtures for K0 V2.1 certified tackle gate. Prints FIXTURES_OK.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v21_gate.h"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

using namespace P9PressureReliefTouchK0V21;

struct Case {
    std::string id;
    bool ok = false;
    std::string detail;
};

static LiveTackleServerParams defaultParams()
{
    LiveTackleServerParams p;
    p.tackle_dist = 2.0;
    p.tackle_back_dist = 0.0;
    p.tackle_width = 1.25;
    p.tackle_exponent = 6.0;
    return p;
}

static OpponentSnapshot oppAt( double x, double y, double body,
                               double pr = 0, double hw = 0, bool sweep = false )
{
    OpponentSnapshot o;
    o.unum = 5;
    o.pos = rcsc::Vector2D( x, y );
    o.body_deg = body;
    o.body_valid = true;
    o.valid = true;
    o.ghost = false;
    // encode uncertainty via counts approximation; callers override via direct unc in evaluate
    o.pos_count = 0;
    o.body_count = 0;
    (void)pr; (void)hw; (void)sweep;
    return o;
}

int
main()
{
    std::vector<Case> cases;
    auto check = [&]( const std::string & id, bool ok, const std::string & detail = "" )
    {
        cases.push_back( Case{ id, ok, detail } );
        if ( ! ok ) std::cerr << "FAIL " << id << " " << detail << "\n";
    };

    const LiveTackleServerParams sp = defaultParams();
    BallSnapshot ball;

    // --- Interval path quartet (ETAPA 0) ---
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u;
        u.pos_radius_m = 0.0; u.body_halfwidth_deg = 0.0;
        ball.pos = rcsc::Vector2D( 2.05, 0.0 );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "interval_safe", d.certificate == CertificateType::CERTIFIED_SAFE_INTERVAL
               && d.nodes_visited > 0 && d.nominal_probability <= kEps && d.resolved_safe,
               std::string( certificateTypeName( d.certificate ) ) + " nodes=" + std::to_string( d.nodes_visited ) );
        // C1 must have failed: dist 2.05 <= R
        const double R = outerRadiusUnion( sp );
        check( "interval_safe_c1_failed", 2.05 <= R + 1e-9, std::to_string( R ) );
    }
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u;
        u.pos_radius_m = 0.0; u.body_halfwidth_deg = 180.0; u.full_body_sweep = true;
        ball.pos = rcsc::Vector2D( 1.75, 1.25 );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "angular_gap_uncertainty_threat",
               d.certificate == CertificateType::UNCERTAINTY_TACKLE_THREAT
               && d.nodes_visited > 0 && d.nominal_probability <= kEps && ! d.resolved_safe,
               std::string( certificateTypeName( d.certificate ) ) + " nodes=" + std::to_string( d.nodes_visited ) );
    }
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u;
        u.pos_radius_m = 0.15; u.body_halfwidth_deg = 30.0;
        ball.pos = rcsc::Vector2D( 2.0, 0.8 );
        BnBLimits lim; lim.node_limit = 3; lim.depth_limit = 24;
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp, lim );
        check( "node_limit_unresolved",
               d.certificate == CertificateType::TACKLE_BOUND_UNRESOLVED
               && d.threat_or_unresolved_reason == "node_limit"
               && d.nodes_visited > 0 && d.nominal_probability <= kEps && ! d.resolved_safe,
               d.threat_or_unresolved_reason + " nodes=" + std::to_string( d.nodes_visited ) );
    }
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u;
        u.pos_radius_m = 0.15; u.body_halfwidth_deg = 30.0;
        ball.pos = rcsc::Vector2D( 2.0, 0.8 );
        BnBLimits lim; lim.node_limit = 2000; lim.depth_limit = 2;
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp, lim );
        check( "depth_limit_unresolved",
               d.certificate == CertificateType::TACKLE_BOUND_UNRESOLVED
               && d.threat_or_unresolved_reason.find( "depth" ) != std::string::npos
               && d.nodes_visited > 0 && d.max_depth >= 2 && ! d.resolved_safe,
               d.threat_or_unresolved_reason + " depth=" + std::to_string( d.max_depth ) );
    }

    // Outer-radius accept
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u; u.pos_radius_m = 0.05;
        ball.pos = rcsc::Vector2D( 5.0, 0.0 );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "outer_radius_accept",
               d.certificate == CertificateType::CERTIFIED_SAFE_OUTER_RADIUS && d.resolved_safe,
               certificateTypeName( d.certificate ) );
    }

    // Event 1218 WM (team frame hex decoded)
    {
        OpponentSnapshot o;
        o.unum = 5;
        o.pos = rcsc::Vector2D( 49.603325943137214, -22.140774799560504 );
        o.body_deg = -118.40935302600462;
        o.pos_count = 0; o.body_count = 0; o.valid = true; o.body_valid = true;
        ball.pos = rcsc::Vector2D( 49.20940201569766, -23.148296626411742 );
        ObservationUncertainty u = uncertaintyFromCounts( 0, 0, false, true );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "event_1218_wm_reject",
               d.certificate == CertificateType::NOMINAL_TACKLE_THREAT && ! d.resolved_safe
               && d.nominal_probability > 0.9,
               std::to_string( d.nominal_probability ) );
    }

    // Invalid params
    {
        LiveTackleServerParams bad = sp; bad.tackle_exponent = 0.0 / 0.0; // nan
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u;
        ball.pos = rcsc::Vector2D( 1.0, 0.0 );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, bad );
        check( "invalid_params", d.certificate == CertificateType::INVALID_SERVER_PARAMS, certificateTypeName( d.certificate ) );
    }

    // Exponents / back dist / LEFT RIGHT / boundary / determinism
    for ( double e : { 1.0, 2.0, 6.0, 12.0 } )
    {
        LiveTackleServerParams p = sp; p.tackle_exponent = e;
        const double R = outerRadiusUnion( p );
        check( "outer_finite_e" + std::to_string( (int)e ), std::isfinite( R ) && R > 0.0, std::to_string( R ) );
    }
    {
        LiveTackleServerParams p = sp; p.tackle_back_dist = 0.5;
        const double n = nominalTackleProbability( rcsc::Vector2D(0,0), 0, rcsc::Vector2D(-0.2,0.05), p );
        check( "back_dist_gt0_threat", n > kEps, std::to_string( n ) );
        const double n0 = nominalTackleProbability( rcsc::Vector2D(0,0), 0, rcsc::Vector2D(-0.2,0.05), sp );
        check( "back_dist_0_zero", n0 <= kEps, std::to_string( n0 ) );
    }
    {
        const double nL = nominalTackleProbability( rcsc::Vector2D(0,0), 180, rcsc::Vector2D(-1,0), sp );
        const double nR = nominalTackleProbability( rcsc::Vector2D(0,0), 0, rcsc::Vector2D(1,0), sp );
        check( "left_right_nominal", nL > kEps && nR > kEps, "" );
    }
    {
        const double pin = nominalTackleProbability( rcsc::Vector2D(0,0), 0, rcsc::Vector2D(1.999,0), sp );
        const double pout = nominalTackleProbability( rcsc::Vector2D(0,0), 0, rcsc::Vector2D(2.001,0), sp );
        check( "boundary_inside", pin > kEps, std::to_string( pin ) );
        check( "boundary_outside", pout <= kEps, std::to_string( pout ) );
    }
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u; u.pos_radius_m = 0.05;
        ball.pos = rcsc::Vector2D( 5.0, 0.0 );
        auto a = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        auto b = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "determinism", a.certificate == b.certificate
               && a.certified_upper_probability == b.certified_upper_probability
               && a.nodes_visited == b.nodes_visited, "" );
    }

    // Full body sweep far
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u; u.full_body_sweep = true; u.body_halfwidth_deg = 180;
        ball.pos = rcsc::Vector2D( 4.0, 0.0 );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "full_sweep_far_safe", d.resolved_safe, certificateTypeName( d.certificate ) );
    }

    // Aggregate evaluateP9... + no mutation of inputs
    {
        K0V1Lite v1; v1.eligible = true; v1.candidate_id = "cand";
        WorldSnapshot w;
        w.ball.pos = rcsc::Vector2D( 5, 0 );
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        o.pos_count = 0; o.body_count = 0;
        w.opponents.push_back( o );
        const auto before = o.pos;
        auto d = evaluateP9PressureReliefTouchK0V21( v1, w, sp );
        check( "aggregate_accept", d.v21_eligible && ! d.collision_gate_rejected, "" );
        check( "no_mutation", w.opponents[0].pos.x == before.x && w.opponents[0].pos.y == before.y, "" );
    }

    // Nominal threat path
    {
        OpponentSnapshot o = oppAt( 0, 0, 0 );
        ObservationUncertainty u;
        ball.pos = rcsc::Vector2D( 1.0, 0.0 );
        auto d = evaluateSameCycleTackleThreatV21( o, ball, u, sp );
        check( "nominal_threat", d.certificate == CertificateType::NOMINAL_TACKLE_THREAT, certificateTypeName( d.certificate ) );
    }

    int nfail = 0;
    for ( const auto & c : cases ) if ( ! c.ok ) ++nfail;
    if ( nfail == 0 )
    {
        std::cout << "FIXTURES_OK n=" << cases.size() << "\n";
        return 0;
    }
    std::cout << "FIXTURES_FAILED nfail=" << nfail << " n=" << cases.size() << "\n";
    return 1;
}
