// -*-c++-*-
/*!
  \file c3_hybrid_shadow_eval.cpp
  \brief Pure evaluate + dump JSON IO (no WorldModel / Strategy dependency).
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "c3_hybrid_shadow.h"

#include <rcsc/common/server_param.h>
#include <rcsc/geom/vector_2d.h>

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
#include <map>
#include <tuple>

namespace C3HybridShadow {

namespace {

using rcsc::Vector2D;
using rcsc::ServerParam;

constexpr double V_RUN = 7.0;
constexpr double HORIZON_S = 1.5;
constexpr double R_MAX = 8.5;
constexpr double THETA_MAX = 75.0;
constexpr double OFFSIDE_M = 1.0;
constexpr double LANE_CLR = 2.0;
constexpr double RACE_M = 0.20;
constexpr double PASS_MIN = 3.0;
constexpr double PASS_MAX = 28.0;
constexpr double SEP_MIN = 2.5;
constexpr double OUTLET_GAIN_MIN = -4.0;
constexpr double HOME_DISP_MAX = 10.0;
constexpr double RECOVERY_ETA_MAX = 2.5;
constexpr int PLAYERS_AHEAD_MAX = 2;
constexpr int BUDGET_USEC = 1200;
constexpr int MAX_RAW = 48;

double angDiffDeg( double a, double b )
{
    double d = std::fmod( a - b + 180.0, 360.0 );
    if ( d < 0.0 ) d += 360.0;
    d -= 180.0;
    return std::fabs( d );
}

bool inField( const Vector2D & p )
{
    return std::fabs( p.x ) <= ServerParam::i().pitchHalfLength()
        && std::fabs( p.y ) <= ServerParam::i().pitchHalfWidth();
}

double bodyDirDeg( const Vector2D & runner,
                   const Vector2D & carrier,
                   const Vector2D & vel )
{
    if ( vel.r() >= 0.3 ) return vel.th().degree();
    const Vector2D d( ( carrier.x - runner.x ) * 0.35 + 1.0,
                      ( carrier.y - runner.y ) * 0.35 );
    return d.th().degree();
}

bool reachable( const Vector2D & p,
                const Vector2D & runner,
                const Vector2D & carrier,
                const Vector2D & vel,
                double * out_eta )
{
    const double dist = runner.dist( p );
    if ( dist > R_MAX ) return false;
    const double bdir = bodyDirDeg( runner, carrier, vel );
    const double adir = ( p - runner ).th().degree();
    const double turn = angDiffDeg( bdir, adir );
    if ( turn > THETA_MAX ) return false;
    const double eta = dist / V_RUN + ( turn / 180.0 ) * 0.25;
    if ( out_eta ) *out_eta = eta;
    return eta <= HORIZON_S;
}

double segmentClearance( const Vector2D & a,
                         const Vector2D & b,
                         const std::vector<PlayerView> & opponents )
{
    double best = 1e9;
    for ( const PlayerView & o : opponents )
    {
        if ( ! o.valid ) continue;
        const bool stale = o.age_cycles > 8 || o.pos_count > 8;
        const bool ghost = o.ghost;
        Vector2D rel = o.pos - a;
        Vector2D ab = b - a;
        const double L2 = ab.r2();
        double d;
        if ( L2 < 1e-9 ) d = a.dist( o.pos );
        else
        {
            double t = ( rel.x * ab.x + rel.y * ab.y ) / L2;
            t = std::max( 0.0, std::min( 1.0, t ) );
            d = ( a + ab * t ).dist( o.pos );
        }
        if ( ghost || stale ) d *= 0.85;
        best = std::min( best, d );
    }
    return best;
}

struct OutletEval {
    bool full_utility = false;
    std::string stage;
    double onside_margin = 0;
    double pass_dist = 0;
    double team_sep = 0;
    double runner_eta = 99;
    double runner_dist = 0;
    double clearance = 0;
    double race_margin = 0;
    double gain_x = 0;
};

OutletEval evalOutlet( const Vector2D & p,
                       const Vector2D & carrier,
                       const Vector2D & runner,
                       int runner_unum,
                       const Vector2D & vel,
                       const C3WorldView & view )
{
    OutletEval e;
    if ( ! inField( p ) ) { e.stage = "in_field"; return e; }
    e.onside_margin = view.offside_line_x - p.x;
    if ( e.onside_margin < OFFSIDE_M ) { e.stage = "onside"; return e; }
    e.pass_dist = carrier.dist( p );
    if ( e.pass_dist < PASS_MIN || e.pass_dist > PASS_MAX )
    {
        e.stage = "pass_distance";
        return e;
    }
    e.team_sep = 1e9;
    for ( const PlayerView & tm : view.teammates )
    {
        if ( ! tm.valid ) continue;
        if ( tm.unum == 9 || tm.unum == runner_unum ) continue;
        e.team_sep = std::min( e.team_sep, tm.pos.dist( p ) );
    }
    if ( e.team_sep < SEP_MIN ) { e.stage = "team_separation"; return e; }
    if ( ! reachable( p, runner, carrier, vel, &e.runner_eta ) )
    {
        e.stage = "reachable";
        return e;
    }
    e.runner_dist = runner.dist( p );
    e.clearance = segmentClearance( carrier, p, view.opponents );
    if ( e.clearance < LANE_CLR ) { e.stage = "pass_lane"; return e; }
    double nearest = 1e9;
    for ( const PlayerView & o : view.opponents )
    {
        if ( ! o.valid || o.ghost ) continue;
        nearest = std::min( nearest, o.pos.dist( p ) );
    }
    e.race_margin = nearest / V_RUN - e.runner_eta;
    if ( e.race_margin < RACE_M ) { e.stage = "defender_race"; return e; }
    e.gain_x = p.x - carrier.x;
    const double dy = std::fabs( p.y - carrier.y );
    if ( ! ( e.gain_x >= OUTLET_GAIN_MIN || dy >= 1.0 ) )
    {
        e.stage = "outlet_exit";
        return e;
    }
    e.full_utility = true;
    e.stage = "utility_pass";
    return e;
}

struct Safety {
    bool pass = false;
    bool open_corridor = false;
    double home_disp = 0;
    double recovery_eta = 0;
    int players_ahead = 0;
    int offside_n = 0;
    int central_cover = 0;
    std::vector<std::string> failed;
};

Safety evalSafety( const C3WorldView & view,
                   int runner_unum,
                   const Vector2D & target )
{
    Safety s;
    const Vector2D & ball = view.ball_pos;
    Vector2D home;
    bool home_ok = false;
    for ( const PlayerView & tm : view.teammates )
    {
        if ( tm.unum == runner_unum && tm.home_valid )
        {
            home = tm.home_pos;
            home_ok = true;
            break;
        }
    }
    s.home_disp = home_ok ? home.dist( target ) : 0.0;
    s.offside_n = ( view.offside_line_x - target.x < OFFSIDE_M ) ? 1 : 0;
    s.recovery_eta = ( target.x > ball.x ) ? ( target.x - ball.x ) / V_RUN : 0.0;
    s.players_ahead = 0;
    s.central_cover = 0;
    for ( const PlayerView & tm : view.teammates )
    {
        if ( ! tm.valid || tm.unum == 9 ) continue;
        Vector2D p = ( tm.unum == runner_unum ) ? target : tm.pos;
        if ( p.x > ball.x + 1.0 ) ++s.players_ahead;
        if ( std::fabs( p.y ) <= 8.0
             && p.x >= ball.x - 15.0
             && p.x <= ball.x + 5.0 )
        {
            ++s.central_cover;
        }
    }
    s.open_corridor = s.central_cover < 2;
    if ( s.offside_n > 0 ) s.failed.push_back( "offside" );
    if ( s.open_corridor ) s.failed.push_back( "open_central_corridor" );
    if ( s.home_disp > HOME_DISP_MAX ) s.failed.push_back( "home_displacement" );
    if ( s.recovery_eta > RECOVERY_ETA_MAX ) s.failed.push_back( "recovery_eta" );
    if ( s.players_ahead > PLAYERS_AHEAD_MAX ) s.failed.push_back( "players_ahead" );
    s.pass = s.failed.empty();
    return s;
}

struct Cand {
    int runner_unum = 0;
    int gen_index = 0;
    Vector2D pos;
    OutletEval ev;
    Safety safety;
    std::string candidate_id;
};

bool better( const Cand & a, const Cand & b )
{
    auto key = []( const Cand & c ) {
        return std::make_tuple(
            -c.ev.race_margin,
            -c.ev.clearance,
            c.ev.runner_eta,
            std::fabs( c.ev.gain_x ),
            -c.ev.team_sep,
            c.runner_unum,
            c.gen_index );
    };
    return key( a ) < key( b );
}

void generateLattice( const Vector2D & runner,
                      const Vector2D & carrier,
                      const Vector2D & vel,
                      std::vector<Vector2D> & out )
{
    static const double radials[] = { 2.0, 3.5, 5.0, 6.5, 8.0 };
    static const double angs[] = { -60, -30, -15, 0, 15, 30, 60 };
    const double bdir = bodyDirDeg( runner, carrier, vel );
    out.clear();
    for ( double r : radials )
    {
        for ( double a : angs )
        {
            if ( (int)out.size() >= MAX_RAW ) return;
            const double ang = ( bdir + a ) * M_PI / 180.0;
            Vector2D p( runner.x + r * std::cos( ang ),
                        runner.y + r * std::sin( ang ) );
            double eta;
            if ( reachable( p, runner, carrier, vel, &eta ) && inField( p ) )
            {
                out.push_back( p );
            }
        }
    }
}

std::string makeCandidateId( int runner, int gen, const Vector2D & /*p*/ )
{
    // Identity is runner + generation index; target is logged separately at %.17g.
    char buf[64];
    std::snprintf( buf, sizeof( buf ), "r%d_g%d", runner, gen );
    return std::string( buf );
}

