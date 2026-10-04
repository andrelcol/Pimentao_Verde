// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0_v21_gate.cpp
  \brief K0 V2.1 certified tackle gate implementation.
  Outward rounding via std::nextafter. Compile with -ffp-contract=off.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v21_gate.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <vector>

namespace P9PressureReliefTouchK0V21 {

namespace {

constexpr double INF = std::numeric_limits<double>::infinity();

inline double up( double x )
{
    if ( ! std::isfinite( x ) ) return x;
    return std::nextafter( x, INF );
}

inline double down( double x )
{
    if ( ! std::isfinite( x ) ) return x;
    return std::nextafter( x, -INF );
}

struct Interval {
    double lo = 0.0;
    double hi = 0.0;

    Interval() = default;
    Interval( double a, double b )
        : lo( std::min( a, b ) ), hi( std::max( a, b ) )
      { }

    static Interval point( double x ) { return Interval( x, x ); }

    double width() const { return hi - lo; }
    bool containsZero() const { return lo <= 0.0 && 0.0 <= hi; }

    double minAbs() const
    {
        if ( containsZero() ) return 0.0;
        return std::min( std::fabs( lo ), std::fabs( hi ) );
    }

    Interval add( const Interval & o ) const
    {
        return Interval( down( lo + o.lo ), up( hi + o.hi ) );
    }
    Interval sub( const Interval & o ) const
    {
        return Interval( down( lo - o.hi ), up( hi - o.lo ) );
    }
    Interval mul( const Interval & o ) const
    {
        const double c[4] = { lo * o.lo, lo * o.hi, hi * o.lo, hi * o.hi };
        return Interval( down( *std::min_element( c, c + 4 ) ),
                         up( *std::max_element( c, c + 4 ) ) );
    }
    Interval mulScalar( double s ) const
    {
        if ( s >= 0.0 ) return Interval( down( lo * s ), up( hi * s ) );
        return Interval( down( hi * s ), up( lo * s ) );
    }
};

inline double powNonnegLower( double base_lo, double exp )
{
    if ( base_lo <= 0.0 ) return 0.0;
    return down( std::pow( base_lo, exp ) );
}

void cosSinInterval( double th_lo_deg, double th_hi_deg,
                     Interval & c_out, Interval & s_out )
{
    const double span = th_hi_deg - th_lo_deg;
    if ( span >= 360.0 - 1e-12 )
    {
        c_out = Interval( -1.0, 1.0 );
        s_out = Interval( -1.0, 1.0 );
        return;
    }
    const int n = std::max( 64, static_cast<int>( span * 4.0 ) + 4 );
    double cmin = 1.0, cmax = -1.0, smin = 1.0, smax = -1.0;
    auto consider = [&]( double t_deg )
    {
        const double rad = t_deg * M_PI / 180.0;
        const double c = std::cos( rad );
        const double s = std::sin( rad );
        cmin = std::min( cmin, c ); cmax = std::max( cmax, c );
        smin = std::min( smin, s ); smax = std::max( smax, s );
    };
    for ( int i = 0; i <= n; ++i )
    {
        consider( th_lo_deg + span * static_cast<double>( i ) / static_cast<double>( n ) );
    }
    const int k0 = static_cast<int>( std::floor( th_lo_deg / 90.0 ) ) - 1;
    const int k1 = static_cast<int>( std::ceil( th_hi_deg / 90.0 ) ) + 2;
    for ( int k = k0; k <= k1; ++k )
    {
        const double t = 90.0 * k;
        if ( t >= th_lo_deg - 1e-12 && t <= th_hi_deg + 1e-12 ) consider( t );
    }
    c_out = Interval( std::max( -1.0, down( cmin ) ), std::min( 1.0, up( cmax ) ) );
    s_out = Interval( std::max( -1.0, down( smin ) ), std::min( 1.0, up( smax ) ) );
}

void bodyRelative( const Interval & dx, const Interval & dy,
                   double th_lo, double th_hi,
                   Interval & x, Interval & y )
{
    Interval c, s;
    cosSinInterval( th_lo, th_hi, c, s );
    // x = dx*c + dy*s ; y = -dx*s + dy*c
    x = dx.mul( c ).add( dy.mul( s ) );
    y = dx.mul( s ).mulScalar( -1.0 ).add( dy.mul( c ) );
}

double certifiedUpperPBranch( const Interval & x, const Interval & y,
                              double L, double W, double e )
{
    if ( L <= kFaultL ) return 0.0;
    if ( W <= kFaultL && y.minAbs() > 0.0 ) return 0.0;
    const double xmin = x.minAbs();
    const double ymin = y.minAbs();
    const double t1 = ( L > 0.0 ) ? powNonnegLower( down( xmin / L ), e ) : INF;
    const double t2 = ( W > 0.0 ) ? powNonnegLower( down( ymin / W ), e ) : INF;
    const double lower_fail = down( t1 + t2 );
    if ( lower_fail >= 1.0 ) return 0.0;
    return up( std::max( 0.0, 1.0 - lower_fail ) );
}

double cellCertifiedUpperP( const Interval & dx, const Interval & dy,
                            double th_lo, double th_hi,
                            const LiveTackleServerParams & sp,
                            int * fb_count )
{
    const double e = sp.tackle_exponent;
    const double W = sp.tackle_width;
    const double Lf = sp.tackle_dist;
    const double Lb = sp.tackle_back_dist;
    if ( ! std::isfinite( e ) || ! std::isfinite( W ) || ! std::isfinite( Lf )
         || ! std::isfinite( Lb ) || e <= 0.0 || W < 0.0 )
    {
        return 1.0; // signal invalid via caller
    }
    Interval x, y;
    bodyRelative( dx, dy, th_lo, th_hi, x, y );
    double best = 0.0;
    if ( x.hi > 0.0 )
    {
        Interval xf = x;
        if ( x.containsZero() ) xf = Interval( 0.0, x.hi );
        best = std::max( best, certifiedUpperPBranch( xf, y, Lf, W, e ) );
        if ( fb_count ) ++( *fb_count );
    }
    if ( x.lo < 0.0 )
    {
        Interval xb = x;
        if ( x.containsZero() ) xb = Interval( x.lo, 0.0 );
        best = std::max( best, certifiedUpperPBranch( xb, y, Lb, W, e ) );
        if ( fb_count ) ++( *fb_count );
    }
    if ( ! ( x.hi > 0.0 ) && ! ( x.lo < 0.0 ) )
    {
        best = std::max( best, certifiedUpperPBranch( Interval( 0.0, 0.0 ), y, Lb, W, e ) );
        if ( fb_count ) ++( *fb_count );
    }
    return best;
}

double outerRadiusOne( double L, double W, double e )
{
    if ( L <= kFaultL ) return 0.0;
    if ( W <= kFaultL ) return up( L );
    if ( e > 2.0 )
    {
        const double r = 2.0 * e / ( e - 2.0 );
        const double term = up( up( std::pow( L, r ) ) + up( std::pow( W, r ) ) );
        return up( std::pow( term, 1.0 / r ) );
    }
    if ( std::fabs( e - 2.0 ) <= 1e-15 ) return up( std::max( L, W ) );
    return up( std::hypot( L, W ) );
}

double roundingMargin( double R )
{
    return up( std::max( 1e-12, std::fabs( R ) * 1e-15 * 8.0 ) + 1e-12 );
}

struct Cell {
    Interval ox, oy;
    double th_lo = 0.0;
    double th_hi = 0.0;
    int depth = 0;
};

} // namespace

bool
LiveTackleServerParams::valid() const
{
    return std::isfinite( tackle_dist ) && std::isfinite( tackle_back_dist )
        && std::isfinite( tackle_width ) && std::isfinite( tackle_exponent )
        && tackle_dist >= 0.0 && tackle_back_dist >= 0.0
        && tackle_width > 0.0 && tackle_exponent > 0.0;
}

ObservationUncertainty
uncertaintyFromCounts( int pos_count, int body_count, bool ghost, bool body_valid )
{
    ObservationUncertainty u;
    u.pos_count = pos_count;
    u.body_count = body_count;
    u.ghost = ghost;
    u.pos_radius_m = 0.05 + 0.10 * std::min( pos_count, 20 );
    if ( ghost ) u.pos_radius_m *= 2.0;
    u.full_body_sweep = ghost || ! body_valid || body_count >= 8;
    if ( u.full_body_sweep ) u.body_halfwidth_deg = 180.0;
    else if ( body_count > 0 ) u.body_halfwidth_deg = std::min( 180.0, 15.0 * body_count );
    else u.body_halfwidth_deg = 0.0;
    return u;
}

double
outerRadiusUnion( const LiveTackleServerParams & params )
{
    const double rf = outerRadiusOne( params.tackle_dist, params.tackle_width, params.tackle_exponent );
    const double rb = ( params.tackle_back_dist > kFaultL )
        ? outerRadiusOne( params.tackle_back_dist, params.tackle_width, params.tackle_exponent )
        : 0.0;
    return up( std::max( rf, rb ) );
}

double
nominalTackleProbability( const rcsc::Vector2D & opp_pos,
                          double body_deg,
                          const rcsc::Vector2D & ball_pos,
                          const LiveTackleServerParams & params,
                          double * out_rel_x,
                          double * out_rel_y,
                          bool * out_front )
{
    const double dx = ball_pos.x - opp_pos.x;
    const double dy = ball_pos.y - opp_pos.y;
    const double th = body_deg * M_PI / 180.0;
    const double c = std::cos( th );
    const double s = std::sin( th );
    const double x = dx * c + dy * s;
    const double y = -dx * s + dy * c;
    if ( out_rel_x ) *out_rel_x = x;
    if ( out_rel_y ) *out_rel_y = y;
    const bool front = x > 0.0;
    if ( out_front ) *out_front = front;
    const double L = front ? params.tackle_dist : params.tackle_back_dist;
    if ( std::fabs( L ) <= kFaultL ) return 0.0;
    const double e = params.tackle_exponent;
    const double W = params.tackle_width;
    const double fail = std::pow( std::fabs( x ) / L, e )
        + std::pow( std::fabs( y ) / W, e );
    if ( fail < 1.0 - kEps ) return 1.0 - fail;
    return 0.0;
}

std::string
doubleToHex( double x )
{
    std::uint64_t bits = 0;
    static_assert( sizeof( bits ) == sizeof( x ), "size" );
    std::memcpy( &bits, &x, sizeof( x ) );
    char buf[32];
    std::snprintf( buf, sizeof( buf ), "hex:%016llx",
                   static_cast<unsigned long long>( bits ) );
    return std::string( buf );
}

CertifiedTackleDecision
evaluateSameCycleTackleThreatV21( const OpponentSnapshot & opponent,
                                  const BallSnapshot & ball,
                                  const ObservationUncertainty & uncertainty,
                                  const LiveTackleServerParams & params,
                                  const BnBLimits & limits )
{
    using clock = std::chrono::steady_clock;
    const auto t0 = clock::now();

    CertifiedTackleDecision out;
    if ( ! params.valid() )
    {
        out.certificate = CertificateType::INVALID_SERVER_PARAMS;
        out.certified_upper_probability = 1.0;
        out.threat_or_unresolved_reason = "invalid_server_params";
        out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return out;
    }

    double rel_x = 0.0, rel_y = 0.0;
    bool front = true;
    out.nominal_probability = nominalTackleProbability(
        opponent.pos, opponent.body_deg, ball.pos, params, &rel_x, &rel_y, &front );
    out.relative_ball_x = rel_x;
    out.relative_ball_y = rel_y;
    out.front = front;

    if ( out.nominal_probability > kEps )
    {
        out.certificate = CertificateType::NOMINAL_TACKLE_THREAT;
        out.certified_upper_probability = out.nominal_probability;
        out.outer_radius = outerRadiusUnion( params );
        const double dist = opponent.pos.dist( ball.pos );
        out.distance_lower_bound = down( std::max( 0.0, dist - uncertainty.pos_radius_m ) );
        out.threat_or_unresolved_reason = "nominal_p_gt_eps";
        out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return out;
    }

    out.outer_radius = outerRadiusUnion( params );
    const double margin = roundingMargin( out.outer_radius );
    const double dist = opponent.pos.dist( ball.pos );
    out.distance_lower_bound = down( std::max( 0.0, dist - uncertainty.pos_radius_m ) );
    if ( out.distance_lower_bound > up( out.outer_radius + margin ) )
    {
        out.certificate = CertificateType::CERTIFIED_SAFE_OUTER_RADIUS;
        out.certified_upper_probability = 0.0;
        out.resolved_safe = true;
        out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return out;
    }

    double th_lo = 0.0, th_hi = 0.0;
    if ( uncertainty.full_body_sweep || uncertainty.body_halfwidth_deg >= 180.0 )
    {
        th_lo = -180.0; th_hi = 180.0;
    }
    else
    {
        const double hw = uncertainty.body_halfwidth_deg;
        th_lo = opponent.body_deg - hw;
        th_hi = opponent.body_deg + hw;
    }

    const double ox0 = opponent.pos.x;
    const double oy0 = opponent.pos.y;
    const double pr = uncertainty.pos_radius_m;
    std::vector<Cell> stack;
    stack.push_back( Cell{ Interval( ox0 - pr, ox0 + pr ),
                           Interval( oy0 - pr, oy0 + pr ),
                           th_lo, th_hi, 0 } );

    double global_upper = 0.0;
    int fb = 0;

    while ( ! stack.empty() )
    {
        Cell cell = stack.back();
        stack.pop_back();
        ++out.nodes_visited;
        out.max_depth = std::max( out.max_depth, cell.depth );

        if ( out.nodes_visited > limits.node_limit )
        {
            out.certificate = CertificateType::TACKLE_BOUND_UNRESOLVED;
            out.certified_upper_probability = std::max( global_upper, kEps * 2.0 );
            out.threat_or_unresolved_reason = "node_limit";
            out.cells_unresolved = 1;
            out.front_back_branches = fb;
            out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
            return out;
        }

        const Interval dx = Interval::point( ball.pos.x ).sub( cell.ox );
        const Interval dy = Interval::point( ball.pos.y ).sub( cell.oy );
        if ( ! params.valid() )
        {
            out.certificate = CertificateType::INVALID_SERVER_PARAMS;
            out.certified_upper_probability = 1.0;
            out.threat_or_unresolved_reason = "invalid_params_in_cell";
            out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
            return out;
        }
        const double up_p = cellCertifiedUpperP( dx, dy, cell.th_lo, cell.th_hi, params, &fb );
        global_upper = std::max( global_upper, up_p );

        if ( up_p <= kEps )
        {
            ++out.cells_safe;
            continue;
        }

        // Witness at cell center
        const double cx = 0.5 * ( cell.ox.lo + cell.ox.hi );
        const double cy = 0.5 * ( cell.oy.lo + cell.oy.hi );
        const double ct = 0.5 * ( cell.th_lo + cell.th_hi );
        const double wit = nominalTackleProbability(
            rcsc::Vector2D( cx, cy ), ct, ball.pos, params );
        if ( wit > kEps )
        {
            out.certificate = CertificateType::UNCERTAINTY_TACKLE_THREAT;
            out.certified_upper_probability = std::max( up_p, wit );
            out.threat_or_unresolved_reason = "witness_p_gt_eps";
            out.cells_threat = 1;
            out.front_back_branches = fb;
            out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
            return out;
        }

        const double pos_wx = cell.ox.width();
        const double pos_wy = cell.oy.width();
        const double ang_w = cell.th_hi - cell.th_lo;
        if ( cell.depth >= limits.depth_limit
             || ( pos_wx <= limits.min_position_width
                  && pos_wy <= limits.min_position_width
                  && ang_w <= limits.min_angle_width_deg ) )
        {
            out.certificate = CertificateType::TACKLE_BOUND_UNRESOLVED;
            out.certified_upper_probability = up_p;
            out.threat_or_unresolved_reason = "depth_or_min_width";
            out.cells_unresolved = 1;
            out.front_back_branches = fb;
            out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
            return out;
        }

        const double angle_span_m = ( ang_w * M_PI / 180.0 ) * std::max( dist, 1e-3 );
        if ( ang_w > 5.0 && angle_span_m >= std::max( pos_wx, pos_wy ) )
        {
            const double mid = 0.5 * ( cell.th_lo + cell.th_hi );
            stack.push_back( Cell{ cell.ox, cell.oy, cell.th_lo, mid, cell.depth + 1 } );
            stack.push_back( Cell{ cell.ox, cell.oy, mid, cell.th_hi, cell.depth + 1 } );
        }
        else if ( pos_wx >= pos_wy )
        {
            const double mid = 0.5 * ( cell.ox.lo + cell.ox.hi );
            stack.push_back( Cell{ Interval( cell.ox.lo, mid ), cell.oy, cell.th_lo, cell.th_hi, cell.depth + 1 } );
            stack.push_back( Cell{ Interval( mid, cell.ox.hi ), cell.oy, cell.th_lo, cell.th_hi, cell.depth + 1 } );
        }
        else
        {
            const double mid = 0.5 * ( cell.oy.lo + cell.oy.hi );
            stack.push_back( Cell{ cell.ox, Interval( cell.oy.lo, mid ), cell.th_lo, cell.th_hi, cell.depth + 1 } );
            stack.push_back( Cell{ cell.ox, Interval( mid, cell.oy.hi ), cell.th_lo, cell.th_hi, cell.depth + 1 } );
        }
    }

    out.certificate = CertificateType::CERTIFIED_SAFE_INTERVAL;
    out.certified_upper_probability = std::min( global_upper, kEps );
    out.resolved_safe = true;
    out.front_back_branches = fb;
    out.runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
    return out;
}

K0V21Decision
evaluateP9PressureReliefTouchK0V21( const K0V1Lite & v1,
                                    const WorldSnapshot & world,
                                    const LiveTackleServerParams & params,
                                    const BnBLimits & limits )
{
    using clock = std::chrono::steady_clock;
    const auto t0 = clock::now();

    K0V21Decision d;
    d.v1_eligible = v1.eligible;
    d.params_used = params;

    if ( ! v1.eligible )
    {
        d.v21_eligible = false;
        d.exclusion_reason = v1.exclusion_reason;
        d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    if ( ! params.valid() )
    {
        d.collision_gate_rejected = true;
        d.v21_eligible = false;
        d.aggregate_certificate = CertificateType::INVALID_SERVER_PARAMS;
        d.exclusion_reason = "INVALID_SERVER_PARAMS";
        d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
        return d;
    }

    bool any_reject = false;
    CertificateType worst = CertificateType::CERTIFIED_SAFE_OUTER_RADIUS;
    double worst_up = 0.0;
    int worst_unum = -1;
    bool all_outer = true;

    for ( const OpponentSnapshot & opp : world.opponents )
    {
        if ( ! opp.valid ) continue;
        ObservationUncertainty unc = uncertaintyFromCounts(
            opp.pos_count, opp.body_count, opp.ghost, opp.body_valid );
        CertifiedTackleDecision td = evaluateSameCycleTackleThreatV21(
            opp, world.ball, unc, params, limits );
        d.per_opponent.push_back( td );
        d.maximum_nominal_probability = std::max( d.maximum_nominal_probability, td.nominal_probability );
        d.maximum_upper_probability = std::max( d.maximum_upper_probability, td.certified_upper_probability );
        if ( ! isSafeAccept( td.certificate ) )
        {
            any_reject = true;
            if ( td.certified_upper_probability >= worst_up )
            {
                worst_up = td.certified_upper_probability;
                worst = td.certificate;
                worst_unum = opp.unum;
            }
        }
        if ( td.certificate != CertificateType::CERTIFIED_SAFE_OUTER_RADIUS )
        {
            all_outer = false;
        }
    }

    d.collision_gate_rejected = any_reject;
    d.v21_eligible = v1.eligible && ! any_reject;
    if ( any_reject )
    {
        d.aggregate_certificate = worst;
        d.threatening_opponent_unum = worst_unum;
        d.exclusion_reason = "OPPONENT_SAME_CYCLE_TACKLE_CAPABLE";
    }
    else
    {
        d.aggregate_certificate = all_outer
            ? CertificateType::CERTIFIED_SAFE_OUTER_RADIUS
            : CertificateType::CERTIFIED_SAFE_INTERVAL;
    }
    d.gate_runtime_us = std::chrono::duration<double, std::micro>( clock::now() - t0 ).count();
    return d;
}

} // namespace P9PressureReliefTouchK0V21
