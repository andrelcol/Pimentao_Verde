#include "game_analysis_u10_second_line_runner_probe.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>
#include <rcsc/player/player_object.h>

#include <algorithm>
#include <cmath>
#include <cstring>

namespace {

constexpr double PLAYER_SPEED = 2.7;
constexpr double MAX_MOVE = 20.0;
constexpr double MARK_SAFE = 5.0;
constexpr double MARK_MARGINAL = 3.5;
constexpr double TRI_SHORT_MIN = 8.0;
constexpr double TRI_SHORT_MAX = 14.0;
constexpr double U10_CARRIER_USEFUL_MIN = 6.0;
constexpr double U10_CARRIER_USEFUL_MAX = 18.0;
constexpr double U10_P9_MAX = 22.0;
constexpr double MIN_BALL_X = 15.0;

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && setting->mGameAnalysis->mEnableU10SecondLineRunnerProbe
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    if ( ! v.isValid() )
    {
        return;
    }
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

const rcsc::AbstractPlayerObject *
teammateObject( const rcsc::WorldModel & wm,
                const int unum )
{
    if ( unum < 1 || unum > 11 )
    {
        return nullptr;
    }
    return wm.ourPlayer( unum );
}

rcsc::Vector2D
teammatePos( const rcsc::WorldModel & wm,
             const int unum )
{
    const rcsc::AbstractPlayerObject * tm = teammateObject( wm, unum );
    if ( ! tm || tm->unum() < 1 )
    {
        return rcsc::Vector2D::INVALIDATED;
    }
    return tm->pos();
}

double
nearestOpponentToPoint( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 )
        {
            continue;
        }
        const double d = opp->pos().dist( point );
        if ( best < 0.0 || d < best )
        {
            best = d;
        }
    }
    return best;
}

int
countTeammatesWithin( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & center,
                      const double radius )
{
    int count = 0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 )
        {
            continue;
        }
        if ( tm->pos().dist( center ) <= radius )
        {
            ++count;
        }
    }
    return count;
}

int
reachCycles( const rcsc::Vector2D & from,
             const rcsc::Vector2D & to )
{
    if ( ! from.isValid() || ! to.isValid() )
    {
        return 999;
    }
    const double d = from.dist( to );
    return std::max( 1, static_cast< int >( std::ceil( d / PLAYER_SPEED ) ) );
}

const char *
bestReachHorizon( const int reach )
{
    if ( reach <= 5 ) return "T-5";
    if ( reach <= 8 ) return "T-8";
    if ( reach <= 10 ) return "T-10";
    if ( reach <= 15 ) return "T-15";
    return "not_reachable";
}

bool
inTriangleBand( const double d )
{
    return d >= TRI_SHORT_MIN && d <= TRI_SHORT_MAX;
}

bool
triangleImproved( const rcsc::Vector2D & carrier,
                    const rcsc::Vector2D & u10_before,
                    const rcsc::Vector2D & u10_after,
                    const rcsc::Vector2D & p9 )
{
    if ( ! carrier.isValid() || ! u10_before.isValid()
         || ! u10_after.isValid() || ! p9.isValid() )
    {
        return false;
    }
    const auto ok = []( const rcsc::Vector2D & c,
                        const rcsc::Vector2D & u10,
                        const rcsc::Vector2D & p ) -> bool
    {
        return inTriangleBand( c.dist( u10 ) )
               && inTriangleBand( c.dist( p ) )
               && inTriangleBand( u10.dist( p ) );
    };
    return ok( carrier, u10_after, p9 ) && ! ok( carrier, u10_before, p9 );
}

bool
isEmergencyOrShoot( const rcsc::WorldModel & wm,
                    const char * selected_action,
                    const ActionChainGraph & graph )
{
    if ( selected_action )
    {
        if ( std::strcmp( selected_action, "clear" ) == 0
             || std::strstr( selected_action, "emergency" ) )
        {
            return true;
        }
    }

    if ( graph.bestChainContainsCategory( CooperativeAction::Shoot ) )
    {
        const double dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
        if ( dist <= 25.0 )
        {
            return true;
        }
    }
    return false;
}