std::string classifyFallback( const C3WorldView & view )
{
    const Vector2D & carrier = view.p9.pos;
    double press = 99.0;
    for ( const PlayerView & o : view.opponents )
    {
        if ( ! o.valid || o.ghost ) continue;
        press = std::min( press, o.pos.dist( carrier ) );
    }
    std::vector<int> free_dirs;
    for ( int a = 0; a < 360; a += 45 )
    {
        const double rad = a * M_PI / 180.0;
        bool clear = true;
        for ( double dstep = 2.0; dstep <= 6.0 + 1e-9; dstep += 2.0 )
        {
            Vector2D p( carrier.x + dstep * std::cos( rad ),
                        carrier.y + dstep * std::sin( rad ) );
            for ( const PlayerView & o : view.opponents )
            {
                if ( ! o.valid ) continue;
                if ( o.pos.dist( p ) < 2.0 ) { clear = false; break; }
            }
            if ( ! clear ) break;
        }
        Vector2D end( carrier.x + 6 * std::cos( rad ),
                      carrier.y + 6 * std::sin( rad ) );
        if ( clear && inField( end ) ) free_dirs.push_back( a );
    }
    const double sideline = std::min(
        ServerParam::i().pitchHalfWidth() - std::fabs( carrier.y ),
        ServerParam::i().pitchHalfLength() - std::fabs( carrier.x ) );
    int frontal = 0;
    for ( const PlayerView & o : view.opponents )
    {
        if ( ! o.valid ) continue;
        if ( o.pos.x >= carrier.x
             && std::fabs( o.pos.y - carrier.y ) <= 4.0
             && o.pos.dist( carrier ) <= 10.0 )
        {
            ++frontal;
        }
    }
    bool safe_back = false;
    for ( const PlayerView & tm : view.teammates )
    {
        if ( ! tm.valid || tm.unum == 9 ) continue;
        if ( tm.pos.x < carrier.x - 2.0 && tm.pos.dist( carrier ) <= 18.0 )
        {
            if ( segmentClearance( carrier, tm.pos, view.opponents ) >= LANE_CLR )
            {
                safe_back = true;
                break;
            }
        }
    }
    if ( safe_back && press < 4.0 ) return "SAFE_BACK_PASS";
    if ( press >= 4.5 && ! free_dirs.empty() )
    {
        bool lat = false;
        for ( int a : free_dirs )
        {
            const int m = a % 180;
            if ( m >= 45 && m <= 135 ) lat = true;
        }
        if ( lat && sideline >= 3.0 ) return "LATERAL_ESCAPE";
        bool fwd = false;
        for ( int a : free_dirs )
        {
            if ( a <= 30 || a >= 330 ) fwd = true;
        }
        if ( fwd && frontal == 0 ) return "CONTROLLED_DRIBBLE";
        return "SHIELD_AND_WAIT";
    }
    if ( safe_back ) return "SAFE_BACK_PASS";
    if ( free_dirs.empty() && press >= 3.0 ) return "SHIELD_AND_WAIT";
    if ( ! free_dirs.empty() && frontal <= 1 ) return "CONTROLLED_DRIBBLE";
    if ( ! free_dirs.empty() ) return "LATERAL_ESCAPE";
    return "NO_SAFE_ACTION";
}

