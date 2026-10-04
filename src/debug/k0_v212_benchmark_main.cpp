// -*-c++-*-
/*!
  \file k0_v212_benchmark_main.cpp
  \brief Integrated microbenchmark for K0 V2.1.2 shared gate library.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v212_gate.h"

#include <cfenv>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <algorithm>
#include <vector>

using namespace P9PressureReliefTouchK0V212;

static double percentile( std::vector<double> v, double p )
{
    std::sort( v.begin(), v.end() );
    const double k = ( v.size() - 1 ) * p / 100.0;
    const size_t f = static_cast<size_t>( std::floor( k ) );
    const size_t c = static_cast<size_t>( std::ceil( k ) );
    if ( f == c ) return v[f];
    return v[f] * ( c - k ) + v[c] * ( k - f );
}

int
main()
{
    if ( std::fegetround() != FE_TONEAREST )
        std::fesetround( FE_TONEAREST );

    LiveTackleServerParams sp;
    sp.tackle_dist = 2.0; sp.tackle_back_dist = 0.0;
    sp.tackle_width = 1.25; sp.tackle_exponent = 6.0;
    K0V1Lite v1; v1.eligible = true;

    auto time_gate = [&]( const WorldSnapshot & w, int n ) -> std::vector<double>
    {
        std::vector<double> us;
        us.reserve( n );
        for ( int i = 0; i < n; ++i )
        {
            auto t0 = std::chrono::steady_clock::now();
            volatile auto r = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
            (void)r;
            us.push_back( std::chrono::duration<double, std::micro>(
                              std::chrono::steady_clock::now() - t0 ).count() );
        }
        return us;
    };

    WorldSnapshot empty; empty.ball.pos = rcsc::Vector2D( 5, 0 );
    WorldSnapshot one = empty;
    OpponentSnapshot o; o.unum = 1; o.pos = rcsc::Vector2D( 0, 0 ); o.valid = true;
    one.opponents.push_back( o );
    WorldSnapshot eleven = empty;
    for ( int k = 0; k < 11; ++k )
    {
        OpponentSnapshot ok; ok.unum = k + 1; ok.pos = rcsc::Vector2D( k * 0.1, 0 ); ok.valid = true;
        eleven.opponents.push_back( ok );
    }

    auto u0 = time_gate( empty, 3000 );
    auto u1 = time_gate( one, 3000 );
    auto u11 = time_gate( eleven, 2000 );
    const double p99 = std::max( { percentile( u0, 99 ), percentile( u1, 99 ), percentile( u11, 99 ) } );
    std::printf( "{\"empty_p99_us\":%.6g,\"one_p99_us\":%.6g,\"eleven_p99_us\":%.6g,"
                 "\"combined_p99_us\":%.6g,\"budget_us\":400,\"pass\":%s,"
                 "\"note\":\"shared_lib_decision_only\"}\n",
                 percentile( u0, 99 ), percentile( u1, 99 ), percentile( u11, 99 ), p99,
                 p99 <= 400.0 ? "true" : "false" );
    return p99 <= 400.0 ? 0 : 1;
}
