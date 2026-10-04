#include "game_analysis_blocked_wing_inside_dribble_safety_audit.h"

#include "game_analysis_blocked_wing_inside_dribble_selection_trace.h"
#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/simple_pass_checker_diagnostic.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/geom/line_2d.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;
constexpr double MARK_SAFE = 5.0;
constexpr double PATH_OPP_CLOSE = 2.5;
constexpr double TARGET_OPP_CLOSE = 1.0;

struct HorizonSnap {
    int cycle = -1;
    bool recorded = false;
    bool possession_kept = false;
    bool dist_improved = false;
    bool abs_y_improved = false;
    bool left_wing = false;
    bool bucket_35_45 = false;
    bool bucket_30_35 = false;
    bool bucket_17_30 = false;
    bool lost_possession = false;
};

struct MicroVar {
    char label[32];
    rcsc::Vector2D target;
    double delta_abs_y = 0.0;
    double delta_dist = 0.0;
    char lane[16];
    double nearest_opp_target = -1.0;
    double nearest_opp_path = -1.0;
    double danger_eval_proxy = 0.0;
    bool actgen_reach_safe = false;
    bool safe_proxy = false;
};

struct PendingSafety {
    int anchor_cycle = -1;
    double anchor_dist = -1.0;
    double anchor_abs_y = -1.0;
    rcsc::Vector2D self_pos;
    rcsc::Vector2D ball_pos;
    double nearest_opponent_dist = -1.0;
    int dominant_blocker_unum = 0;

    char selected_action[16];
    rcsc::Vector2D selected_target;
    char selected_direction[24];
    double selected_score = 0.0;
    double selected_delta_abs_y = 0.0;
    double selected_delta_dist = 0.0;
    char selected_lane[16];
    bool selected_safe = false;
    double selected_danger_eval = 0.0;
    double selected_nearest_opp_target = -1.0;
    double selected_nearest_opp_path = -1.0;
    char selected_failed_safety_reason[48];

    rcsc::Vector2D inside_target;
    double inside_score = -1.0e10;
    double inside_chain_score = -1.0e10;
    double inside_delta_abs_y = 0.0;
    double inside_delta_dist = 0.0;
    char inside_lane[16];
    bool inside_safe = false;
    double inside_danger_eval = 0.0;
    double inside_nearest_opp_target = -1.0;
    double inside_nearest_opp_path = -1.0;
    int inside_opp_min_dif = -1;
    int inside_opp_minus_ball = -1;
    char inside_failed_safety_reason[48];
    char unsafe_reason[48];
    char inside_vs_selected[48];
    char failed_gates[256];
    MicroVar micro[8];
    int micro_count = 0;
    HorizonSnap horizons[NUM_HORIZONS];
};

std::vector< PendingSafety > s_pending;

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

bool
wingEligible( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9
         || ! wm.self().isKickable()
         || wm.gameMode().type() != rcsc::GameMode::PlayOn )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    if ( dist <= 35.0 || dist > 60.0 )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) == 0;
}

bool
isSafePass( const CooperativeAction & action )
{
    return ( action.category() == CooperativeAction::Pass
             && action.safeWithNoise()
             && action.danger() <= 0
             && action.M_generator_opp_minus_ball_step >= 1 );
}

bool
hasSafeProgressivePassTo1011( const rcsc::WorldModel & wm,
                              const ActionChainGraph & graph )
{
    const double self_x = wm.self().pos().x;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafePass( action ) )
        {
            continue;
        }
        const int recv = action.targetPlayerUnum();
        if ( recv != 10 && recv != 11 )
        {
            continue;
        }
        if ( action.targetPoint().x > self_x + 0.5 )
        {
            return true;
        }
    }
    return false;
}