void writeDouble( rapidjson::Writer<rapidjson::StringBuffer> & w, double x )
{
    // Bit-exact round-trip: JSON string "hex:<16 hex digits>" (%.17g is not always
    // sufficient across snprintf/strtod edge cases for lattice trig).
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

void writeVec( rapidjson::Writer<rapidjson::StringBuffer> & w, const Vector2D & p, bool ok )
{
    w.StartArray();
    if ( ok ) { writeDouble( w, p.x ); writeDouble( w, p.y ); }
    else { w.Null(); w.Null(); }
    w.EndArray();
}

void writePlayer( rapidjson::Writer<rapidjson::StringBuffer> & w, const PlayerView & p )
{
    w.StartObject();
    w.Key( "unum" ); w.Int( p.unum );
    w.Key( "pos" ); writeVec( w, p.pos, p.valid );
    w.Key( "vel" ); writeVec( w, p.vel, true );
    w.Key( "body_deg" ); writeDouble( w, p.body_deg );
    w.Key( "pos_count" ); w.Int( p.pos_count );
    w.Key( "vel_count" ); w.Int( p.vel_count );
    w.Key( "body_count" ); w.Int( p.body_count );
    w.Key( "ghost" ); w.Bool( p.ghost );
    w.Key( "valid" ); w.Bool( p.valid );
    w.Key( "confidence" ); writeDouble( w, p.confidence );
    w.Key( "age_cycles" ); w.Int( p.age_cycles );
    w.Key( "goalie" ); w.Bool( p.goalie );
    w.Key( "home_pos" ); writeVec( w, p.home_pos, p.home_valid );
    w.EndObject();
}

bool readVec( const rapidjson::Value & v, Vector2D & out )
{
    if ( ! v.IsArray() || v.Size() < 2 ) return false;
    if ( v[0].IsNull() || v[1].IsNull() ) return false;
    bool ok0 = false, ok1 = false;
    const double x = readDoubleValue( v[0], &ok0 );
    const double y = readDoubleValue( v[1], &ok1 );
    if ( ! ok0 || ! ok1 ) return false;
    out = Vector2D( x, y );
    return true;
}

PlayerView readPlayer( const rapidjson::Value & v )
{
    PlayerView p;
    if ( v.HasMember( "unum" ) && v["unum"].IsInt() ) p.unum = v["unum"].GetInt();
    if ( v.HasMember( "pos" ) ) p.valid = readVec( v["pos"], p.pos );
    if ( v.HasMember( "vel" ) ) readVec( v["vel"], p.vel );
    if ( v.HasMember( "body_deg" ) )
    {
        bool ok = false;
        p.body_deg = readDoubleValue( v["body_deg"], &ok );
        (void)ok;
    }
    if ( v.HasMember( "pos_count" ) && v["pos_count"].IsInt() ) p.pos_count = v["pos_count"].GetInt();
    if ( v.HasMember( "vel_count" ) && v["vel_count"].IsInt() ) p.vel_count = v["vel_count"].GetInt();
    if ( v.HasMember( "body_count" ) && v["body_count"].IsInt() ) p.body_count = v["body_count"].GetInt();
    if ( v.HasMember( "ghost" ) && v["ghost"].IsBool() ) p.ghost = v["ghost"].GetBool();
    if ( v.HasMember( "valid" ) && v["valid"].IsBool() ) p.valid = v["valid"].GetBool();
    if ( v.HasMember( "confidence" ) )
    {
        bool ok = false;
        p.confidence = readDoubleValue( v["confidence"], &ok );
        (void)ok;
    }
    if ( v.HasMember( "age_cycles" ) && v["age_cycles"].IsInt() ) p.age_cycles = v["age_cycles"].GetInt();
    if ( v.HasMember( "goalie" ) && v["goalie"].IsBool() ) p.goalie = v["goalie"].GetBool();
    if ( v.HasMember( "home_pos" ) ) p.home_valid = readVec( v["home_pos"], p.home_pos );
    return p;
}

} // namespace

