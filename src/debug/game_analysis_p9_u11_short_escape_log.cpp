#include "game_analysis_p9_u11_short_escape_log.h"

#include "../move_off/p9_half_space_support.h"
#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <cmath>
#include <cstring>

namespace {

constexpr int kFollowupHorizons[] = { 0, 1, 2, 3, 5, 10 };
constexpr double kPocketReachDist = 3.0;
constexpr double kBallDecay = 0.94;

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" );
    writer.Double( v.x );
    writer.Key( "y" );
    writer.Double( v.y );
    writer.EndObject();
}

const char *
passDirectionClass( const double pass_dx )
{
    if ( pass_dx < -0.5 )
    {
        return "backward";
    }
    if ( pass_dx < 1.0 )
    {
        return "lateral";
    }
    return "forward";
}

bool
ballTowardStep( const rcsc::Vector2D & ball,
                const rcsc::Vector2D & target,
                double speed )
{
    const double dx = target.x - ball.x;
    const double dy = target.y - ball.y;
    const double norm = std::sqrt( dx * dx + dy * dy );
    if ( norm < 1e-6 )
    {
        return false;
    }
    const double prev = norm;
    const double step = std::min( speed, prev );
    const double nx = ball.x + dx / norm * step;
    const double ny = ball.y + dy / norm * step;
    const double after = std::sqrt(
        ( target.x - nx ) * ( target.x - nx ) + ( target.y - ny ) * ( target.y - ny ) );
    return after < prev - 0.05;
}

const char *
rejectReasonForU11( const rcsc::WorldModel & wm,
                    const ActionChainGraph & graph )
{
    const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( 11 );
    if ( ! recv || ! recv->pos().isValid() )
    {
        return "receiver_too_far";
    }
    bool found = false;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass
             && action.targetPlayerUnum() == 11 )
        {
            found = true;
            if ( ! it->pair.action().safeWithNoise() )
            {
                return "opponent_can_intercept";
            }
            return "";
        }
    }
    if ( found )
    {
        return "unknown";
    }
    const double mark = gameAnalysisNearestOpponentDist( wm, recv->pos() );
    if ( mark >= 0.0 && mark < 5.0 )
    {
        return "receiver_marked";
    }
    if ( recv->pos().dist( wm.self().pos() ) > 25.0 )
    {
        return "receiver_too_far";
    }
    if ( recv->pos().x <= wm.self().pos().x - 1.0 )
    {
        return "receiver_position_not_good_enough";
    }
    return "not_considered_by_generator";
}

} // namespace