double
nearestOpponent( const rcsc::WorldModel & wm,
                 const rcsc::Vector2D & point,
                 int * unum_out = 0 )
{
    double best = -1.0;
    int best_u = 0;
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( u );
        if ( ! opp || opp->unum() < 1 )
        {
            continue;
        }
        const double d = opp->pos().dist( point );
        if ( best < 0.0 || d < best )
        {
            best = d;
            best_u = u;
        }
    }
    if ( unum_out )
    {
        *unum_out = best_u;
    }
    return best;
}

bool
isDribbleInside( const rcsc::WorldModel & wm, const CooperativeAction & action )
{
    if ( action.category() != CooperativeAction::Dribble
         || ! action.targetPoint().isValid() )
    {
        return false;
    }
    const rcsc::Vector2D self = wm.self().pos();
    const rcsc::Vector2D t = action.targetPoint();
    return ( t.absY() < self.absY() - 0.5
             && nearestOpponent( wm, t ) >= MARK_SAFE );
}

const char *
categoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Hold:
        return "hold";
    case CooperativeAction::Shoot:
        return "shoot";
    default:
        return "other";
    }
}

const ActionChainFirstStepCandidate *
findBestInside( const rcsc::WorldModel & wm, const ActionChainGraph & graph )
{
    const ActionChainFirstStepCandidate * best = 0;
    double best_score = -1.0e10;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        if ( ! isDribbleInside( wm, it->pair.action() ) )
        {
            continue;
        }
        if ( ! best || it->evaluation > best_score )
        {
            best = &( *it );
            best_score = it->evaluation;
        }
    }
    return best;
}

const char *
dribbleDirection( const rcsc::WorldModel & wm, const rcsc::Vector2D & target )
{
    const rcsc::Vector2D self = wm.self().pos();
    if ( target.x < self.x - 0.5 )
    {
        return "backward";
    }
    if ( target.x > self.x + 0.5 )
    {
        return "toward_goal";
    }
    if ( target.absY() < self.absY() - 0.4 )
    {
        return "toward_center";
    }
    if ( std::fabs( target.y - self.y ) < 0.5 )
    {
        return "line";
    }
    return "mixed";
}

bool
actgenReachSafe( const rcsc::WorldModel & wm, const rcsc::Vector2D & target )
{
    if ( ! target.isValid() )
    {
        return false;
    }
    const rcsc::ServerParam & SP = rcsc::ServerParam::i();
    if ( target.absX() > SP.pitchHalfLength() - 1.0
         || target.absY() > SP.pitchHalfWidth() - 1.0 )
    {
        return false;
    }

    const rcsc::PlayerType * ptype = wm.self().playerTypePtr();
    if ( ! ptype )
    {
        return false;
    }
    const rcsc::Vector2D from
        = wm.ball().pos().isValid() ? wm.ball().pos() : wm.self().pos();
    const double holder_move_dist = from.dist( target );
    const int holder_reach_step
        = 1 + 1
        + ptype->cyclesToReachDistance( holder_move_dist - ptype->kickableArea() * 0.5 );

    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( u );
        if ( ! opp || opp->unum() < 1 )
        {
            continue;
        }
        const double opp_move_dist = opp->pos().dist( target );
        const int o_step
            = 1 + opp->playerTypePtr()->cyclesToReachDistance(
                      opp_move_dist - ptype->kickableArea() );
        if ( o_step <= holder_reach_step )
        {
            return false;
        }
    }
    return true;
}

void
appendGate( char * dest, std::size_t n, const char * gate )
{
    if ( ! dest || n == 0 || ! gate || gate[0] == '\0' )
    {
        return;
    }
    if ( dest[0] != '\0' )
    {
        std::strncat( dest, ",", n - std::strlen( dest ) - 1 );
    }
    std::strncat( dest, gate, n - std::strlen( dest ) - 1 );
}