bool
isSterileOrWingContinuation( const rcsc::WorldModel & wm,
                             const char * selected_action,
                             const ActionChainGraph & graph )
{
    if ( ! selected_action || selected_action[0] == '\0' )
    {
        return false;
    }

    if ( std::strcmp( selected_action, "hold" ) == 0 )
    {
        return true;
    }

    if ( ! graph.getAllChain().empty() )
    {
        const CooperativeAction & first = graph.getFirstAction();
        const rcsc::Vector2D target = first.targetPoint();
        const char * lane = target.isValid()
            ? gameAnalysisAttackLaneFromPos( target )
            : gameAnalysisAttackLaneFromPos( wm.self().pos() );

        if ( first.category() == CooperativeAction::Pass )
        {
            if ( target.isValid() && target.x + 1.0 < wm.self().pos().x )
            {
                return true;
            }
            if ( lane && std::strcmp( lane, "wing" ) == 0 )
            {
                return true;
            }
        }
        else if ( first.category() == CooperativeAction::Dribble )
        {
            if ( lane && std::strcmp( lane, "wing" ) == 0 )
            {
                return true;
            }
        }
    }

    if ( std::strstr( selected_action, "hold" )
         || std::strstr( selected_action, "recycle" ) )
    {
        return true;
    }

    const char * self_lane = gameAnalysisAttackLaneFromPos( wm.self().pos() );
    if ( self_lane && std::strcmp( self_lane, "wing" ) == 0 )
    {
        return true;
    }

    (void)graph;
    return false;
}

struct ContextDiag {
    const char * context = "other";
    bool center_recycle = false;
    bool trap_context = false;
    const char * trap_risk_reason = "";
};

ContextDiag
detectContext( const rcsc::WorldModel & wm,
               const int carrier_unum,
               const char * carrier_lane )
{
    ContextDiag ctx;
    const rcsc::Vector2D ball = wm.ball().pos();
    const char * ball_lane = gameAnalysisAttackLaneFromPos( ball );

    const bool wing_carrier = carrier_unum == 7 || carrier_unum == 11;
    const bool p9_carrier = carrier_unum == 9;
    const bool final_third = gameAnalysisIsFinalThird( wm );

    const bool center_lane = carrier_lane
                             && ( std::strcmp( carrier_lane, "center" ) == 0
                                  || std::strcmp( ball_lane, "center" ) == 0 );
    const bool lateral_or_back = ball.x < wm.self().pos().x + 2.0;

    if ( center_lane && lateral_or_back )
    {
        ctx.center_recycle = true;
        ctx.context = "center_recycle_excluded";
        ctx.trap_context = true;
        ctx.trap_risk_reason = "center_recycle";
        return ctx;
    }

    if ( wing_carrier
         && carrier_lane
         && std::strcmp( carrier_lane, "wing" ) == 0 )
    {
        ctx.context = "wing_progression";
    }
    else if ( p9_carrier
              && carrier_lane
              && ( std::strcmp( carrier_lane, "wing" ) == 0
                   || std::strcmp( carrier_lane, "half_space" ) == 0 ) )
    {
        ctx.context = "p9_carrier";
    }
    else if ( final_third )
    {
        ctx.context = "final_third";
    }

    if ( ctx.context == "wing_progression" || ctx.context == "p9_carrier" )
    {
        const double mark = nearestOpponentToPoint( wm, wm.self().pos() );
        if ( mark >= 0.0 && mark < MARK_MARGINAL )
        {
            ctx.trap_context = true;
            ctx.trap_risk_reason = "carrier_marked";
        }
    }

    return ctx;
}

rcsc::Vector2D
slotB2( const rcsc::Vector2D & ball,
        const double side )
{
    return rcsc::Vector2D( ball.x + 2.0, side * 13.0 );
}

rcsc::Vector2D
slotB4( const rcsc::Vector2D & ball,
        const double side )
{
    const double ay = std::max( 4.0, std::fabs( ball.y ) - 4.5 );
    return rcsc::Vector2D( ball.x + 4.5, side * ay );
}