void
gameAnalysisLogP9U11ShortEscapeChainFollowup( const rcsc::WorldModel & wm,
                                              const ActionChainGraph & graph )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mOffensiveMove
         || ! setting->mOffensiveMove->mUseP9U11ShortEscapeSupport )
    {
        return;
    }
    if ( wm.self().unum() != 9 || ! wm.self().isKickable() )
    {
        return;
    }
    if ( ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    bool active = false;
    int anchor_cycle = 0;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    bool reached = false;
    int cycles_to_reach = -1;
    unsigned logged_horizons = 0;
    int p9_carrier_cycle = -1;
    bool handoff_extended = false;
    GameAnalysisLogger::i().readU11ShortEscapeSharedState( wm,
                                                             active,
                                                             anchor_cycle,
                                                             target,
                                                             reached,
                                                             cycles_to_reach,
                                                             logged_horizons,
                                                             p9_carrier_cycle,
                                                             handoff_extended );
    if ( ! active )
    {
        return;
    }

    const int followup_base = ( handoff_extended && p9_carrier_cycle >= 0 )
        ? p9_carrier_cycle
        : anchor_cycle;
    const int horizon = wm.time().cycle() - followup_base;
    bool log_horizon = false;
    for ( std::size_t i = 0; i < sizeof( kFollowupHorizons ) / sizeof( kFollowupHorizons[0] ); ++i )
    {
        if ( kFollowupHorizons[i] == horizon )
        {
            log_horizon = true;
            break;
        }
    }
    if ( ! log_horizon )
    {
        return;
    }
    if ( logged_horizons & ( 1u << horizon ) )
    {
        return;
    }
    p9U11ShortEscapeMarkFollowupLogged( horizon );
    GameAnalysisLogger::i().updateU11ShortEscapeFollowupHorizons(
        wm, logged_horizons | ( 1u << static_cast< unsigned >( horizon ) ) );

    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const rcsc::Vector2D p9_pos = wm.self().pos();
    const rcsc::AbstractPlayerObject * u11 = wm.ourPlayer( 11 );
    const rcsc::Vector2D u11_pos = u11 ? u11->pos() : rcsc::Vector2D::INVALIDATED;
    const rcsc::Vector2D pass_target = u11_pos.isValid() ? u11_pos : target;

    bool pass_generated = false;
    bool pass_safe = false;
    bool pass_selected = false;
    double pass_score = -1.0e10;
    double selected_score = -1.0e10;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() != CooperativeAction::Pass
             || action.targetPlayerUnum() != 11 )
        {
            continue;
        }
        pass_generated = true;
        pass_score = it->evaluation;
        pass_safe = it->pair.action().safeWithNoise();
        break;
    }
    const CooperativeAction * selected = 0;
    if ( ! graph.getAllChain().empty() )
    {
        selected = &graph.getAllChain().front().action();
    }
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        if ( selected && it->pair.action().index() == selected->index() )
        {
            selected_score = it->evaluation;
            break;
        }
    }
    if ( selected
         && selected->category() == CooperativeAction::Pass
         && selected->targetPlayerUnum() == 11 )
    {
        pass_selected = true;
    }

    const char * reject = pass_generated ? "" : rejectReasonForU11( wm, graph );
    const double target_mark = gameAnalysisNearestOpponentDist( wm, target );
    const bool u11_in_pocket = u11_pos.isValid() && target.isValid()
        && u11_pos.dist( target ) <= kPocketReachDist;
    const bool p9_wing = std::strcmp( gameAnalysisAttackLaneFromPos( p9_pos ), "wing" ) == 0;
    const double p9_dist_goal = gameAnalysisDistToGoal( wm, p9_pos );
    const double u11_dist_to_target = u11_pos.isValid() && target.isValid()
        ? u11_pos.dist( target )
        : -1.0;
    const double u11_mark = u11_pos.isValid()
        ? gameAnalysisNearestOpponentDist( wm, u11_pos )
        : -1.0;

    const double pass_dx = pass_target.x - ball_pos.x;
    const double pass_dy = pass_target.y - ball_pos.y;
    const double pass_dist = pass_target.dist( ball_pos );
    double speed = 1.3;
    double d = 0.0;
    while ( d < pass_dist && speed < 3.5 )
    {
        speed /= kBallDecay;
        d += speed;
    }
    speed = std::min( speed, 3.0 );
    const bool ball_toward_1 = ballTowardStep( ball_pos, pass_target, speed );
    const bool ball_toward_2 = ballTowardStep( pass_target, pass_target, speed * kBallDecay );
    const bool backward = pass_target.x < ball_pos.x - 1e-6
        || pass_target.x < p9_pos.x - 1e-6
        || pass_dx < 0.0;
    const double pass_angle = std::fabs(
        std::atan2( pass_dy, pass_dx ) * 180.0 / M_PI );
    const bool lateral_bad = std::fabs( pass_dy ) > std::fabs( pass_dx ) + 1.0
        && pass_dx < 1.5;
    const double carrier_opp = gameAnalysisNearestOpponentDist( wm, p9_pos );
    const bool carrier_pressure = carrier_opp >= 0.0 && carrier_opp < 5.0;
    const bool physical_gate_passed = ! backward
        && ( ball_toward_1 || ball_toward_2 )
        && pass_angle <= 110.0
        && ! lateral_bad
        && ! carrier_pressure
        && pass_dist < 32.0;

    const double score_gap = ( pass_generated && selected )
        ? ( selected_score - pass_score )
        : -1.0;

    if ( pass_generated && pass_safe
         && setting->mOffensiveMove->mP9U11ShortEscapeReleaseOnReachedAndSafePass
         && u11_in_pocket )
    {
        p9U11ShortEscapeNotifySafePassAvailable();
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_u11_short_escape_chain_followup" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "anchor_cycle" );
    writer.Int( anchor_cycle );
    writer.Key( "followup_base_cycle" );
    writer.Int( followup_base );
    writer.Key( "p9_carrier_cycle" );
    writer.Int( p9_carrier_cycle );
    writer.Key( "handoff_extended" );
    writer.Bool( handoff_extended );
    writer.Key( "horizon" );
    writer.Int( horizon );
    writeVec2( writer, "ball_pos", ball_pos );
    writeVec2( writer, "p9_pos", p9_pos );
    if ( u11_pos.isValid() )
    {
        writeVec2( writer, "u11_pos", u11_pos );
    }
    writeVec2( writer, "target_pos", target );
    writer.Key( "u11_in_pocket" );
    writer.Bool( u11_in_pocket );
    writer.Key( "u11_lane" );
    writer.String( u11_pos.isValid()
                   ? gameAnalysisAttackLaneFromPos( u11_pos )
                   : "unknown" );
    writer.Key( "p9_wing" );
    writer.Bool( p9_wing );
    writer.Key( "p9_kickable" );
    writer.Bool( wm.self().isKickable() );
    writer.Key( "u11_mark_dist" );
    writer.Double( u11_mark );
    writer.Key( "u11_distance_to_target" );
    writer.Double( u11_dist_to_target );
    writer.Key( "target_mark_dist" );
    writer.Double( target_mark );
    writer.Key( "pass_generated" );
    writer.Bool( pass_generated );
    writer.Key( "pass_safe" );
    writer.Bool( pass_safe );
    writer.Key( "pass_selected" );
    writer.Bool( pass_selected );
    writer.Key( "added_to_chain" );
    writer.Bool( pass_generated );
    if ( pass_generated )
    {
        writer.Key( "pass_score" );
        writer.Double( pass_score );
    }
    if ( selected )
    {
        writer.Key( "selected_score" );
        writer.Double( selected_score );
    }
    if ( score_gap >= 0.0 )
    {
        writer.Key( "score_gap" );
        writer.Double( score_gap );
        writer.Key( "would_need_cap5" );
        writer.Bool( score_gap > 5.0 );
        writer.Key( "would_need_cap6" );
        writer.Bool( score_gap > 6.0 );
        writer.Key( "would_need_cap7" );
        writer.Bool( score_gap > 7.0 );
    }
    if ( reject && reject[0] != '\0' )
    {
        writer.Key( "reject_reason" );
        writer.String( reject );
    }
    writer.Key( "pass_dx" );
    writer.Double( pass_dx );
    writer.Key( "pass_dy" );
    writer.Double( pass_dy );
    writer.Key( "pass_direction_class" );
    writer.String( passDirectionClass( pass_dx ) );
    writer.Key( "ball_toward_target_1" );
    writer.Bool( ball_toward_1 );
    writer.Key( "ball_toward_target_2" );
    writer.Bool( ball_toward_2 );
    writer.Key( "physical_gate_passed" );
    writer.Bool( physical_gate_passed );
    writer.Key( "blocked_backward" );
    writer.Bool( backward );
    writer.Key( "blocked_ball_not_toward" );
    writer.Bool( ! ball_toward_1 && ! ball_toward_2 );
    writer.Key( "blocked_carrier_pressure" );
    writer.Bool( carrier_pressure );
    writer.Key( "possession_kept" );
    writer.Bool( wm.self().isKickable() );
    const char * ball_lane = gameAnalysisAttackLaneFromPos( ball_pos );
    writer.Key( "ball_lane" );
    writer.String( ball_lane ? ball_lane : "unknown" );
    writer.Key( "ball_wing" );
    writer.Bool( ball_lane && std::strcmp( ball_lane, "wing" ) == 0 );
    writer.Key( "ball_center_or_half_space" );
    writer.Bool( ball_lane
                 && ( std::strcmp( ball_lane, "center" ) == 0
                      || std::strcmp( ball_lane, "half_space" ) == 0 ) );
    writer.Key( "trap_proxy" );
    writer.Bool( p9_wing && wm.self().isKickable() && horizon >= 3 );
    writer.Key( "stagnant_proxy" );
    writer.Bool( ! u11_in_pocket && u11_dist_to_target > 8.0 );
    writer.Key( "final_third" );
    writer.Bool( p9_dist_goal <= 35.0 );
    writer.Key( "inside30" );
    writer.Bool( p9_dist_goal <= 30.0 );
    writer.Key( "reached_target" );
    writer.Bool( reached );
    writer.Key( "cycles_to_reach" );
    writer.Int( cycles_to_reach );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}