void
classifyInsideUnsafe( const rcsc::WorldModel & wm,
                      const CooperativeAction & action,
                      const GameAnalysisCandidateScoreBreakdown & bd,
                      double nearest_target,
                      double nearest_path,
                      const rcsc::Vector2D & target,
                      char * reason_out,
                      char * gates_out,
                      std::size_t gates_n )
{
    reason_out[0] = '\0';
    gates_out[0] = '\0';

    if ( ! target.isValid() )
    {
        std::strncpy( reason_out, "target_invalid", 47 );
        appendGate( gates_out, gates_n, "target_invalid" );
        return;
    }

    const rcsc::ServerParam & SP = rcsc::ServerParam::i();
    if ( target.absX() > SP.pitchHalfLength() - 0.5
         || target.absY() > SP.pitchHalfWidth() - 0.5 )
    {
        std::strncpy( reason_out, "target_outside_field", 47 );
        appendGate( gates_out, gates_n, "target_outside_field" );
        return;
    }

    if ( ! actgenReachSafe( wm, target ) )
    {
        std::strncpy( reason_out, "target_not_reachable", 47 );
        appendGate( gates_out, gates_n, "actgen_opponent_reaches_first" );
        return;
    }

    if ( nearest_target >= 0.0 && nearest_target < TARGET_OPP_CLOSE )
    {
        std::strncpy( reason_out, "opponent_too_close_to_target", 47 );
        appendGate( gates_out, gates_n, "opponent_too_close_to_target" );
        return;
    }
    if ( nearest_path >= 0.0 && nearest_path < PATH_OPP_CLOSE )
    {
        std::strncpy( reason_out, "opponent_too_close_to_path", 47 );
        appendGate( gates_out, gates_n, "opponent_too_close_to_path" );
        return;
    }

    if ( action.M_opp_min_dif_cycle >= 0 && action.M_opp_min_dif_cycle <= 0 )
    {
        std::strncpy( reason_out, "tackle_risk", 47 );
        appendGate( gates_out, gates_n, "tackle_risk" );
        return;
    }
    if ( action.M_generator_opp_minus_ball_step >= 0
         && action.M_generator_opp_minus_ball_step < 1 )
    {
        std::strncpy( reason_out, "intercept_or_tackle_risk", 47 );
        appendGate( gates_out, gates_n, "intercept_or_tackle_risk" );
        return;
    }

    if ( action.danger() > 0 )
    {
        std::strncpy( reason_out, "danger_eval_high", 47 );
        appendGate( gates_out, gates_n, "danger_eval_high" );
        return;
    }

    if ( bd.raw_danger_eval > 3.0 )
    {
        appendGate( gates_out, gates_n, "danger_eval_proxy_high" );
    }

    if ( ! action.safeWithNoise() )
    {
        const char * r = action.safeWithNoiseReason();
        if ( r && std::strstr( r, "opponent_close_to_path" ) )
        {
            std::strncpy( reason_out, "opponent_too_close_to_path", 47 );
        }
        else if ( r && std::strstr( r, "opponent_same_cycle" ) )
        {
            std::strncpy( reason_out, "tackle_risk", 47 );
        }
        else if ( r && r[0] != '\0' )
        {
            std::strncpy( reason_out, "collision_risk", 47 );
        }
        else
        {
            std::strncpy( reason_out, "ball_control_risk", 47 );
        }
        appendGate( gates_out, gates_n,
                    ( r && r[0] ) ? r : "safe_with_noise_false" );
        return;
    }

    if ( action.kickCount() > 2 || action.turnCount() > 1 )
    {
        appendGate( gates_out, gates_n, "multi_kick_or_turn" );
        std::strncpy( reason_out, "body_angle_or_turn_risk", 47 );
        return;
    }

    std::strncpy( reason_out, "unknown", 47 );
}

