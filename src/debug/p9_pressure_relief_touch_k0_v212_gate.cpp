// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0_v212_gate.cpp
  \brief K0 V2.1.2 conservative gate implementation (pure library).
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
#include <limits>

#if defined(__GNUC__)
#pragma STDC FENV_ACCESS ON
#endif

namespace P9PressureReliefTouchK0V212 {

bool
LiveTackleServerParams::valid() const
{
    return std::isfinite( tackle_dist )
        && std::isfinite( tackle_back_dist )
        && std::isfinite( tackle_width )
        && std::isfinite( tackle_exponent )
        && tackle_dist >= 0.0
        && tackle_back_dist >= 0.0
        && tackle_width > 0.0
        && tackle_exponent > 0.0;
}

double
upward( double x )
{
    if ( ! std::isfinite( x ) ) return x;
    return std::nextafter( x, std::numeric_limits<double>::infinity() );
}

double
downward( double x )
{
    if ( ! std::isfinite( x ) ) return x;
    return std::nextafter( x, -std::numeric_limits<double>::infinity() );
}

double
posRadius( int pos_count,
           bool ghost )
{
    double r = 0.05 + 0.10 * std::min( pos_count, 20 );
    if ( ghost ) r *= 2.0;
    return upward( r );
}

double
LmaxOf( const LiveTackleServerParams & sp )
{
    return upward( std::max( sp.tackle_dist, sp.tackle_back_dist ) );
}

double
Rconservative( const LiveTackleServerParams & sp )
{
    return upward( LmaxOf( sp ) + sp.tackle_width );
}

std::string
doubleToHex( double x )
{
    union { double d; unsigned long long u; } u;
    u.d = x;
    char buf[32];
    std::snprintf( buf, sizeof( buf ), "hex:%016llx",
                   static_cast< unsigned long long >( u.u ) );
    return std::string( buf );
}

PerOpponentDecision
certifyOpponent( const OpponentSnapshot & opp,
                 const BallSnapshot & ball,
                 const LiveTackleServerParams & sp )
{
    using clock = std::chrono::steady_clock;
    const auto t0 = clock::now();
    PerOpponentDecision d;
    d.unum = opp.unum;
    d.ghost = opp.ghost;
    d.pos_count = opp.pos_count;

    const double ox = opp.pos.x;
    const double oy = opp.pos.y;
    const double bx = ball.pos.x;
    const double by = ball.pos.y;
    if ( ! std::isfinite( ox ) || ! std::isfinite( oy )
         || ! std::isfinite( bx ) || ! std::isfinite( by ) )
    {
        d.certificate = CertificateType::INVALID_OPPONENT_STATE;
        d.inclusion_or_exclusion = "valid_true_nonfinite";
        d.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    const double r = posRadius( opp.pos_count, opp.ghost );
    d.pos_radius = r;
    d.Lmax = LmaxOf( sp );
    d.R_conservative = Rconservative( sp );

    const double ox_lo = downward( ox - r ), ox_hi = upward( ox + r );
    const double oy_lo = downward( oy - r ), oy_hi = upward( oy + r );
    const double dx_lo = downward( bx - ox_hi ), dx_hi = upward( bx - ox_lo );
    const double dy_lo = downward( by - oy_hi ), dy_hi = upward( by - oy_lo );

    auto min_abs = []( double lo, double hi )
    {
        if ( lo <= 0.0 && 0.0 <= hi ) return 0.0;
        return std::min( std::fabs( lo ), std::fabs( hi ) );
    };
    const double adx = min_abs( dx_lo, dx_hi );
    const double ady = min_abs( dy_lo, dy_hi );
    const double sx = downward( adx * adx );
    const double sy = downward( ady * ady );
    const double lower_d2 = downward( sx + sy );
    const double T = upward( upward( d.R_conservative + r ) + kNumericMargin );
    const double upper_T2 = upward( T * T );
    d.threshold = T;
    d.lower_d2 = lower_d2;
    d.upper_threshold_d2 = upper_T2;

    if ( ! std::isfinite( lower_d2 ) || ! std::isfinite( upper_T2 ) )
    {
        d.certificate = CertificateType::NUMERIC_CERTIFICATION_FAILED;
        d.inclusion_or_exclusion = "numeric_overflow_or_nan";
        d.evaluated = true;
        d.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    d.evaluated = true;
    d.inclusion_or_exclusion = opp.ghost ? "evaluated_valid_ghost" : "evaluated_valid";
    if ( lower_d2 > upper_T2 )
        d.certificate = CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE;
    else
        d.certificate = CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE;
    // Diagnostic signed margin (binary); not used for accept/reject.
    d.signed_margin_d2 = lower_d2 - upper_T2;
    d.has_signed_margin = true;
    d.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
    return d;
}

K0V212Decision
evaluateP9PressureReliefTouchK0V212( const K0V1Lite & v1,
                                     const WorldSnapshot & world,
                                     const LiveTackleServerParams & params )
{
    using clock = std::chrono::steady_clock;
    const auto t0 = clock::now();

    K0V212Decision d;
    d.v1_eligible = v1.eligible;
    d.params_used = params;
    d.rounding_mode = std::fegetround();
    d.rounding_ok = ( d.rounding_mode == FE_TONEAREST );
    // Do NOT call fesetround — fail closed if not already FE_TONEAREST.
    if ( ! std::numeric_limits<double>::is_iec559 || ! d.rounding_ok )
    {
        d.reject = true;
        d.v212_eligible = false;
        d.certificate = CertificateType::NUMERIC_CERTIFICATION_FAILED;
        d.exclusion_reason = "NUMERIC_CERTIFICATION_FAILED";
        d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    if ( ! v1.eligible )
    {
        d.reject = true;
        d.v212_eligible = false;
        d.exclusion_reason = v1.exclusion_reason.empty() ? "V1_NOT_ELIGIBLE" : v1.exclusion_reason;
        d.certificate = CertificateType::NO_VALID_OPPONENT; // unused when !v1
        d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    if ( ! params.valid() )
    {
        d.reject = true;
        d.v212_eligible = false;
        d.certificate = CertificateType::INVALID_SERVER_PARAMS;
        d.exclusion_reason = "INVALID_SERVER_PARAMS";
        d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    d.Lmax = LmaxOf( params );
    d.R_conservative = Rconservative( params );

    if ( ! std::isfinite( world.ball.pos.x ) || ! std::isfinite( world.ball.pos.y ) )
    {
        d.reject = true;
        d.v212_eligible = false;
        d.certificate = CertificateType::INVALID_OPPONENT_STATE;
        d.exclusion_reason = "INVALID_OPPONENT_STATE";
        d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    std::vector<OpponentSnapshot> ordered = world.opponents;
    std::sort( ordered.begin(), ordered.end(),
               []( const OpponentSnapshot & a, const OpponentSnapshot & b )
               {
                   return a.unum < b.unum;
               } );

    // Decision aggregation: worst CertificateType (unchanged semantics).
    CertificateType best = CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE;
    bool have = false;
    int decision_unum = -1;

    auto considerDecision = [&]( CertificateType c, int unum )
    {
        const int ci = static_cast<int>( c );
        if ( ! have || ci < static_cast<int>( best ) )
        {
            best = c;
            decision_unum = unum;
            have = true;
        }
        else if ( ci == static_cast<int>( best )
                  && ( decision_unum < 0 || ( unum >= 0 && unum < decision_unum ) ) )
        {
            decision_unum = unum;
        }
    };

    // Limiting diagnostic: argmin(signed_margin), tie-break ascending unum.
    bool have_lim = false;
    int lim_unum = -1;
    double lim_margin = 0.0;
    double lim_lower = 0.0;
    double lim_upper = 0.0;

    auto considerLimiting = [&]( const PerOpponentDecision & td )
    {
        if ( ! td.has_signed_margin ) return;
        if ( ! std::isfinite( td.signed_margin_d2 ) ) return;
        if ( ! have_lim
             || td.signed_margin_d2 < lim_margin
             || ( td.signed_margin_d2 == lim_margin && td.unum < lim_unum ) )
        {
            have_lim = true;
            lim_unum = td.unum;
            lim_margin = td.signed_margin_d2;
            lim_lower = td.lower_d2;
            lim_upper = td.upper_threshold_d2;
        }
    };

    for ( const OpponentSnapshot & opp : ordered )
    {
        if ( ! opp.valid )
        {
            PerOpponentDecision skip;
            skip.unum = opp.unum;
            skip.skipped_invalid = true;
            skip.inclusion_or_exclusion = "skipped_valid_false";
            skip.certificate = CertificateType::NO_VALID_OPPONENT;
            d.per_opponent.push_back( skip );
            continue;
        }

        PerOpponentDecision td = certifyOpponent( opp, world.ball, params );
        d.per_opponent.push_back( td );

        if ( td.certificate == CertificateType::INVALID_OPPONENT_STATE )
        {
            // valid=true nonfinite: do not increment evaluated count
            considerDecision( CertificateType::INVALID_OPPONENT_STATE, opp.unum );
            continue;
        }

        if ( td.evaluated )
            ++d.evaluated_valid_opponent_count;

        considerDecision( td.certificate, opp.unum );
        considerLimiting( td );
    }

    if ( d.evaluated_valid_opponent_count == 0 )
    {
        if ( have
             && ( best == CertificateType::INVALID_OPPONENT_STATE
                  || best == CertificateType::NUMERIC_CERTIFICATION_FAILED
                  || best == CertificateType::INVALID_SERVER_PARAMS ) )
        {
            d.certificate = best;
        }
        else
        {
            d.certificate = CertificateType::NO_VALID_OPPONENT;
        }
    }
    else
    {
        d.certificate = best;
    }

    // Never SAFE with zero evaluated
    if ( d.evaluated_valid_opponent_count == 0
         && d.certificate == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE )
    {
        d.certificate = CertificateType::NO_VALID_OPPONENT;
    }

    // Diagnostic fields — never overload validation failures onto limiting.
    d.limiting_opponent_unum = -1;
    d.failure_opponent_unum = -1;
    d.has_limiting_margin = false;
    if ( d.certificate == CertificateType::NO_VALID_OPPONENT
         || d.certificate == CertificateType::INVALID_SERVER_PARAMS )
    {
        // limiting null; no failure unum for empty/params.
    }
    else if ( d.certificate == CertificateType::INVALID_OPPONENT_STATE
              || d.certificate == CertificateType::NUMERIC_CERTIFICATION_FAILED )
    {
        d.failure_opponent_unum = decision_unum;
        // limiting null; aggregate margin null
    }
    else if ( have_lim
              && ( d.certificate == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE
                   || d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE ) )
    {
        d.limiting_opponent_unum = lim_unum;
        d.limiting_lower_d2 = lim_lower;
        d.limiting_upper_threshold_d2 = lim_upper;
        d.certificate_margin_lower_d2_minus_upper_T2 = lim_margin;
        d.has_limiting_margin = true;
    }

    d.reject = ! isSafeAccept( d.certificate );
    d.v212_eligible = v1.eligible && ! d.reject;
    if ( d.reject )
        d.exclusion_reason = certificateTypeName( d.certificate );
    d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
    return d;
}

} // namespace P9PressureReliefTouchK0V212