C3Decision
evaluateC3HybridDecision( const C3WorldView & view,
                          bool fill_candidate_traces )
{
    C3Decision d;
    const auto t0 = std::chrono::steady_clock::now();

    if ( view.playmode != "play_on" )
    {
        d.decision = "NOT_ELIGIBLE";
        d.not_eligible_reason = std::string( "playmode:" ) + view.playmode;
    }
    else if ( ! view.our_ball )
    {
        d.decision = "NOT_ELIGIBLE";
        d.not_eligible_reason = "not_our_ball";
    }
    else if ( ! ( view.p9_is_carrier || view.p9_kickable ) )
    {
        d.decision = "NOT_ELIGIBLE";
        d.not_eligible_reason = "p9_not_carrier";
    }
    else if ( view.self_unum != 9 )
    {
        d.decision = "NOT_ELIGIBLE";
        d.not_eligible_reason = "evaluator_not_p9";
    }
    else if ( view.evaluation_index_in_possession != 0 )
    {
        d.decision = "NOT_ELIGIBLE";
        d.not_eligible_reason = "not_first_eval_in_possession";
    }

    Cand best_full;
    bool have_full = false;
    Cand best_util;
    bool have_util = false;
    std::string empty_reason[2] = { "no_raw", "no_raw" };

    if ( d.decision.empty() )
    {
        const Vector2D carrier = view.p9.pos;
        const Vector2D ball = view.ball_pos;
        std::vector<Vector2D> lattice;
        for ( int ri = 0; ri < 2; ++ri )
        {
            const int unum = ( ri == 0 ) ? 10 : 11;
            const PlayerView & runner = ( unum == 10 ) ? view.runner10 : view.runner11;
            if ( ! runner.valid )
            {
                empty_reason[ri] = "runner_absent";
                continue;
            }
            generateLattice( runner.pos, carrier, runner.vel, lattice );
            d.funnel_raw[ri] = (int)lattice.size();
            std::map<std::string, int> stages;
            for ( int i = 0; i < (int)lattice.size(); ++i )
            {
                OutletEval ev = evalOutlet( lattice[i], carrier, runner.pos, unum, runner.vel, view );
                stages[ev.stage] += 1;
                Safety safety;
                if ( ev.full_utility )
                {
                    ++d.funnel_util[ri];
                    safety = evalSafety( view, unum, lattice[i] );
                }
                if ( fill_candidate_traces )
                {
                    C3CandidateTrace tr;
                    tr.candidate_id = makeCandidateId( unum, i, lattice[i] );
                    tr.runner_unum = unum;
                    tr.generation_index = i;
                    tr.target = lattice[i];
                    tr.stage = ev.stage;
                    tr.full_utility = ev.full_utility;
                    tr.safety_pass = ev.full_utility && safety.pass;
                    tr.race_margin = ev.race_margin;
                    tr.clearance = ev.clearance;
                    tr.runner_eta = ev.runner_eta;
                    tr.gain_x = ev.gain_x;
                    tr.onside_margin = ev.onside_margin;
                    tr.team_sep = ev.team_sep;
                    if ( ev.full_utility )
                    {
                        tr.home_disp = safety.home_disp;
                        tr.recovery_eta = safety.recovery_eta;
                        tr.players_ahead = safety.players_ahead;
                        tr.open_corridor = safety.open_corridor;
                    }
                    d.candidate_traces.push_back( tr );
                }
                if ( ! ev.full_utility ) continue;
                Cand c;
                c.runner_unum = unum;
                c.gen_index = i;
                c.pos = lattice[i];
                c.ev = ev;
                c.safety = safety;
                c.candidate_id = makeCandidateId( unum, i, lattice[i] );
                if ( ! have_util || better( c, best_util ) )
                {
                    best_util = c;
                    have_util = true;
                }
                if ( c.safety.pass )
                {
                    ++d.funnel_safe[ri];
                    if ( ! have_full || better( c, best_full ) )
                    {
                        best_full = c;
                        have_full = true;
                    }
                }
            }
            if ( d.funnel_safe[ri] == 0 )
            {
                if ( d.funnel_util[ri] > 0 ) empty_reason[ri] = "utility_pass_safety_fail";
                else if ( ! stages.empty() )
                {
                    empty_reason[ri] = stages.begin()->first;
                    for ( const auto & kv : stages )
                    {
                        if ( kv.second > stages[empty_reason[ri]] )
                            empty_reason[ri] = kv.first;
                    }
                }
            }
            else empty_reason[ri].clear();
        }
        d.empty_reason_10 = empty_reason[0];
        d.empty_reason_11 = empty_reason[1];
        if ( have_full )
        {
            d.decision = "OUTLET_AVAILABLE";
            d.selected_runner = best_full.runner_unum;
            d.selected_target = best_full.pos;
            d.has_target = true;
            d.classification = "utility_pass_safety_pass";
            d.selection_reason = "best_utility_and_safety_among_10_11";
            d.selected_candidate_id = best_full.candidate_id;
            d.selected_generation_index = best_full.gen_index;
            d.race_margin = best_full.ev.race_margin;
            d.clearance = best_full.ev.clearance;
            d.runner_eta = best_full.ev.runner_eta;
            d.gain_x = best_full.ev.gain_x;
            d.onside_margin = best_full.ev.onside_margin;
            d.home_disp = best_full.safety.home_disp;
            d.recovery_eta = best_full.safety.recovery_eta;
            d.players_ahead = best_full.safety.players_ahead;
            d.open_corridor = best_full.safety.open_corridor;
        }
        else
        {
            d.decision = "NO_SUPPORT_REGION";
            d.carrier_fallback_class = classifyFallback( view );
            if ( have_util )
            {
                d.selected_runner = best_util.runner_unum;
                d.selected_target = best_util.pos;
                d.has_target = true;
                d.classification = "utility_pass_safety_fail";
                d.selected_candidate_id = best_util.candidate_id;
                d.selected_generation_index = best_util.gen_index;
                d.race_margin = best_util.ev.race_margin;
                d.clearance = best_util.ev.clearance;
                d.runner_eta = best_util.ev.runner_eta;
                d.gain_x = best_util.ev.gain_x;
                d.onside_margin = best_util.ev.onside_margin;
                d.home_disp = best_util.safety.home_disp;
                d.recovery_eta = best_util.safety.recovery_eta;
                d.players_ahead = best_util.safety.players_ahead;
                d.open_corridor = best_util.safety.open_corridor;
                d.safety_failed_gates = best_util.safety.failed;
            }
            else
            {
                d.classification = "utility_empty";
            }
        }
    }

    const auto t1 = std::chrono::steady_clock::now();
    d.elapsed_usec = (int)std::chrono::duration_cast<std::chrono::microseconds>( t1 - t0 ).count();
    d.budget_exhausted = d.elapsed_usec > BUDGET_USEC;
    return d;
}