struct PolicyEval {
    const char * policy_name = "";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    int reach = 999;
    double move_distance = -1.0;
    double mark_dist_real = -1.0;
    double nearest_opp_to_target = -1.0;
    double u10_to_p9_after = -1.0;
    double u10_to_carrier_after = -1.0;
    bool inside_option_created = false;
    bool triangle_improved = false;
    bool marked_bad = false;
    bool path_blocked_proxy = false;
    bool passability_proxy = false;
    bool target_in_support_band = false;
    bool target_in_half_space = false;
    const char * risk_class = "not_reachable";
    bool would_log_candidate = false;
    const char * reject_reason = "unknown";
};

void
evaluatePolicy( PolicyEval & out,
                const char * policy_name,
                const rcsc::Vector2D & target,
                const rcsc::Vector2D & u10_pos,
                const rcsc::Vector2D & carrier_pos,
                const rcsc::Vector2D & p9_pos,
                const rcsc::WorldModel & wm,
                const ContextDiag & ctx )
{
    out.policy_name = policy_name;
    out.target = target;
    if ( ! target.isValid() || ! u10_pos.isValid() )
    {
        out.reject_reason = "no_u10_position";
        out.risk_class = "not_reachable";
        return;
    }

    out.move_distance = u10_pos.dist( target );
    out.reach = reachCycles( u10_pos, target );
    out.mark_dist_real = nearestOpponentToPoint( wm, u10_pos );
    out.nearest_opp_to_target = nearestOpponentToPoint( wm, target );

    if ( ctx.center_recycle )
    {
        out.reject_reason = "center_recycle_excluded";
        out.risk_class = "trap_prone";
        return;
    }

    if ( out.move_distance > MAX_MOVE )
    {
        out.reject_reason = "move_too_far";
        out.risk_class = "not_reachable";
        return;
    }

    if ( out.reach > 10 )
    {
        out.reject_reason = "not_reachable_T10_T8";
        out.risk_class = "not_reachable";
        return;
    }

    const char * target_lane = gameAnalysisAttackLaneFromPos( target );
    out.target_in_half_space = target_lane
                               && std::strcmp( target_lane, "half_space" ) == 0;
    out.inside_option_created = target_lane
                                && ( std::strcmp( target_lane, "center" ) == 0
                                     || std::strcmp( target_lane, "half_space" ) == 0 );

    if ( carrier_pos.isValid() )
    {
        out.u10_to_carrier_after = target.dist( carrier_pos );
    }
    if ( p9_pos.isValid() )
    {
        out.u10_to_p9_after = target.dist( p9_pos );
        out.triangle_improved = triangleImproved( carrier_pos, u10_pos, target, p9_pos );
    }

    out.target_in_support_band = out.u10_to_carrier_after >= U10_CARRIER_USEFUL_MIN
                                 && out.u10_to_carrier_after <= U10_CARRIER_USEFUL_MAX;

    if ( out.mark_dist_real >= 0.0 && out.mark_dist_real < MARK_MARGINAL )
    {
        out.marked_bad = true;
    }

    if ( out.nearest_opp_to_target >= 0.0
         && out.nearest_opp_to_target < 2.5
         && target.x > u10_pos.x + 0.5 )
    {
        out.path_blocked_proxy = true;
    }

    out.passability_proxy = out.u10_to_carrier_after > 0.0
                            && out.u10_to_carrier_after <= 18.0
                            && ! out.marked_bad
                            && ! out.path_blocked_proxy;

    if ( out.marked_bad )
    {
        out.risk_class = "unsafe";
        out.reject_reason = "marked_bad";
    }
    else if ( out.path_blocked_proxy )
    {
        out.risk_class = "unsafe";
        out.reject_reason = "path_blocked";
    }
    else if ( ctx.trap_context )
    {
        out.risk_class = "trap_prone";
        out.reject_reason = "trap_context";
    }
    else if ( ! out.inside_option_created )
    {
        out.risk_class = "marginal";
        out.reject_reason = "no_inside_created";
    }
    else if ( out.passability_proxy && out.reach <= 8 )
    {
        out.risk_class = "good";
    }
    else if ( out.passability_proxy )
    {
        out.risk_class = "marginal";
    }
    else
    {
        out.risk_class = "marginal";
    }

    if ( ! out.inside_option_created )
    {
        if ( out.reject_reason == "unknown" || out.reject_reason[0] == '\0' )
        {
            out.reject_reason = "no_inside_created";
        }
        return;
    }

    if ( target_lane && std::strcmp( target_lane, "wing" ) == 0 )
    {
        out.reject_reason = "wrong_lane";
        return;
    }

    if ( p9_pos.isValid() && out.u10_to_p9_after > U10_P9_MAX )
    {
        out.reject_reason = "wrong_lane";
        return;
    }

    if ( out.reach <= 10
         && out.move_distance <= MAX_MOVE
         && out.mark_dist_real >= MARK_MARGINAL
         && ! out.marked_bad
         && ! out.path_blocked_proxy
         && ! ctx.trap_context
         && out.target_in_support_band
         && ( ! p9_pos.isValid() || out.u10_to_p9_after <= U10_P9_MAX ) )
    {
        out.would_log_candidate = true;
        out.reject_reason = "";
    }
}

