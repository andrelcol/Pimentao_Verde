// -*-c++-*-
/*!
  \file p9_pressure_relief_touch_k0_eval.cpp
  \brief Pure K0 evaluator — identical entry for player + offline replay.
  No PlayerAgent mutation. Compile with -ffp-contract=off.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0.h"

#include <rcsc/geom/vector_2d.h>
#include <rcsc/common/server_param.h>

#include <rapidjson/document.h>
#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <string>
#include <vector>

namespace P9PressureReliefTouchK0 {

namespace {

using rcsc::Vector2D;

// Frozen defaults matching OFFLINE_DESIGN_MANIFEST.json
constexpr double kBallSize = 0.085;
constexpr double kBallDecay = 0.94;
constexpr double kBallSpeedMax = 3.0;
constexpr double kBallAccelMax = 2.7;
constexpr double kMaxPower = 100.0;
constexpr double kPitchHalfL = 52.5;
constexpr double kPitchHalfW = 34.0;
constexpr double kSidelineMargin = 1.5;
constexpr double kEndlineMargin = 1.0;
constexpr double kMaxRegressionX = 3.0;
constexpr double kPressureClose = 2.5;
constexpr double kMaxTurnUnderPressure = 90.0;
constexpr double kOppKickableArea = 1.085;
constexpr double kOppRaceMargin = 0.15;
constexpr double kMinPressureDelta = 0.0;
constexpr double kMinFirstSpeed = 0.05;
constexpr int kSpeedBinarySteps = 16;
constexpr double kVRun = 7.0;

const double kDirsDeg[] = { -90, -60, -30, -15, 0, 15, 30, 60, 90 };
const double kRadii[] = { 2.0, 3.5, 5.0 };
constexpr int kNDirs = 9;
constexpr int kNRadii = 3;

inline double dist( const Vector2D & a, const Vector2D & b )
{
    return std::hypot( a.x - b.x, a.y - b.y );
}

inline double angDiffAbs( double a, double b )
{
    double d = std::fmod( a - b + 180.0, 360.0 );
    if ( d < 0 ) d += 360.0;
    d -= 180.0;
    return std::fabs( d );
}

inline Vector2D unitDeg( double deg )
{
    const double r = deg * M_PI / 180.0;
    return Vector2D( std::cos( r ), std::sin( r ) );
}

double kickRate( double ball_dist, double dir_diff_deg,
                 double kick_power_rate, double player_size, double kickable_margin )
{
    return kick_power_rate * (
        1.0
        - 0.25 * std::fabs( dir_diff_deg ) / 180.0
        - 0.25 * ( ball_dist - kBallSize - player_size ) / kickable_margin );
}

Vector2D calcMaxVelocity( double target_angle_deg, double krate, const Vector2D & ball_vel )
{
    const double max_accel = std::min( kMaxPower * krate, kBallAccelMax );
    const double bsm2 = kBallSpeedMax * kBallSpeedMax;
    const double th = target_angle_deg * M_PI / 180.0;
    const double dx = std::cos( th );
    const double dy = std::sin( th );
    const double cx = ball_vel.x;
    const double cy = ball_vel.y;
    const double udotc = dx * cx + dy * cy;
    const double disc = udotc * udotc - ( cx * cx + cy * cy - max_accel * max_accel );
    if ( disc < 0.0 ) return Vector2D( 0.0, 0.0 );
    const double sd = std::sqrt( disc );
    std::vector<Vector2D> sols;
    for ( double t : { udotc + sd, udotc - sd } )
    {
        if ( t >= 0.0 ) sols.push_back( Vector2D( t * dx, t * dy ) );
    }
    if ( sols.empty() ) return Vector2D( 0.0, 0.0 );
    auto r2 = []( const Vector2D & v ) { return v.x * v.x + v.y * v.y; };
    auto rlen = []( const Vector2D & v ) { return std::hypot( v.x, v.y ); };
    if ( sols.size() == 1 )
    {
        Vector2D v = sols[0];
        if ( r2( v ) > bsm2 )
        {
            if ( cx * cx + cy * cy <= max_accel * max_accel )
            {
                const double L = rlen( v );
                if ( L > 1e-12 )
                    return Vector2D( v.x * ( kBallSpeedMax / L ), v.y * ( kBallSpeedMax / L ) );
                return v;
            }
            return Vector2D( 0.0, 0.0 );
        }
        return v;
    }
    if ( r2( sols[0] ) < r2( sols[1] ) ) std::swap( sols[0], sols[1] );
    Vector2D v = sols[0];
    const Vector2D v2 = sols[1];
    if ( r2( v ) > bsm2 )
    {
        if ( r2( v2 ) > bsm2 ) return Vector2D( 0.0, 0.0 );
        const double L = rlen( v );
        if ( L > 1e-12 )
            return Vector2D( v.x * ( kBallSpeedMax / L ), v.y * ( kBallSpeedMax / L ) );
        return v;
    }
    return v;
}

double pressureAt( const Vector2D & p, const std::vector<PlayerSnap> & opps )
{
    if ( opps.empty() ) return 99.0;
    double m = 1e9;
    for ( const auto & o : opps )
    {
        if ( ! o.valid || o.ghost ) continue;
        m = std::min( m, dist( p, o.pos ) );
    }
    return m;
}

bool shootPriorityApprox( const Vector2D & carrier, const std::vector<PlayerSnap> & opps )
{
    if ( carrier.x < 25.0 ) return false;
    const Vector2D goal( 52.5, 0.0 );
    if ( dist( carrier, goal ) > 22.0 ) return false;
    for ( const auto & o : opps )
    {
        if ( ! o.valid || o.ghost ) continue;
        const double ax = carrier.x, ay = carrier.y;
        const double bx = goal.x, by = goal.y;
        const double ox = o.pos.x, oy = o.pos.y;
        const double L2 = ( bx - ax ) * ( bx - ax ) + ( by - ay ) * ( by - ay );
        if ( L2 < 1e-6 ) continue;
        double t = ( ( ox - ax ) * ( bx - ax ) + ( oy - ay ) * ( by - ay ) ) / L2;
        t = std::max( 0.0, std::min( 1.0, t ) );
        const double px = ax + t * ( bx - ax );
        const double py = ay + t * ( by - ay );
        if ( std::hypot( ox - px, oy - py ) < 1.5 && dist( carrier, o.pos ) < 12.0 )
            return false;
    }
    return true;
}

bool safePassAny( const Vector2D & carrier,
                  const std::vector<PlayerSnap> & tms,
                  const std::vector<PlayerSnap> & opps )
{
    for ( const auto & tm : tms )
    {
        if ( ! tm.valid || tm.ghost ) continue;
        if ( tm.unum == 9 || tm.unum < 0 ) continue;
        const double d = dist( carrier, tm.pos );
        if ( d < 3.0 || d > 22.0 ) continue;
        if ( tm.pos.x < carrier.x - 8.0 ) continue;
        bool blocked = false;
        for ( const auto & o : opps )
        {
            if ( ! o.valid || o.ghost ) continue;
            const double ax = carrier.x, ay = carrier.y;
            const double bx = tm.pos.x, by = tm.pos.y;
            const double ox = o.pos.x, oy = o.pos.y;
            const double L2 = ( bx - ax ) * ( bx - ax ) + ( by - ay ) * ( by - ay );
            if ( L2 < 1e-6 ) continue;
            double t = ( ( ox - ax ) * ( bx - ax ) + ( oy - ay ) * ( by - ay ) ) / L2;
            t = std::max( 0.0, std::min( 1.0, t ) );
            const double px = ax + t * ( bx - ax );
            const double py = ay + t * ( by - ay );
            if ( std::hypot( ox - px, oy - py ) < 1.8 ) { blocked = true; break; }
        }
        if ( blocked ) continue;
        const double eta_tm = d / kVRun;
        double eta_opp = 99.0;
        for ( const auto & o : opps )
        {
            if ( ! o.valid || o.ghost ) continue;
            eta_opp = std::min( eta_opp, dist( tm.pos, o.pos ) / kVRun );
        }
        if ( eta_opp - eta_tm >= 0.20 ) return true;
    }
    return false;
}

bool nextPassOption( const Vector2D & point,
                     const std::vector<PlayerSnap> & tms,
                     const std::vector<PlayerSnap> & opps )
{
    for ( const auto & tm : tms )
    {
        if ( ! tm.valid || tm.ghost || tm.unum == 9 || tm.unum < 0 ) continue;
        const double d = dist( point, tm.pos );
        if ( d >= 3.0 && d <= 18.0 && tm.pos.x >= point.x - 2.0 )
        {
            double mop = 99.0;
            for ( const auto & o : opps )
            {
                if ( ! o.valid || o.ghost ) continue;
                mop = std::min( mop, dist( tm.pos, o.pos ) );
            }
            if ( mop > 2.0 ) return true;
        }
    }
    return false;
}

struct Proj {
    Vector2D first_vel;
    double first_speed = 0;
    double max_speed = 0;
    double kick_power = 0;
    double kick_rate = 0;
    Vector2D self_t1;
    Vector2D ball_t1;
    double self_ball_d = 0;
    double raw_reserve = 0;
    double net_reserve = 0;
    bool field_ok = false;
    bool control_ok = false;
    bool opp_race_ok = false;
    bool pressure_ok = false;
    bool regression_ok = false;
    bool feasible_kick = false;
    double min_opp_t0 = 99;
    double min_opp_t1 = 99;
    double press_delta = 0;
    double progress_x = 0;
};

Proj projectTouch( const K0WorldSnap & s,
                   double first_speed,
                   double dir_deg )
{
    Proj p;
    const Vector2D u = unitDeg( dir_deg );
    const Vector2D first_vel( u.x * first_speed, u.y * first_speed );
    p.first_vel = first_vel;
    p.first_speed = first_speed;
    const Vector2D accel = first_vel - s.ball_vel;
    const double accel_ang = std::atan2( accel.y, accel.x ) * 180.0 / M_PI;
    const double dir_diff = angDiffAbs( accel_ang, s.p9.body_deg );
    const double ball_dist = dist( s.p9.pos, s.ball_pos );
    p.kick_rate = std::max( 1e-6,
                            kickRate( ball_dist, dir_diff, s.kick_power_rate * s.krate_scale,
                                      s.player_size, s.kickable_margin ) );
    const Vector2D max_vel = calcMaxVelocity( dir_deg, p.kick_rate, s.ball_vel );
    p.max_speed = std::hypot( max_vel.x, max_vel.y );
    p.kick_power = accel.r() / p.kick_rate;

    p.self_t1 = s.p9.pos + s.p9.vel;
    p.ball_t1 = s.ball_pos + first_vel;
    p.self_ball_d = dist( p.self_t1, p.ball_t1 );
    // Match Python associativity: ka - control_margin - dist
    p.raw_reserve = s.kickable_area - p.self_ball_d;
    p.net_reserve = ( s.kickable_area - s.control_margin ) - p.self_ball_d;

    p.field_ok = ( std::fabs( p.ball_t1.x ) <= kPitchHalfL - kEndlineMargin
                   && std::fabs( p.ball_t1.y ) <= kPitchHalfW - kSidelineMargin );
    p.control_ok = ( p.self_ball_d <= s.kickable_area - s.control_margin );

    p.min_opp_t0 = pressureAt( s.ball_pos, s.opponents );
    p.min_opp_t1 = 99.0;
    for ( const auto & o : s.opponents )
    {
        if ( ! o.valid || o.ghost ) continue;
        const Vector2D opp_t1 = o.pos + o.vel;
        p.min_opp_t1 = std::min( p.min_opp_t1, dist( p.ball_t1, opp_t1 ) );
    }
    p.opp_race_ok = ( p.min_opp_t1 > ( kOppKickableArea + kOppRaceMargin )
                      && p.min_opp_t1 + 1e-9 >= p.self_ball_d
                      && p.min_opp_t1 > kOppKickableArea );
    p.press_delta = p.min_opp_t1 - p.min_opp_t0;
    p.pressure_ok = ( p.press_delta >= kMinPressureDelta - 1e-9 );
    p.progress_x = p.ball_t1.x - s.ball_pos.x;
    p.regression_ok = ( p.progress_x >= -kMaxRegressionX );
    p.feasible_kick = ( p.kick_power <= kMaxPower + 0.01
                        && first_speed <= p.max_speed + 1e-6
                        && p.max_speed >= kMinFirstSpeed );
    return p;
}

bool projOk( const Proj & p )
{
    return p.feasible_kick && p.field_ok && p.control_ok
        && p.opp_race_ok && p.pressure_ok && p.regression_ok;
}

bool maxSafeFirstSpeed( const K0WorldSnap & s, double dir_deg,
                        double * out_speed, Proj * out_proj )
{
    const double ball_dist = dist( s.p9.pos, s.ball_pos );
    const double kr = std::max( 1e-6,
                                kickRate( ball_dist, angDiffAbs( dir_deg, s.p9.body_deg ),
                                          s.kick_power_rate * s.krate_scale,
                                          s.player_size, s.kickable_margin ) );
    const Vector2D max_vel_cap = calcMaxVelocity( dir_deg, kr, s.ball_vel );
    const double max_speed = std::hypot( max_vel_cap.x, max_vel_cap.y );
    if ( max_speed < kMinFirstSpeed ) return false;

    auto trySp = [&]( double sp, Proj * pr ) {
        *pr = projectTouch( s, sp, dir_deg );
        return projOk( *pr );
    };

    Proj pr;
    if ( ! trySp( kMinFirstSpeed, &pr ) )
    {
        // linear fallback samples (match Python rare path)
        double best_sp = -1;
        Proj best;
        for ( int i = 1; i <= kSpeedBinarySteps; ++i )
        {
            const double sp = max_speed * i / static_cast<double>( kSpeedBinarySteps );
            if ( sp < kMinFirstSpeed ) continue;
            if ( trySp( sp, &pr ) )
            {
                best_sp = sp;
                best = pr;
                for ( int j = i + 1; j <= kSpeedBinarySteps; ++j )
                {
                    const double sp2 = max_speed * j / static_cast<double>( kSpeedBinarySteps );
                    if ( trySp( sp2, &pr ) ) { best_sp = sp2; best = pr; }
                    else break;
                }
                *out_speed = best_sp;
                *out_proj = best;
                return true;
            }
        }
        return false;
    }

    double lo = kMinFirstSpeed, hi = max_speed;
    double best_sp = kMinFirstSpeed;
    Proj best = pr;
    for ( int i = 0; i < kSpeedBinarySteps; ++i )
    {
        const double mid = 0.5 * ( lo + hi );
        if ( trySp( mid, &pr ) )
        {
            best_sp = mid;
            best = pr;
            lo = mid;
        }
        else
        {
            hi = mid;
        }
    }
    *out_speed = best_sp;
    *out_proj = best;
    return true;
}

struct GeomCand {
    std::string candidate_id;
    double dir_deg = 0;
    int dir_index = 0;
    double radius = 0;
    Vector2D geom_target;
    bool safe = false;
    double score = -1e99;
    std::string kind;
    double press_delta = 0;
    double sideline_margin = 0;
    double turn_deg = 0;
};

void rankGeometry( const K0WorldSnap & s,
                   std::vector<GeomCand> & out,
                   GeomCand * best )
{
    out.clear();
    bool have_best = false;
    GeomCand best_c;
    for ( int di = 0; di < kNDirs; ++di )
    {
        const double deg = kDirsDeg[di];
        const Vector2D u = unitDeg( deg );
        for ( int ri = 0; ri < kNRadii; ++ri )
        {
            const double r = kRadii[ri];
            GeomCand c;
            c.dir_deg = deg;
            c.dir_index = di;
            c.radius = r;
            c.geom_target = s.p9.pos + Vector2D( r * u.x, r * u.y );
            char idbuf[64];
            std::snprintf( idbuf, sizeof( idbuf ), "dir%g_r%g_k0", deg, r );
            // normalize -90 style
            std::snprintf( idbuf, sizeof( idbuf ), "dir%.0f_r%.1f_k0", deg, r );
            c.candidate_id = idbuf;
            c.kind = ( std::fabs( deg ) >= 60.0 ) ? "LATERAL_ESCAPE" : "CONTROLLED_DRIBBLE";

            bool failed = false;
            if ( kPitchHalfW - std::fabs( c.geom_target.y ) < kSidelineMargin ) failed = true;
            if ( kPitchHalfL - std::fabs( c.geom_target.x ) < kEndlineMargin ) failed = true;
            if ( c.geom_target.x < s.p9.pos.x - kMaxRegressionX ) failed = true;
            const double press_now = pressureAt( s.p9.pos, s.opponents );
            const double press_tgt = pressureAt( c.geom_target, s.opponents );
            c.turn_deg = angDiffAbs( deg, s.p9.body_deg );
            if ( press_now < kPressureClose && c.turn_deg > kMaxTurnUnderPressure ) failed = true;
            c.press_delta = press_tgt - press_now;
            c.sideline_margin = kPitchHalfW - std::fabs( c.geom_target.y );
            c.safe = ! failed;
            if ( ! failed )
            {
                double free_space = 1e9;
                bool any_opp = false;
                for ( const auto & o : s.opponents )
                {
                    if ( ! o.valid || o.ghost ) continue;
                    free_space = std::min( free_space, dist( c.geom_target, o.pos ) );
                    any_opp = true;
                }
                if ( ! any_opp ) free_space = 10.0;
                double dang_gain = 0.0;
                {
                    double md = 1e9;
                    Vector2D dpos;
                    bool any = false;
                    for ( const auto & o : s.opponents )
                    {
                        if ( ! o.valid || o.ghost ) continue;
                        const double d0 = dist( s.p9.pos, o.pos );
                        if ( d0 < md ) { md = d0; dpos = o.pos; any = true; }
                    }
                    if ( any ) dang_gain = dist( c.geom_target, dpos ) - md;
                }
                const bool npass = nextPassOption( c.geom_target, s.teammates, s.opponents );
                double sc = 0.0;
                sc += 3.0 * c.press_delta;
                sc += 2.5 * dang_gain;
                sc += 1.5 * free_space;
                sc += 1.2 * std::min( c.sideline_margin, 6.0 ) / 6.0;
                sc += -1.0 * ( c.turn_deg / 90.0 );
                const double prog = std::max( -kMaxRegressionX,
                                              std::min( c.geom_target.x - s.p9.pos.x, 4.0 ) );
                sc += 1.0 * ( prog / 4.0 );
                sc += 1.5 * ( npass ? 1.0 : 0.0 );
                if ( std::fabs( c.geom_target.x - s.p9.pos.x ) < 0.5 && r > 2.5 ) sc -= 1.5;
                c.score = sc;
                if ( ! have_best
                     || c.score > best_c.score + 1e-15
                     || ( std::fabs( c.score - best_c.score ) < 1e-15
                          && ( c.press_delta > best_c.press_delta
                               || ( c.press_delta == best_c.press_delta
                                    && ( c.sideline_margin > best_c.sideline_margin
                                         || ( c.sideline_margin == best_c.sideline_margin
                                              && ( std::fabs( c.geom_target.y ) < std::fabs( best_c.geom_target.y )
                                                   || ( std::fabs( c.geom_target.y ) == std::fabs( best_c.geom_target.y )
                                                        && ( c.dir_index < best_c.dir_index
                                                             || ( c.dir_index == best_c.dir_index
                                                                  && c.radius < best_c.radius ) ) ) ) ) ) ) ) ) )
                {
                    best_c = c;
                    have_best = true;
                }
            }
            out.push_back( c );
        }
    }
    if ( best && have_best ) *best = best_c;
}

void writeDouble( rapidjson::Writer<rapidjson::StringBuffer> & w, double x )
{
    static_assert( sizeof( double ) == 8, "double must be IEEE754 binary64" );
    std::uint64_t bits = 0;
    std::memcpy( &bits, &x, sizeof( bits ) );
    char buf[32];
    std::snprintf( buf, sizeof( buf ), "hex:%016llx",
                   static_cast<unsigned long long>( bits ) );
    w.String( buf );
}

double readDoubleValue( const rapidjson::Value & v, bool * ok = nullptr )
{
    if ( v.IsString() )
    {
        const char * s = v.GetString();
        if ( std::strncmp( s, "hex:", 4 ) == 0 )
        {
            unsigned long long bits = 0;
            if ( std::sscanf( s + 4, "%llx", &bits ) == 1 )
            {
                double x = 0.0;
                std::uint64_t b = static_cast<std::uint64_t>( bits );
                std::memcpy( &x, &b, sizeof( x ) );
                if ( ok ) *ok = true;
                return x;
            }
            if ( ok ) *ok = false;
            return 0.0;
        }
        char * end = nullptr;
        const double x = std::strtod( s, &end );
        if ( ok ) *ok = ( end != s );
        return x;
    }
    if ( v.IsNumber() )
    {
        if ( ok ) *ok = true;
        return v.GetDouble();
    }
    if ( ok ) *ok = false;
    return 0.0;
}

bool readXY( const rapidjson::Value & arr, Vector2D & out )
{
    if ( ! arr.IsArray() || arr.Size() < 2 ) return false;
    bool ok0 = false, ok1 = false;
    out.x = readDoubleValue( arr[0], &ok0 );
    out.y = readDoubleValue( arr[1], &ok1 );
    return ok0 && ok1;
}

PlayerSnap readPlayer( const rapidjson::Value & o )
{
    PlayerSnap p;
    if ( o.HasMember( "unum" ) && o["unum"].IsInt() ) p.unum = o["unum"].GetInt();
    if ( o.HasMember( "pos" ) ) readXY( o["pos"], p.pos );
    if ( o.HasMember( "vel" ) ) readXY( o["vel"], p.vel );
    if ( o.HasMember( "body_deg" ) ) p.body_deg = readDoubleValue( o["body_deg"] );
    if ( o.HasMember( "ghost" ) && o["ghost"].IsBool() ) p.ghost = o["ghost"].GetBool();
    if ( o.HasMember( "valid" ) && o["valid"].IsBool() ) p.valid = o["valid"].GetBool();
    return p;
}

} // namespace

K0Decision
evaluateP9PressureReliefTouchK0( const K0WorldSnap & snap )
{
    const auto t0 = std::chrono::steady_clock::now();
    K0Decision d;
    d.evaluated = true;
    d.k0_applied = false;
    d.required_control_margin = snap.control_margin;
    d.not_taking_decision_reason = "shadow_only_no_actuation";

    auto pushEx = [&]( const char * reason ) {
        d.exclusions.push_back( reason );
        if ( d.exclusion_reason.empty() ) d.exclusion_reason = reason;
    };

    if ( ! snap.p9_kickable && ! snap.p9_is_carrier ) pushEx( "NOT_KICKABLE" );
    if ( snap.playmode != "play_on" ) pushEx( "PLAYMODE" );
    if ( ! snap.c3_decision.empty() && snap.c3_decision != "NO_SUPPORT_REGION" )
        pushEx( "NOT_NO_SUPPORT" );
    if ( snap.carrier_fallback_class == "SAFE_BACK_PASS" ) pushEx( "SAFE_BACK_PASS" );

    const bool shoot = snap.priority_shoot
        || shootPriorityApprox( snap.p9.pos, snap.opponents );
    const bool pass = snap.priority_pass
        || safePassAny( snap.p9.pos, snap.teammates, snap.opponents );
    if ( shoot ) pushEx( "PRIORITY_SHOT" );
    if ( pass ) pushEx( "PRIORITY_PASS" );

    std::vector<GeomCand> cands;
    GeomCand geom_best;
    rankGeometry( snap, cands, &geom_best );
    const bool any_geom = std::any_of( cands.begin(), cands.end(),
                                       []( const GeomCand & c ) { return c.safe; } );
    if ( ! any_geom && d.exclusions.empty() ) pushEx( "NO_RELIEF_DIRECTION" );

    if ( d.exclusions.empty() && any_geom )
    {
        // ordered unique dirs by score
        std::vector<GeomCand> ordered;
        for ( const auto & c : cands ) if ( c.safe ) ordered.push_back( c );
        std::sort( ordered.begin(), ordered.end(),
                   []( const GeomCand & a, const GeomCand & b ) {
                       if ( a.score != b.score ) return a.score > b.score;
                       if ( a.dir_index != b.dir_index ) return a.dir_index < b.dir_index;
                       return a.radius < b.radius;
                   } );
        if ( std::getenv( "K0_TRACE" ) )
        {
            std::fprintf( stderr, "K0_TRACE cycle=%d n_safe=%zu\n", snap.cycle, ordered.size() );
            std::vector<bool> seen_dbg( kNDirs, false );
            for ( const auto & c : ordered )
            {
                if ( seen_dbg[c.dir_index] ) continue;
                seen_dbg[c.dir_index] = true;
                double sp = 0;
                Proj pr;
                const bool ok = maxSafeFirstSpeed( snap, c.dir_deg, &sp, &pr );
                std::fprintf( stderr,
                              "  dir=%.0f score=%.10f r=%.1f ok=%d sp=%.6f\n",
                              c.dir_deg, c.score, c.radius, (int)ok, ok ? sp : -1.0 );
            }
        }
        std::vector<bool> seen( kNDirs, false );
        bool found = false;
        Proj best_proj;
        GeomCand chosen;
        double best_sp = 0;
        for ( const auto & c : ordered )
        {
            if ( seen[c.dir_index] ) continue;
            seen[c.dir_index] = true;
            double sp = 0;
            Proj pr;
            if ( maxSafeFirstSpeed( snap, c.dir_deg, &sp, &pr ) )
            {
                found = true;
                best_sp = sp;
                best_proj = pr;
                chosen = c;
                break;
            }
        }
        if ( found )
        {
            d.eligible = true;
            d.relief_class = chosen.kind;
            d.candidate_id = chosen.candidate_id;
            d.direction_deg = chosen.dir_deg;
            d.geometric_target = chosen.geom_target;
            d.touch_target = best_proj.ball_t1;
            d.requested_first_speed = best_sp;
            d.kick_power = best_proj.kick_power;
            d.max_speed_along_dir = best_proj.max_speed;
            d.predicted_self_position_t1 = best_proj.self_t1;
            d.predicted_ball_position_t1 = best_proj.ball_t1;
            d.predicted_self_ball_distance_t1 = best_proj.self_ball_d;
            d.raw_kickable_reserve = best_proj.raw_reserve;
            d.net_control_reserve = best_proj.net_reserve;
            d.closest_opponent_distance_t0 = best_proj.min_opp_t0;
            d.closest_opponent_distance_t1 = best_proj.min_opp_t1;
            d.opponent_race_margin = best_proj.min_opp_t1 - ( kOppKickableArea + kOppRaceMargin );
            d.projected_progress = best_proj.progress_x;
            d.projected_pressure_delta = best_proj.press_delta;
            d.field_boundary_margin = std::min(
                kPitchHalfL - std::fabs( best_proj.ball_t1.x ),
                kPitchHalfW - std::fabs( best_proj.ball_t1.y ) );
            d.shadow_status = "K0_SHADOW_ELIGIBLE";
        }
        else
        {
            // classify failure using same order as frozen Python offline
            const double d0 = ordered.empty() ? 0.0 : ordered[0].dir_deg;
            const double ball_dist = dist( snap.p9.pos, snap.ball_pos );
            const double kr = std::max( 1e-6,
                                        kickRate( ball_dist, angDiffAbs( d0, snap.p9.body_deg ),
                                                  snap.kick_power_rate * snap.krate_scale,
                                                  snap.player_size, snap.kickable_margin ) );
            const double ms = std::hypot(
                calcMaxVelocity( d0, kr, snap.ball_vel ).x,
                calcMaxVelocity( d0, kr, snap.ball_vel ).y );
            const Proj proj = projectTouch( snap, 0.15, d0 );
            const Proj proj_max = projectTouch( snap, std::max( ms, kMinFirstSpeed ), d0 );
            if ( ! proj_max.feasible_kick && ms < kMinFirstSpeed ) pushEx( "KICK_NOT_FEASIBLE" );
            else if ( ! proj_max.control_ok && ! proj.control_ok ) pushEx( "NEXT_CYCLE_NOT_KICKABLE" );
            else if ( ! proj_max.opp_race_ok ) pushEx( "OPPONENT_RACE_UNSAFE" );
            else if ( ! proj_max.field_ok ) pushEx( "FIELD_BOUNDARY_UNSAFE" );
            else if ( ! proj_max.regression_ok ) pushEx( "EXCESSIVE_REGRESSION" );
            else if ( ! proj_max.pressure_ok ) pushEx( "PRESSURE_INCREASE" );
            else pushEx( "NO_SAFE_ACTION" );
            d.shadow_status = "K0_SHADOW_EXCLUDED";
        }
    }
    else
    {
        d.shadow_status = "K0_SHADOW_EXCLUDED";
    }

    const auto t1 = std::chrono::steady_clock::now();
    d.runtime_us = static_cast<int>(
        std::chrono::duration_cast<std::chrono::microseconds>( t1 - t0 ).count() );
    return d;
}

bool
buildSnapFromDumpJson( const char * json,
                       K0WorldSnap & out,
                       std::string & error )
{
    rapidjson::Document doc;
    if ( doc.Parse( json ).HasParseError() || ! doc.IsObject() )
    {
        error = "parse_error";
        return false;
    }
    out = K0WorldSnap();
    if ( doc.HasMember( "playmode" ) && doc["playmode"].IsString() )
        out.playmode = doc["playmode"].GetString();
    if ( doc.HasMember( "cycle" ) && doc["cycle"].IsInt() )
        out.cycle = doc["cycle"].GetInt();
    if ( doc.HasMember( "possession_id" ) && doc["possession_id"].IsString() )
        out.possession_id = doc["possession_id"].GetString();
    if ( doc.HasMember( "decision" ) && doc["decision"].IsString() )
        out.c3_decision = doc["decision"].GetString();
    if ( doc.HasMember( "c3_decision" ) && doc["c3_decision"].IsString() )
        out.c3_decision = doc["c3_decision"].GetString();
    if ( doc.HasMember( "no_support" ) && doc["no_support"].IsObject()
         && doc["no_support"].HasMember( "carrier_fallback_class" )
         && doc["no_support"]["carrier_fallback_class"].IsString() )
    {
        out.carrier_fallback_class = doc["no_support"]["carrier_fallback_class"].GetString();
    }
    if ( doc.HasMember( "carrier_fallback_class" ) && doc["carrier_fallback_class"].IsString() )
        out.carrier_fallback_class = doc["carrier_fallback_class"].GetString();
    if ( doc.HasMember( "priority_shoot" ) && doc["priority_shoot"].IsBool() )
        out.priority_shoot = doc["priority_shoot"].GetBool();
    if ( doc.HasMember( "priority_pass" ) && doc["priority_pass"].IsBool() )
        out.priority_pass = doc["priority_pass"].GetBool();

    if ( doc.HasMember( "p9" ) && doc["p9"].IsObject() )
    {
        out.p9 = readPlayer( doc["p9"] );
        if ( doc["p9"].HasMember( "kickable" ) && doc["p9"]["kickable"].IsBool() )
            out.p9_kickable = doc["p9"]["kickable"].GetBool();
        if ( doc["p9"].HasMember( "is_carrier" ) && doc["p9"]["is_carrier"].IsBool() )
            out.p9_is_carrier = doc["p9"]["is_carrier"].GetBool();
    }
    if ( doc.HasMember( "ball" ) && doc["ball"].IsObject() )
    {
        if ( doc["ball"].HasMember( "pos" ) ) readXY( doc["ball"]["pos"], out.ball_pos );
        if ( doc["ball"].HasMember( "vel" ) ) readXY( doc["ball"]["vel"], out.ball_vel );
    }
    const char * tm_key = doc.HasMember( "perceived_teammates_complete" )
        ? "perceived_teammates_complete" : "teammates";
    const char * opp_key = doc.HasMember( "perceived_opponents_complete" )
        ? "perceived_opponents_complete" : "opponents";
    if ( doc.HasMember( tm_key ) && doc[tm_key].IsArray() )
    {
        for ( auto & v : doc[tm_key].GetArray() )
            if ( v.IsObject() ) out.teammates.push_back( readPlayer( v ) );
    }
    if ( doc.HasMember( opp_key ) && doc[opp_key].IsArray() )
    {
        for ( auto & v : doc[opp_key].GetArray() )
            if ( v.IsObject() ) out.opponents.push_back( readPlayer( v ) );
    }
    if ( doc.HasMember( "kickable_area" ) ) out.kickable_area = readDoubleValue( doc["kickable_area"] );
    if ( doc.HasMember( "control_margin" ) ) out.control_margin = readDoubleValue( doc["control_margin"] );
    if ( doc.HasMember( "kick_power_rate" ) ) out.kick_power_rate = readDoubleValue( doc["kick_power_rate"] );
    if ( doc.HasMember( "player_size" ) ) out.player_size = readDoubleValue( doc["player_size"] );
    if ( doc.HasMember( "kickable_margin" ) ) out.kickable_margin = readDoubleValue( doc["kickable_margin"] );
    if ( doc.HasMember( "player_decay" ) ) out.player_decay = readDoubleValue( doc["player_decay"] );
    if ( doc.HasMember( "krate_scale" ) ) out.krate_scale = readDoubleValue( doc["krate_scale"] );
    if ( out.c3_decision.empty() ) out.c3_decision = "NO_SUPPORT_REGION";
    return true;
}

std::string
serializeShadowEvent( const K0WorldSnap & snap,
                      const K0Decision & dec,
                      const char * normal_body_command,
                      const char * chain_category,
                      bool intention_before,
                      bool intention_after,
                      const char * intention_type )
{
    rapidjson::StringBuffer buf;
    rapidjson::Writer<rapidjson::StringBuffer> w( buf );
    w.StartObject();
    w.Key( "type" ); w.String( "k0_touch_shadow" );
    w.Key( "schema_version" ); w.String( "k0_touch_shadow_v1" );
    w.Key( "cycle" ); w.Int( snap.cycle );
    w.Key( "playmode" ); w.String( snap.playmode.c_str() );
    w.Key( "possession_id" ); w.String( snap.possession_id.c_str() );
    w.Key( "c3_decision" ); w.String( snap.c3_decision.c_str() );
    w.Key( "carrier_fallback_class" ); w.String( snap.carrier_fallback_class.c_str() );
    w.Key( "evaluated" ); w.Bool( dec.evaluated );
    w.Key( "eligible" ); w.Bool( dec.eligible );
    w.Key( "exclusion_reason" ); w.String( dec.exclusion_reason.c_str() );
    w.Key( "exclusions" );
    w.StartArray();
    for ( const auto & e : dec.exclusions ) w.String( e.c_str() );
    w.EndArray();
    w.Key( "relief_class" ); w.String( dec.relief_class.c_str() );
    w.Key( "candidate_id" ); w.String( dec.candidate_id.c_str() );
    w.Key( "direction" ); writeDouble( w, dec.direction_deg );
    w.Key( "geometric_target" );
    w.StartArray(); writeDouble( w, dec.geometric_target.x ); writeDouble( w, dec.geometric_target.y ); w.EndArray();
    w.Key( "touch_target" );
    w.StartArray(); writeDouble( w, dec.touch_target.x ); writeDouble( w, dec.touch_target.y ); w.EndArray();
    w.Key( "requested_first_speed" ); writeDouble( w, dec.requested_first_speed );
    w.Key( "kick_power" ); writeDouble( w, dec.kick_power );
    w.Key( "predicted_self_position_t1" );
    w.StartArray(); writeDouble( w, dec.predicted_self_position_t1.x ); writeDouble( w, dec.predicted_self_position_t1.y ); w.EndArray();
    w.Key( "predicted_ball_position_t1" );
    w.StartArray(); writeDouble( w, dec.predicted_ball_position_t1.x ); writeDouble( w, dec.predicted_ball_position_t1.y ); w.EndArray();
    w.Key( "predicted_self_ball_distance_t1" ); writeDouble( w, dec.predicted_self_ball_distance_t1 );
    w.Key( "raw_kickable_reserve" ); writeDouble( w, dec.raw_kickable_reserve );
    w.Key( "required_control_margin" ); writeDouble( w, dec.required_control_margin );
    w.Key( "net_control_reserve" ); writeDouble( w, dec.net_control_reserve );
    w.Key( "closest_opponent_distance_t0" ); writeDouble( w, dec.closest_opponent_distance_t0 );
    w.Key( "closest_opponent_distance_t1" ); writeDouble( w, dec.closest_opponent_distance_t1 );
    w.Key( "opponent_race_margin" ); writeDouble( w, dec.opponent_race_margin );
    w.Key( "projected_progress" ); writeDouble( w, dec.projected_progress );
    w.Key( "projected_pressure_delta" ); writeDouble( w, dec.projected_pressure_delta );
    w.Key( "field_boundary_margin" ); writeDouble( w, dec.field_boundary_margin );
    w.Key( "runtime_us" ); w.Int( dec.runtime_us );
    w.Key( "shadow_status" ); w.String( dec.shadow_status.c_str() );
    w.Key( "k0_applied" ); w.Bool( false );
    w.Key( "K0_APPLIED" ); w.Int( 0 );
    w.Key( "not_taking_decision_reason" ); w.String( dec.not_taking_decision_reason.c_str() );
    w.Key( "normal_body_command" ); w.String( normal_body_command ? normal_body_command : "" );
    w.Key( "chain_category" ); w.String( chain_category ? chain_category : "" );
    w.Key( "intention_before" ); w.Bool( intention_before );
    w.Key( "intention_after" ); w.Bool( intention_after );
    w.Key( "intention_type" ); w.String( intention_type ? intention_type : "" );
    w.Key( "primitive_plan" );
    w.StartObject();
    w.Key( "class" ); w.String( "Body_KickOneStep" );
    w.Key( "force_mode" ); w.Bool( false );
    w.Key( "execute_called" ); w.Bool( false );
    w.Key( "target" );
    w.StartArray(); writeDouble( w, dec.touch_target.x ); writeDouble( w, dec.touch_target.y ); w.EndArray();
    w.Key( "first_speed" ); writeDouble( w, dec.requested_first_speed );
    w.EndObject();
    w.Key( "kickable_area" ); writeDouble( w, snap.kickable_area );
    w.Key( "control_margin" ); writeDouble( w, snap.control_margin );
    w.Key( "kick_power_rate" ); writeDouble( w, snap.kick_power_rate );
    w.Key( "player_size" ); writeDouble( w, snap.player_size );
    w.Key( "kickable_margin" ); writeDouble( w, snap.kickable_margin );
    w.Key( "player_decay" ); writeDouble( w, snap.player_decay );
    w.Key( "krate_scale" ); writeDouble( w, snap.krate_scale );
    // dump inputs for prospective replay
    w.Key( "p9" );
    w.StartObject();
    w.Key( "unum" ); w.Int( snap.p9.unum );
    w.Key( "pos" ); w.StartArray(); writeDouble( w, snap.p9.pos.x ); writeDouble( w, snap.p9.pos.y ); w.EndArray();
    w.Key( "vel" ); w.StartArray(); writeDouble( w, snap.p9.vel.x ); writeDouble( w, snap.p9.vel.y ); w.EndArray();
    w.Key( "body_deg" ); writeDouble( w, snap.p9.body_deg );
    w.Key( "kickable" ); w.Bool( snap.p9_kickable );
    w.Key( "is_carrier" ); w.Bool( snap.p9_is_carrier );
    w.EndObject();
    w.Key( "ball" );
    w.StartObject();
    w.Key( "pos" ); w.StartArray(); writeDouble( w, snap.ball_pos.x ); writeDouble( w, snap.ball_pos.y ); w.EndArray();
    w.Key( "vel" ); w.StartArray(); writeDouble( w, snap.ball_vel.x ); writeDouble( w, snap.ball_vel.y ); w.EndArray();
    w.EndObject();
    w.Key( "perceived_teammates_complete" );
    w.StartArray();
    for ( const auto & tm : snap.teammates )
    {
        w.StartObject();
        w.Key( "unum" ); w.Int( tm.unum );
        w.Key( "pos" ); w.StartArray(); writeDouble( w, tm.pos.x ); writeDouble( w, tm.pos.y ); w.EndArray();
        w.Key( "vel" ); w.StartArray(); writeDouble( w, tm.vel.x ); writeDouble( w, tm.vel.y ); w.EndArray();
        w.Key( "valid" ); w.Bool( tm.valid );
        w.Key( "ghost" ); w.Bool( tm.ghost );
        w.EndObject();
    }
    w.EndArray();
    w.Key( "perceived_opponents_complete" );
    w.StartArray();
    for ( const auto & o : snap.opponents )
    {
        w.StartObject();
        w.Key( "unum" ); w.Int( o.unum );
        w.Key( "pos" ); w.StartArray(); writeDouble( w, o.pos.x ); writeDouble( w, o.pos.y ); w.EndArray();
        w.Key( "vel" ); w.StartArray(); writeDouble( w, o.vel.x ); writeDouble( w, o.vel.y ); w.EndArray();
        w.Key( "valid" ); w.Bool( o.valid );
        w.Key( "ghost" ); w.Bool( o.ghost );
        w.EndObject();
    }
    w.EndArray();
    w.EndObject();
    return buf.GetString();
}

} // namespace P9PressureReliefTouchK0