bool
buildViewFromDumpJson( const char * json,
                       C3WorldView & out,
                       std::string & error )
{
    rapidjson::Document doc;
    if ( doc.Parse( json ).HasParseError() || ! doc.IsObject() )
    {
        error = "json_parse_error";
        return false;
    }
    if ( ! doc.HasMember( "type" ) || ! doc["type"].IsString()
         || std::string( doc["type"].GetString() ) != "c3_hybrid_shadow" )
    {
        error = "wrong_type";
        return false;
    }
    out = C3WorldView();
    if ( doc.HasMember( "playmode" ) && doc["playmode"].IsString() )
        out.playmode = doc["playmode"].GetString();
    if ( doc.HasMember( "self_unum" ) && doc["self_unum"].IsInt() )
        out.self_unum = doc["self_unum"].GetInt();
    if ( doc.HasMember( "evaluation_index_in_possession" ) && doc["evaluation_index_in_possession"].IsInt() )
        out.evaluation_index_in_possession = doc["evaluation_index_in_possession"].GetInt();
    if ( doc.HasMember( "possession_id" ) && doc["possession_id"].IsString() )
        out.possession_id = doc["possession_id"].GetString();
    if ( doc.HasMember( "cycle" ) && doc["cycle"].IsInt() )
        out.cycle = doc["cycle"].GetInt();
    if ( doc.HasMember( "offside_line_x" ) )
        out.offside_line_x = readDoubleValue( doc["offside_line_x"] );
    if ( doc.HasMember( "attack_direction" ) )
        out.attack_direction = readDoubleValue( doc["attack_direction"] );

    // Eligibility reconstruction from decision metadata when present
    out.our_ball = true;
    if ( doc.HasMember( "not_eligible_reason" ) && doc["not_eligible_reason"].IsString() )
    {
        const std::string r = doc["not_eligible_reason"].GetString();
        if ( r == "not_our_ball" ) out.our_ball = false;
        if ( r == "not_first_eval_in_possession" ) out.evaluation_index_in_possession = 1;
    }
    if ( out.playmode == "other" ) out.playmode = "other"; // keep; evaluate maps via != play_on

    if ( doc.HasMember( "ball" ) && doc["ball"].IsObject() )
    {
        const auto & b = doc["ball"];
        if ( b.HasMember( "pos" ) ) readVec( b["pos"], out.ball_pos );
        if ( b.HasMember( "vel" ) ) readVec( b["vel"], out.ball_vel );
        if ( b.HasMember( "pos_count" ) && b["pos_count"].IsInt() ) out.ball_pos_count = b["pos_count"].GetInt();
        if ( b.HasMember( "vel_count" ) && b["vel_count"].IsInt() ) out.ball_vel_count = b["vel_count"].GetInt();
    }
    if ( doc.HasMember( "p9" ) && doc["p9"].IsObject() )
    {
        out.p9 = readPlayer( doc["p9"] );
        out.p9.unum = 9;
        if ( doc["p9"].HasMember( "kickable" ) && doc["p9"]["kickable"].IsBool() )
            out.p9_kickable = doc["p9"]["kickable"].GetBool();
        if ( doc["p9"].HasMember( "is_carrier" ) && doc["p9"]["is_carrier"].IsBool() )
            out.p9_is_carrier = doc["p9"]["is_carrier"].GetBool();
        if ( doc.HasMember( "not_eligible_reason" ) && doc["not_eligible_reason"].IsString()
             && std::string( doc["not_eligible_reason"].GetString() ) == "p9_not_carrier" )
        {
            out.p9_kickable = false;
            out.p9_is_carrier = false;
        }
    }
    if ( ! doc.HasMember( "perceived_opponents_complete" )
         || ! doc["perceived_opponents_complete"].IsArray()
         || ! doc.HasMember( "perceived_teammates_complete" )
         || ! doc["perceived_teammates_complete"].IsArray() )
    {
        error = "RUNTIME_STATE_NOT_LOGGED: missing perceived_*_complete";
        return false;
    }
    for ( auto & tm : doc["perceived_teammates_complete"].GetArray() )
    {
        PlayerView p = readPlayer( tm );
        out.teammates.push_back( p );
        if ( p.unum == 10 ) out.runner10 = p;
        if ( p.unum == 11 ) out.runner11 = p;
        if ( p.unum == 9 && ! out.p9.valid ) out.p9 = p;
    }
    // Prefer runners block if present
    if ( doc.HasMember( "runners" ) && doc["runners"].IsObject() )
    {
        for ( const char * key : { "10", "11" } )
        {
            if ( ! doc["runners"].HasMember( key ) ) continue;
            const auto & r = doc["runners"][key];
            PlayerView * dest = ( key[0] == '1' && key[1] == '0' ) ? &out.runner10 : &out.runner11;
            if ( r.HasMember( "present" ) && r["present"].IsBool() && r["present"].GetBool()
                 && r.HasMember( "pos" ) )
            {
                dest->valid = readVec( r["pos"], dest->pos );
                dest->unum = ( key[1] == '0' ) ? 10 : 11;
            }
        }
    }
    for ( auto & o : doc["perceived_opponents_complete"].GetArray() )
    {
        out.opponents.push_back( readPlayer( o ) );
    }
    std::sort( out.opponents.begin(), out.opponents.end(),
               []( const PlayerView & a, const PlayerView & b ) {
                   if ( a.unum != b.unum ) return a.unum < b.unum;
                   if ( a.pos.x != b.pos.x ) return a.pos.x < b.pos.x;
                   return a.pos.y < b.pos.y;
               } );
    return true;
}