void
writePolicyEval( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                 const PolicyEval & pe )
{
    writer.StartObject();
    writer.Key( "policy_name" );
    writer.String( pe.policy_name );
    writeVec2( writer, "target", pe.target );
    if ( pe.target.isValid() )
    {
        writer.Key( "target_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( pe.target ) );
    }
    writer.Key( "move_distance" );
    writer.Double( pe.move_distance );
    writer.Key( "reach_T15" );
    writer.Bool( pe.reach <= 15 );
    writer.Key( "reach_T10" );
    writer.Bool( pe.reach <= 10 );
    writer.Key( "reach_T8" );
    writer.Bool( pe.reach <= 8 );
    writer.Key( "reach_T5" );
    writer.Bool( pe.reach <= 5 );
    writer.Key( "reachable_best_horizon" );
    writer.String( bestReachHorizon( pe.reach ) );
    if ( pe.mark_dist_real >= 0.0 )
    {
        writer.Key( "mark_dist_real" );
        writer.Double( pe.mark_dist_real );
    }
    writer.Key( "marked_bad" );
    writer.Bool( pe.marked_bad );
    if ( pe.nearest_opp_to_target >= 0.0 )
    {
        writer.Key( "nearest_opp_to_target" );
        writer.Double( pe.nearest_opp_to_target );
    }
    writer.Key( "path_blocked_proxy" );
    writer.Bool( pe.path_blocked_proxy );
    writer.Key( "passability_proxy" );
    writer.Bool( pe.passability_proxy );
    writer.Key( "receiver_lane_valid" );
    writer.Bool( pe.inside_option_created );
    writer.Key( "inside_option_created" );
    writer.Bool( pe.inside_option_created );
    writer.Key( "triangle_improved" );
    writer.Bool( pe.triangle_improved );
    if ( pe.u10_to_p9_after >= 0.0 )
    {
        writer.Key( "u10_to_p9_after" );
        writer.Double( pe.u10_to_p9_after );
    }
    if ( pe.u10_to_carrier_after >= 0.0 )
    {
        writer.Key( "u10_to_carrier_after" );
        writer.Double( pe.u10_to_carrier_after );
    }
    writer.Key( "target_in_8_14_support_band" );
    writer.Bool( pe.target_in_support_band );
    writer.Key( "target_in_half_space" );
    writer.Bool( pe.target_in_half_space );
    writer.Key( "risk_class" );
    writer.String( pe.risk_class );
    writer.Key( "would_log_candidate" );
    writer.Bool( pe.would_log_candidate );
    writer.Key( "reject_reason" );
    writer.String( pe.reject_reason ? pe.reject_reason : "" );
    writer.EndObject();
}

} // namespace