void
classifyInsideVsSelected( PendingSafety & p )
{
    if ( p.inside_safe && ! p.selected_safe )
    {
        std::strncpy( p.inside_vs_selected, "inside_safer", sizeof( p.inside_vs_selected ) - 1 );
        return;
    }
    if ( ! p.inside_safe && p.selected_safe )
    {
        std::strncpy( p.inside_vs_selected, "selected_safer", sizeof( p.inside_vs_selected ) - 1 );
        return;
    }
    if ( ! p.inside_safe && ! p.selected_safe )
    {
        std::strncpy( p.inside_vs_selected, "both_unsafe", sizeof( p.inside_vs_selected ) - 1 );
        return;
    }
    if ( p.inside_delta_abs_y > p.selected_delta_abs_y + 0.3 && ! p.inside_safe )
    {
        std::strncpy( p.inside_vs_selected,
                      "inside_more_central_but_unsafe",
                      sizeof( p.inside_vs_selected ) - 1 );
        return;
    }
    if ( p.selected_safe && std::strcmp( p.selected_lane, "wing" ) == 0 )
    {
        std::strncpy( p.inside_vs_selected,
                      "selected_keeps_wing_but_safer",
                      sizeof( p.inside_vs_selected ) - 1 );
        return;
    }
    std::strncpy( p.inside_vs_selected, "unknown", sizeof( p.inside_vs_selected ) - 1 );
}

void
fillBlocker( const rcsc::WorldModel & wm, PendingSafety & p )
{
    const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( 10 );
    if ( ! recv || recv->unum() != 10 )
    {
        recv = wm.ourPlayer( 11 );
    }
    if ( ! recv || ! recv->pos().isValid() )
    {
        nearestOpponent( wm, wm.self().pos(), &p.dominant_blocker_unum );
        return;
    }

    const rcsc::Vector2D carrier = wm.self().pos();
    const double half_y = ( carrier.y > 0.0 ? 15.0 : -15.0 );
    const rcsc::Vector2D alt_target( carrier.x + 5.0, half_y );
    SimplePassCheckDiag diag;
    simplePassCheckerDiagnose( PredictState( wm ),
                               wm.self(),
                               *recv,
                               alt_target,
                               2.0,
                               diag );
    if ( diag.blocker_opponent_unum_cone > 0 )
    {
        p.dominant_blocker_unum = diag.blocker_opponent_unum_cone;
    }
    else if ( diag.blocker_opponent_unum_intercept > 0 )
    {
        p.dominant_blocker_unum = diag.blocker_opponent_unum_intercept;
    }
    else if ( diag.nearest_opp_to_target_unum > 0 )
    {
        p.dominant_blocker_unum = diag.nearest_opp_to_target_unum;
    }
}

void
fillMicroVar( const rcsc::WorldModel & wm,
              PendingSafety & p,
              const char * label,
              const rcsc::Vector2D & target )
{
    if ( p.micro_count >= 8 || ! target.isValid() )
    {
        return;
    }
    MicroVar & m = p.micro[p.micro_count++];
    std::strncpy( m.label, label, sizeof( m.label ) - 1 );
    m.target = target;
    const rcsc::Vector2D self = wm.self().pos();
    m.delta_abs_y = self.absY() - target.absY();
    m.delta_dist = gameAnalysisDistToGoal( wm, self )
                   - gameAnalysisDistToGoal( wm, target );
    std::strncpy( m.lane,
                  gameAnalysisAttackLaneFromPos( target ),
                  sizeof( m.lane ) - 1 );
    m.nearest_opp_target = nearestOpponent( wm, target );
    m.nearest_opp_path
        = gameAnalysisNearestOpponentDistToSegment( wm, self, target );
    m.danger_eval_proxy = gameAnalysisDangerEvalForTarget( wm, target );
    m.actgen_reach_safe = actgenReachSafe( wm, target );
    m.safe_proxy = m.actgen_reach_safe
                   && m.nearest_opp_target >= TARGET_OPP_CLOSE
                   && m.nearest_opp_path >= PATH_OPP_CLOSE
                   && m.danger_eval_proxy <= 3.0;
}