std::string
serializeShadowEvent( const C3WorldView & view,
                      const C3Decision & dec )
{
    rapidjson::StringBuffer buf;
    rapidjson::Writer<rapidjson::StringBuffer> w( buf );
    w.StartObject();
    w.Key( "type" ); w.String( "c3_hybrid_shadow" );
    w.Key( "schema_version" ); w.String( "c3_hybrid_shadow_v2" );
    w.Key( "cycle" ); w.Int( view.cycle );
    w.Key( "stopped_cycle" ); w.Int( view.stopped_cycle );
    w.Key( "playmode" ); w.String( view.playmode.c_str() );
    w.Key( "self_unum" ); w.Int( view.self_unum );
    w.Key( "attack_direction" ); writeDouble( w, view.attack_direction );
    w.Key( "possession_id" ); w.String( view.possession_id.c_str() );
    w.Key( "evaluation_index_in_possession" ); w.Int( view.evaluation_index_in_possession );
    w.Key( "elapsed_usec" ); w.Int( dec.elapsed_usec );
    w.Key( "budget_usec" ); w.Int( BUDGET_USEC );
    w.Key( "budget_exhausted" ); w.Bool( dec.budget_exhausted );
    w.Key( "decision" ); w.String( dec.decision.c_str() );
    w.Key( "not_eligible_reason" );
    if ( dec.not_eligible_reason.empty() ) w.Null();
    else w.String( dec.not_eligible_reason.c_str() );

    w.Key( "ball" ); w.StartObject();
    w.Key( "pos" ); writeVec( w, view.ball_pos, true );
    w.Key( "vel" ); writeVec( w, view.ball_vel, true );
    w.Key( "pos_count" ); w.Int( view.ball_pos_count );
    w.Key( "vel_count" ); w.Int( view.ball_vel_count );
    w.Key( "ghost" ); w.Bool( view.ball_ghost );
    w.EndObject();

    w.Key( "p9" ); w.StartObject();
    w.Key( "unum" ); w.Int( 9 );
    w.Key( "pos" ); writeVec( w, view.p9.pos, view.p9.valid );
    w.Key( "vel" ); writeVec( w, view.p9.vel, true );
    w.Key( "body_deg" ); writeDouble( w, view.p9.body_deg );
    w.Key( "pos_count" ); w.Int( view.p9.pos_count );
    w.Key( "vel_count" ); w.Int( view.p9.vel_count );
    w.Key( "body_count" ); w.Int( view.p9.body_count );
    w.Key( "ghost" ); w.Bool( view.p9.ghost );
    w.Key( "kickable" ); w.Bool( view.p9_kickable );
    w.Key( "is_carrier" ); w.Bool( view.p9_is_carrier );
    w.EndObject();

    w.Key( "offside_line_x" ); writeDouble( w, view.offside_line_x );

    w.Key( "perceived_opponents_complete" ); w.StartArray();
    for ( const PlayerView & o : view.opponents ) writePlayer( w, o );
    w.EndArray();

    w.Key( "perceived_teammates_complete" ); w.StartArray();
    for ( const PlayerView & tm : view.teammates ) writePlayer( w, tm );
    w.EndArray();

    w.Key( "runners" ); w.StartObject();
    for ( int u : { 10, 11 } )
    {
        char key[8]; std::snprintf( key, sizeof( key ), "%d", u );
        const PlayerView & r = ( u == 10 ) ? view.runner10 : view.runner11;
        w.Key( key ); w.StartObject();
        w.Key( "present" ); w.Bool( r.valid );
        w.Key( "pos" ); writeVec( w, r.pos, r.valid );
        w.Key( "vel" ); writeVec( w, r.vel, r.valid );
        w.EndObject();
    }
    w.EndObject();

    w.Key( "per_runner_funnel" ); w.StartObject();
    for ( int ri = 0; ri < 2; ++ri )
    {
        char key[8]; std::snprintf( key, sizeof( key ), "%d", ri == 0 ? 10 : 11 );
        w.Key( key ); w.StartObject();
        w.Key( "n_raw" ); w.Int( dec.funnel_raw[ri] );
        w.Key( "n_after_utility" ); w.Int( dec.funnel_util[ri] );
        w.Key( "n_after_defensive_safety" ); w.Int( dec.funnel_safe[ri] );
        w.Key( "empty_reason" );
        const std::string & er = ( ri == 0 ) ? dec.empty_reason_10 : dec.empty_reason_11;
        if ( er.empty() ) w.Null(); else w.String( er.c_str() );
        w.EndObject();
    }
    w.EndObject();

    w.Key( "selected" );
    if ( dec.decision == "OUTLET_AVAILABLE" || ( dec.decision == "NO_SUPPORT_REGION" && dec.has_target ) )
    {
        w.StartObject();
        w.Key( "runner_unum" ); w.Int( dec.selected_runner );
        w.Key( "target" ); writeVec( w, dec.selected_target, dec.has_target );
        w.Key( "candidate_id" ); w.String( dec.selected_candidate_id.c_str() );
        w.Key( "generation_index" ); w.Int( dec.selected_generation_index );
        w.Key( "classification" ); w.String( dec.classification.c_str() );
        if ( ! dec.selection_reason.empty() )
        {
            w.Key( "selection_reason" ); w.String( dec.selection_reason.c_str() );
        }
        w.Key( "utility" ); w.StartObject();
        w.Key( "race_margin" ); writeDouble( w, dec.race_margin );
        w.Key( "clearance" ); writeDouble( w, dec.clearance );
        w.Key( "runner_eta" ); writeDouble( w, dec.runner_eta );
        w.Key( "gain_x" ); writeDouble( w, dec.gain_x );
        w.Key( "onside_margin" ); writeDouble( w, dec.onside_margin );
        w.EndObject();
        w.Key( "defensive_safety" ); w.StartObject();
        w.Key( "pass" ); w.Bool( dec.decision == "OUTLET_AVAILABLE" );
        w.Key( "open_central_corridor" ); w.Bool( dec.open_corridor );
        w.Key( "home_displacement_m" ); writeDouble( w, dec.home_disp );
        w.Key( "recovery_eta_s" ); writeDouble( w, dec.recovery_eta );
        w.Key( "players_ahead_of_ball" ); w.Int( dec.players_ahead );
        if ( ! dec.safety_failed_gates.empty() )
        {
            w.Key( "failed_gates" ); w.StartArray();
            for ( const auto & g : dec.safety_failed_gates ) w.String( g.c_str() );
            w.EndArray();
        }
        w.EndObject();
        w.EndObject();
    }
    else if ( dec.decision == "NO_SUPPORT_REGION" )
    {
        // Always log classification even when no util-pass candidate exists.
        w.StartObject();
        w.Key( "classification" ); w.String( dec.classification.empty() ? "utility_empty" : dec.classification.c_str() );
        w.EndObject();
    }
    else w.Null();

    w.Key( "no_support" );
    if ( dec.decision == "NO_SUPPORT_REGION" )
    {
        w.StartObject();
        w.Key( "outlet_rejection_reasons" ); w.StartObject();
        w.Key( "10" ); w.String( dec.empty_reason_10.c_str() );
        w.Key( "11" ); w.String( dec.empty_reason_11.c_str() );
        w.EndObject();
        w.Key( "carrier_fallback_class" ); w.String( dec.carrier_fallback_class.c_str() );
        w.Key( "fallback_executed" ); w.Bool( false );
        w.EndObject();
    }
    else w.Null();

    w.Key( "purity_markers" ); w.StartObject();
    w.Key( "assignment_created" ); w.Bool( false );
    w.Key( "behavior_applied" ); w.Bool( false );
    w.Key( "commands_mutated" ); w.Bool( false );
    w.Key( "p9_decision_mutated" ); w.Bool( false );
    w.Key( "randomization_consumed" ); w.Bool( false );
    w.EndObject();
    w.EndObject();
    return std::string( buf.GetString() );
}


} // namespace C3HybridShadow