void
gameAnalysisLogU10SecondLineRunnerProbe(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph )
{
    if ( ! diagReady( wm )
         || wm.gameMode().type() != rcsc::GameMode::PlayOn
         || ! wm.self().isKickable()
         || graph.getAllChain().empty() )
    {
        return;
    }

    const rcsc::Vector2D ball = wm.ball().pos();
    if ( ! ball.isValid() || ball.x < MIN_BALL_X )
    {
        return;
    }

    if ( isEmergencyOrShoot( wm, selected_action, graph ) )
    {
        return;
    }

    if ( ! isSterileOrWingContinuation( wm, selected_action, graph ) )
    {
        return;
    }

    const int carrier_unum = wm.self().unum();
    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const char * carrier_lane = gameAnalysisAttackLaneFromPos( carrier_pos );

    const rcsc::Vector2D u10_pos = teammatePos( wm, 10 );
    const rcsc::Vector2D p9_pos = teammatePos( wm, 9 );
    if ( ! u10_pos.isValid() )
    {
        return;
    }

    const ContextDiag ctx = detectContext( wm, carrier_unum, carrier_lane );
    if ( std::strcmp( ctx.context, "other" ) == 0 && ! ctx.center_recycle )
    {
        return;
    }

    const double side = ( ball.y >= 0.0 ? 1.0 : -1.0 );
    PolicyEval b2;
    PolicyEval b4;
    evaluatePolicy( b2, "B2", slotB2( ball, side ), u10_pos, carrier_pos, p9_pos, wm, ctx );
    evaluatePolicy( b4, "B4", slotB4( ball, side ), u10_pos, carrier_pos, p9_pos, wm, ctx );

    const char * selected_lane = carrier_lane;
    if ( ! graph.getAllChain().empty() )
    {
        const rcsc::Vector2D target = graph.getFirstAction().targetPoint();
        if ( target.isValid() )
        {
            selected_lane = gameAnalysisAttackLaneFromPos( target );
        }
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "u10_second_line_runner_probe" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( carrier_unum );
    writer.Key( "behavior_enabled" );
    writer.Bool( false );
    writer.Key( "probe_enabled" );
    writer.Bool( true );
    writer.Key( "context" );
    writer.String( ctx.context );
    if ( ctx.center_recycle )
    {
        writer.Key( "excluded_policy" );
        writer.String( "B5_center_recycle_high_trap" );
    }
    writer.Key( "selected_action_type" );
    writer.String( selected_action ? selected_action : "" );
    writer.Key( "selected_action_lane" );
    writer.String( selected_lane ? selected_lane : "unknown" );
    if ( graph.bestEvaluation() > -1.0e8 )
    {
        writer.Key( "selected_action_score" );
        writer.Double( graph.bestEvaluation() );
    }
    writer.Key( "ball_x" );
    writer.Double( ball.x );
    writer.Key( "ball_y" );
    writer.Double( ball.y );
    writer.Key( "ball_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( ball ) );
    writer.Key( "carrier_unum" );
    writer.Int( carrier_unum );
    writeVec2( writer, "carrier_pos", carrier_pos );
    writer.Key( "carrier_x" );
    writer.Double( carrier_pos.x );
    writer.Key( "carrier_y" );
    writer.Double( carrier_pos.y );
    writer.Key( "carrier_lane" );
    writer.String( carrier_lane ? carrier_lane : "unknown" );
    if ( p9_pos.isValid() )
    {
        writer.Key( "p9_x" );
        writer.Double( p9_pos.x );
        writer.Key( "p9_y" );
        writer.Double( p9_pos.y );
        writer.Key( "p9_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( p9_pos ) );
    }
    writer.Key( "u10_x" );
    writer.Double( u10_pos.x );
    writer.Key( "u10_y" );
    writer.Double( u10_pos.y );
    writer.Key( "u10_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( u10_pos ) );
    writer.Key( "u10_to_ball" );
    writer.Double( u10_pos.dist( ball ) );
    writer.Key( "u10_to_carrier" );
    writer.Double( u10_pos.dist( carrier_pos ) );
    if ( p9_pos.isValid() )
    {
        writer.Key( "u10_to_p9" );
        writer.Double( u10_pos.dist( p9_pos ) );
    }
    writer.Key( "trap_context" );
    writer.Bool( ctx.trap_context );
    writer.Key( "trap_risk_reason" );
    writer.String( ctx.trap_risk_reason ? ctx.trap_risk_reason : "" );
    writer.Key( "current_support_count_8m" );
    writer.Int( countTeammatesWithin( wm, ball, 8.0 ) );
    writer.Key( "current_support_count_12m" );
    writer.Int( countTeammatesWithin( wm, ball, 12.0 ) );
    writer.Key( "current_support_count_16m" );
    writer.Int( countTeammatesWithin( wm, ball, 16.0 ) );
    writer.Key( "policies" );
    writer.StartArray();
    writePolicyEval( writer, b2 );
    writePolicyEval( writer, b4 );
    writer.EndArray();
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