void
buildMicroVariations( const rcsc::WorldModel & wm, PendingSafety & p )
{
    if ( ! p.inside_target.isValid() )
    {
        return;
    }
    const rcsc::Vector2D self = wm.self().pos();
    const rcsc::Vector2D t = p.inside_target;
    const double sign_y = ( self.y >= 0.0 ? 1.0 : -1.0 );

    fillMicroVar( wm, p, "base", t );

    rcsc::Vector2D c05( t.x, t.absY() - 0.5 * sign_y );
    fillMicroVar( wm, p, "center_minus_0.5m", c05 );

    rcsc::Vector2D c10( t.x, t.absY() - 1.0 * sign_y );
    fillMicroVar( wm, p, "center_minus_1.0m", c10 );

    const rcsc::Vector2D fwd05( t.x + 0.5, t.y );
    const rcsc::Vector2D fwd10( t.x + 1.0, t.y );
    if ( gameAnalysisDistToGoal( wm, fwd05 ) > gameAnalysisDistToGoal( wm, t ) )
    {
        fillMicroVar( wm, p, "forward_plus_0.5m", rcsc::Vector2D( t.x - 0.5, t.y ) );
        fillMicroVar( wm, p, "forward_plus_1.0m", rcsc::Vector2D( t.x - 1.0, t.y ) );
    }
    else
    {
        fillMicroVar( wm, p, "forward_plus_0.5m", fwd05 );
        fillMicroVar( wm, p, "forward_plus_1.0m", fwd10 );
    }

    const double mid_y = self.y + ( t.y - self.y ) * 0.5;
    fillMicroVar( wm, p, "center_step_50pct",
                  rcsc::Vector2D( t.x, mid_y ) );

    fillMicroVar( wm, p, "lateral_center_half",
                  rcsc::Vector2D( t.x, self.y + ( t.y - self.y ) * 0.5 ) );
}

int
ourKickableHolder( const rcsc::WorldModel & wm )
{
    const double kickable = rcsc::ServerParam::i().defaultKickableArea() * 0.95;
    const rcsc::Vector2D ball = wm.ball().pos();
    if ( ! ball.isValid() )
    {
        return 0;
    }
    if ( wm.self().isKickable() )
    {
        return wm.self().unum();
    }
    for ( int u = 1; u <= 11; ++u )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( u );
        if ( tm && tm->unum() == u && ball.dist( tm->pos() ) < kickable )
        {
            return u;
        }
    }
    return 0;
}

void
fillHorizon( const rcsc::WorldModel & wm, PendingSafety & p, HorizonSnap & snap )
{
    snap.recorded = true;
    snap.cycle = wm.time().cycle();
    snap.possession_kept = ( ourKickableHolder( wm ) > 0 );
    snap.lost_possession = ! snap.possession_kept;

    const rcsc::Vector2D ball = wm.ball().pos();
    const double ball_dist = gameAnalysisDistToGoal( wm, ball );
    const double ball_abs_y = std::fabs( ball.y );
    snap.dist_improved = ( ball_dist < p.anchor_dist - 0.5 );
    snap.abs_y_improved = ( ball_abs_y < p.anchor_abs_y - 0.5 );
    snap.left_wing
        = ( std::strcmp( gameAnalysisAttackLaneFromPos( ball ), "wing" ) != 0 );
    snap.bucket_35_45 = ( ball_dist > 35.0 && ball_dist <= 45.0 );
    snap.bucket_30_35 = ( ball_dist > 30.0 && ball_dist <= 35.0 );
    snap.bucket_17_30 = ( ball_dist > 17.0 && ball_dist <= 30.0 );
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & w,
           const char * key,
           const rcsc::Vector2D & v )
{
    w.Key( key );
    w.StartObject();
    w.Key( "x" ); w.Double( v.x );
    w.Key( "y" ); w.Double( v.y );
    w.EndObject();
}

