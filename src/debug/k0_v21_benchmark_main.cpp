// -*-c++-*-
/*!
  \file k0_v21_benchmark_main.cpp
  \brief Release microbenchmark for K0 V2.1 certified gate (shared lib).
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v21_gate.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <functional>
#include <iostream>
#include <string>
#include <vector>

using namespace P9PressureReliefTouchK0V21;
using SteadyClock = std::chrono::steady_clock;

static LiveTackleServerParams defaultParams()
{
    LiveTackleServerParams p;
    p.tackle_dist = 2.0;
    p.tackle_back_dist = 0.0;
    p.tackle_width = 1.25;
    p.tackle_exponent = 6.0;
    return p;
}

static double percentile( std::vector<double> & v, double p )
{
    if ( v.empty() ) return 0.0;
    std::sort( v.begin(), v.end() );
    const double k = ( v.size() - 1 ) * p / 100.0;
    const size_t f = static_cast<size_t>( std::floor( k ) );
    const size_t c = static_cast<size_t>( std::ceil( k ) );
    if ( f == c ) return v[f];
    return v[f] * ( c - k ) + v[c] * ( k - f );
}

struct ProfileResult {
    std::string name;
    CertificateType last_cert;
    bool any_false_accept_on_unresolved = false;
    double p50 = 0, p90 = 0, p99 = 0, maxv = 0;
    int n = 0;
};

static ProfileResult runProfile( const std::string & name,
                                 int warmup, int reps,
                                 const std::function<CertifiedTackleDecision()> & fn )
{
    for ( int i = 0; i < warmup; ++i ) (void)fn();
    std::vector<double> us;
    us.reserve( reps );
    CertificateType last = CertificateType::INVALID_SERVER_PARAMS;
    bool bad = false;
    for ( int i = 0; i < reps; ++i )
    {
        const auto t0 = SteadyClock::now();
        auto d = fn();
        const double dt = std::chrono::duration<double, std::micro>( SteadyClock::now() - t0 ).count();
        us.push_back( dt );
        last = d.certificate;
        if ( ( d.certificate == CertificateType::TACKLE_BOUND_UNRESOLVED
               || d.certificate == CertificateType::NOMINAL_TACKLE_THREAT
               || d.certificate == CertificateType::UNCERTAINTY_TACKLE_THREAT
               || d.certificate == CertificateType::INVALID_SERVER_PARAMS )
             && d.resolved_safe )
        {
            bad = true;
        }
    }
    ProfileResult r;
    r.name = name;
    r.last_cert = last;
    r.any_false_accept_on_unresolved = bad;
    r.n = reps;
    r.p50 = percentile( us, 50 );
    r.p90 = percentile( us, 90 );
    r.p99 = percentile( us, 99 );
    r.maxv = *std::max_element( us.begin(), us.end() );
    return r;
}

int
main()
{
    const LiveTackleServerParams sp = defaultParams();
    std::vector<ProfileResult> profiles;

    profiles.push_back( runProfile( "historical_outer_fast", 50, 2000, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0); o.body_deg = 0;
        ObservationUncertainty u; u.pos_radius_m = 0.05;
        BallSnapshot b; b.pos = rcsc::Vector2D(5.0, 0.2);
        return evaluateSameCycleTackleThreatV21( o, b, u, sp );
    } ) );

    profiles.push_back( runProfile( "nominal_threat", 50, 2000, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u;
        BallSnapshot b; b.pos = rcsc::Vector2D(1.0, 0.0);
        return evaluateSameCycleTackleThreatV21( o, b, u, sp );
    } ) );

    profiles.push_back( runProfile( "certified_interval_safe", 50, 1000, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u; u.pos_radius_m = 0.0; u.body_halfwidth_deg = 0;
        BallSnapshot b; b.pos = rcsc::Vector2D(2.05, 0.0);
        return evaluateSameCycleTackleThreatV21( o, b, u, sp );
    } ) );

    profiles.push_back( runProfile( "uncertainty_threat", 20, 400, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u; u.full_body_sweep = true; u.body_halfwidth_deg = 180;
        BallSnapshot b; b.pos = rcsc::Vector2D(1.75, 1.25);
        return evaluateSameCycleTackleThreatV21( o, b, u, sp );
    } ) );

    profiles.push_back( runProfile( "full_body_sweep", 20, 400, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u; u.full_body_sweep = true; u.body_halfwidth_deg = 180; u.pos_radius_m = 0.05;
        BallSnapshot b; b.pos = rcsc::Vector2D(3.5, 0.5);
        return evaluateSameCycleTackleThreatV21( o, b, u, sp );
    } ) );

    profiles.push_back( runProfile( "near_boundary", 20, 800, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u; u.pos_radius_m = 0.05; u.body_halfwidth_deg = 10;
        BallSnapshot b; b.pos = rcsc::Vector2D(1.95, 0.1);
        return evaluateSameCycleTackleThreatV21( o, b, u, sp );
    } ) );

    profiles.push_back( runProfile( "node_limit_worst", 10, 200, [&]() {
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u; u.pos_radius_m = 0.15; u.body_halfwidth_deg = 30;
        BallSnapshot b; b.pos = rcsc::Vector2D(2.0, 0.8);
        BnBLimits lim; lim.node_limit = 3;
        return evaluateSameCycleTackleThreatV21( o, b, u, sp, lim );
    } ) );

    profiles.push_back( runProfile( "invalid_params", 50, 1000, [&]() {
        LiveTackleServerParams bad = sp; bad.tackle_width = -1.0;
        OpponentSnapshot o; o.pos = rcsc::Vector2D(0,0);
        ObservationUncertainty u;
        BallSnapshot b; b.pos = rcsc::Vector2D(1,0);
        return evaluateSameCycleTackleThreatV21( o, b, u, bad );
    } ) );

    double combined_p99 = 0.0;
    bool any_bad = false;
    std::cout << "{\n  \"profiles\": [\n";
    for ( size_t i = 0; i < profiles.size(); ++i )
    {
        const auto & p = profiles[i];
        combined_p99 = std::max( combined_p99, p.p99 );
        any_bad = any_bad || p.any_false_accept_on_unresolved;
        std::cout << "    {\"name\":\"" << p.name << "\",\"n\":" << p.n
                  << ",\"p50_us\":" << p.p50 << ",\"p90_us\":" << p.p90
                  << ",\"p99_us\":" << p.p99 << ",\"max_us\":" << p.maxv
                  << ",\"last_cert\":\"" << certificateTypeName( p.last_cert ) << "\""
                  << ",\"false_accept_guard_fail\":" << ( p.any_false_accept_on_unresolved ? "true" : "false" )
                  << "}" << ( i + 1 < profiles.size() ? "," : "" ) << "\n";
    }
    const bool pass = combined_p99 <= 400.0 && ! any_bad;
    std::cout << "  ],\n  \"combined_p99_us\":" << combined_p99
              << ",\n  \"budget_us\":400,\n  \"pass\":" << ( pass ? "true" : "false" )
              << ",\n  \"verdict\":\"" << ( pass ? "COMPUTE_BUDGET_OK" : "K0_V2_1_COMPUTE_BUDGET_FAILED" ) << "\"\n}\n";
    return pass ? 0 : 1;
}