void
writeHorizon( rapidjson::Writer< rapidjson::StringBuffer > & w,
              const char * key,
              const HorizonSnap & h )
{
    w.Key( key );
    w.StartObject();
    w.Key( "cycle" ); w.Int( h.cycle );
    w.Key( "possession_kept" ); w.Bool( h.possession_kept );
    w.Key( "dist_improved" ); w.Bool( h.dist_improved );
    w.Key( "abs_y_improved" ); w.Bool( h.abs_y_improved );
    w.Key( "left_wing" ); w.Bool( h.left_wing );
    w.Key( "bucket_35_45" ); w.Bool( h.bucket_35_45 );
    w.Key( "bucket_30_35" ); w.Bool( h.bucket_30_35 );
    w.Key( "bucket_17_30" ); w.Bool( h.bucket_17_30 );
    w.Key( "lost_possession" ); w.Bool( h.lost_possession );
    w.EndObject();
}

void
writeMicro( rapidjson::Writer< rapidjson::StringBuffer > & w,
            const MicroVar & m )
{
    w.StartObject();
    w.Key( "label" ); w.String( m.label );
    if ( m.target.isValid() )
    {
        writeVec2( w, "target", m.target );
    }
    w.Key( "delta_abs_y" ); w.Double( m.delta_abs_y );
    w.Key( "delta_dist" ); w.Double( m.delta_dist );
    w.Key( "target_lane" ); w.String( m.lane );
    w.Key( "nearest_opponent_to_target" ); w.Double( m.nearest_opp_target );
    w.Key( "nearest_opponent_to_path" ); w.Double( m.nearest_opp_path );
    w.Key( "danger_eval_proxy" ); w.Double( m.danger_eval_proxy );
    w.Key( "actgen_reach_safe" ); w.Bool( m.actgen_reach_safe );
    w.Key( "safe_proxy" ); w.Bool( m.safe_proxy );
    w.Key( "would_be_safe" ); w.Bool( m.safe_proxy );
    w.EndObject();
}

void
flushPending( const rcsc::WorldModel & wm, PendingSafety & p )
{
    classifyInsideVsSelected( p );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );
    w.StartObject();
    w.Key( "type" ); w.String( "blocked_wing_inside_dribble_safety_audit" );
    w.Key( "cycle" ); w.Int( p.anchor_cycle );
    w.Key( "unum" ); w.Int( 9 );

    writeVec2( w, "self_pos", p.self_pos );
    writeVec2( w, "ball_pos", p.ball_pos );
    w.Key( "dist_to_goal" ); w.Double( p.anchor_dist );
    w.Key( "abs_y" ); w.Double( p.anchor_abs_y );
    w.Key( "nearest_opponent_dist" ); w.Double( p.nearest_opponent_dist );
    w.Key( "dominant_blocker_unum" ); w.Int( p.dominant_blocker_unum );

    w.Key( "selected_action" ); w.String( p.selected_action );
    if ( p.selected_target.isValid() )
    {
        writeVec2( w, "selected_target", p.selected_target );
    }
    w.Key( "selected_direction" ); w.String( p.selected_direction );
    w.Key( "selected_score" ); w.Double( p.selected_score );
    w.Key( "selected_delta_abs_y" ); w.Double( p.selected_delta_abs_y );
    w.Key( "selected_delta_dist_to_goal" ); w.Double( p.selected_delta_dist );
    w.Key( "selected_lane" ); w.String( p.selected_lane );
    w.Key( "selected_safe" ); w.Bool( p.selected_safe );
    w.Key( "selected_danger_eval" ); w.Double( p.selected_danger_eval );
    w.Key( "selected_nearest_opponent_dist" ); w.Double( p.selected_nearest_opp_target );
    w.Key( "selected_target_nearest_opponent" ); w.Double( p.selected_nearest_opp_target );
    w.Key( "selected_path_nearest_opponent" ); w.Double( p.selected_nearest_opp_path );
    w.Key( "selected_failed_safety_reason" ); w.String( p.selected_failed_safety_reason );

    if ( p.inside_target.isValid() )
    {
        writeVec2( w, "inside_target", p.inside_target );
    }
    w.Key( "inside_score" ); w.Double( p.inside_score );
    w.Key( "inside_chain_score" ); w.Double( p.inside_chain_score );
    w.Key( "inside_delta_abs_y" ); w.Double( p.inside_delta_abs_y );
    w.Key( "inside_delta_dist_to_goal" ); w.Double( p.inside_delta_dist );
    w.Key( "inside_target_lane" ); w.String( p.inside_lane );
    w.Key( "inside_safe" ); w.Bool( p.inside_safe );
    w.Key( "inside_danger_eval" ); w.Double( p.inside_danger_eval );
    w.Key( "inside_nearest_opponent_dist" ); w.Double( p.inside_nearest_opp_target );
    w.Key( "inside_target_nearest_opponent" ); w.Double( p.inside_nearest_opp_target );
    w.Key( "inside_path_nearest_opponent" ); w.Double( p.inside_nearest_opp_path );
    w.Key( "inside_intercept_or_tackle_risk" );
    w.Bool( p.inside_opp_minus_ball >= 0 && p.inside_opp_minus_ball < 1 );
    w.Key( "inside_opp_min_dif_cycle" ); w.Int( p.inside_opp_min_dif );
    w.Key( "inside_failed_safety_reason" ); w.String( p.inside_failed_safety_reason );
    w.Key( "inside_failed_gates" ); w.String( p.failed_gates );
    w.Key( "unsafe_reason" ); w.String( p.unsafe_reason );
    w.Key( "inside_vs_selected" ); w.String( p.inside_vs_selected );

    w.Key( "micro_variations" );
    w.StartArray();
    for ( int i = 0; i < p.micro_count; ++i )
    {
        writeMicro( w, p.micro[i] );
    }
    w.EndArray();

    writeHorizon( w, "after_1", p.horizons[0] );
    writeHorizon( w, "after_3", p.horizons[1] );
    writeHorizon( w, "after_5", p.horizons[2] );
    writeHorizon( w, "after_10", p.horizons[3] );

    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisRegisterBlockedWingInsideDribbleSafetyAudit(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph )
{
    (void)selected_action;

    if ( ! wingEligible( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }
    if ( hasSafeProgressivePassTo1011( wm, graph ) )
    {
        return;
    }

    const ActionChainFirstStepCandidate * inside_row = findBestInside( wm, graph );
    if ( ! inside_row )
    {
        return;
    }

    for ( std::vector< PendingSafety >::const_iterator it = s_pending.begin();
          it != s_pending.end();
          ++it )
    {
        if ( it->anchor_cycle == wm.time().cycle() )
        {
            return;
        }
    }

    const CooperativeAction & inside_action = inside_row->pair.action();
    const CooperativeAction & final_first = graph.getFirstAction();
    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       final_first );
    const bool danger_enabled = graph.dangerEvaluationEnabled();

    GameAnalysisCandidateScoreBreakdown inside_bd
        = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                    inside_row->pair,
                                                    danger_enabled );
    GameAnalysisCandidateScoreBreakdown selected_bd;
    if ( selected_row )
    {
        selected_bd = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                                selected_row->pair,
                                                                danger_enabled );
    }

    PendingSafety p;
    p.anchor_cycle = wm.time().cycle();
    p.self_pos = wm.self().pos();
    p.ball_pos = wm.ball().pos();
    p.anchor_dist = gameAnalysisDistToGoal( wm, p.self_pos );
    p.anchor_abs_y = p.self_pos.absY();
    p.nearest_opponent_dist = nearestOpponent( wm, p.self_pos );

    fillBlocker( wm, p );

    std::strncpy( p.selected_action,
                  categoryString( final_first.category() ),
                  sizeof( p.selected_action ) - 1 );
    p.selected_target = final_first.targetPoint();
    std::strncpy( p.selected_direction,
                  dribbleDirection( wm, p.selected_target ),
                  sizeof( p.selected_direction ) - 1 );
    p.selected_score = ( selected_row ? selected_row->evaluation
                        : graph.bestEvaluation() );
    if ( p.selected_target.isValid() )
    {
        p.selected_delta_abs_y = p.self_pos.absY() - p.selected_target.absY();
        p.selected_delta_dist = p.anchor_dist
                                - gameAnalysisDistToGoal( wm, p.selected_target );
        std::strncpy( p.selected_lane,
                      gameAnalysisAttackLaneFromPos( p.selected_target ),
                      sizeof( p.selected_lane ) - 1 );
        p.selected_nearest_opp_target = nearestOpponent( wm, p.selected_target );
        p.selected_nearest_opp_path
            = gameAnalysisNearestOpponentDistToSegment( wm,
                                                        p.self_pos,
                                                        p.selected_target );
    }
    p.selected_safe = final_first.safeWithNoise() && final_first.danger() <= 0;
    p.selected_danger_eval = selected_bd.raw_danger_eval;
    if ( ! p.selected_safe )
    {
        classifyInsideUnsafe( wm,
                              final_first,
                              selected_bd,
                              p.selected_nearest_opp_target,
                              p.selected_nearest_opp_path,
                              p.selected_target,
                              p.selected_failed_safety_reason,
                              p.failed_gates,
                              sizeof( p.failed_gates ) );
    }

    p.inside_target = inside_action.targetPoint();
    p.inside_score = inside_row->evaluation;
    gameAnalysisBlockedWingInsideBestChainScore( &p.inside_chain_score );
    if ( p.inside_chain_score < -1e8 )
    {
        p.inside_chain_score = p.inside_score;
    }
    if ( p.inside_target.isValid() )
    {
        p.inside_delta_abs_y = p.self_pos.absY() - p.inside_target.absY();
        p.inside_delta_dist = p.anchor_dist
                              - gameAnalysisDistToGoal( wm, p.inside_target );
        std::strncpy( p.inside_lane,
                      gameAnalysisAttackLaneFromPos( p.inside_target ),
                      sizeof( p.inside_lane ) - 1 );
        p.inside_nearest_opp_target = nearestOpponent( wm, p.inside_target );
        p.inside_nearest_opp_path
            = gameAnalysisNearestOpponentDistToSegment( wm,
                                                        p.self_pos,
                                                        p.inside_target );
    }
    p.inside_opp_min_dif = inside_action.M_opp_min_dif_cycle;
    p.inside_opp_minus_ball = inside_action.M_generator_opp_minus_ball_step;
    p.inside_safe = inside_action.safeWithNoise() && inside_action.danger() <= 0;
    p.inside_danger_eval = inside_bd.raw_danger_eval;

    if ( ! p.inside_safe )
    {
        classifyInsideUnsafe( wm,
                              inside_action,
                              inside_bd,
                              p.inside_nearest_opp_target,
                              p.inside_nearest_opp_path,
                              p.inside_target,
                              p.unsafe_reason,
                              p.failed_gates,
                              sizeof( p.failed_gates ) );
        std::strncpy( p.inside_failed_safety_reason,
                      p.unsafe_reason,
                      sizeof( p.inside_failed_safety_reason ) - 1 );
    }

    buildMicroVariations( wm, p );

    s_pending.push_back( p );
    if ( s_pending.size() > 24 )
    {
        flushPending( wm, s_pending.front() );
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessBlockedWingInsideDribbleSafetyAuditFollowup( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9 || ! diagReady( wm ) )
    {
        return;
    }

    const int cycle = wm.time().cycle();
    std::vector< PendingSafety >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        if ( cycle <= it->anchor_cycle )
        {
            ++it;
            continue;
        }

        bool all_done = true;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! it->horizons[i].recorded
                 && cycle >= it->anchor_cycle + HORIZONS[i] )
            {
                fillHorizon( wm, *it, it->horizons[i] );
            }
            if ( ! it->horizons[i].recorded )
            {
                all_done = false;
            }
        }

        const bool timeout = ( cycle > it->anchor_cycle + 12 );
        const bool early_loss
            = ( it->horizons[0].recorded && it->horizons[0].lost_possession );

        if ( all_done || timeout || early_loss )
        {
            flushPending( wm, *it );
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
