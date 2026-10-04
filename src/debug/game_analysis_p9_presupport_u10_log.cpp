#include "game_analysis_p9_presupport_u10_log.h"

#include "../move_off/p9_half_space_support.h"
#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <cmath>
#include <cstring>

namespace {

constexpr int kFollowupHorizons[] = { 0, 1, 2, 3, 5, 8 };
constexpr double kPocketReachDist = 3.0;

bool
isCentralOrHalfSpaceLane( const char * lane )
{
    return std::strcmp( lane, "center" ) == 0
        || std::strcmp( lane, "half_space" ) == 0;
}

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
rejectReasonForU10( const rcsc::WorldModel & wm,
                    const ActionChainGraph & graph )
{
    const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( 10 );
    if ( ! recv || ! recv->pos().isValid() )
    {
        return "receiver_too_far";
    }
    if ( recv->pos().x <= wm.self().pos().x - 1.0 )
    {
        return "not_considered_by_generator";
    }
    bool found = false;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass
             && action.targetPlayerUnum() == 10 )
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
    if ( ! isCentralOrHalfSpaceLane( gameAnalysisAttackLaneFromPos( recv->pos() ) ) )
    {
        return "not_considered_by_generator";
    }
    return "not_considered_by_generator";
}

} // namespace

void
gameAnalysisLogP9PreSupportU10ChainFollowup( const rcsc::WorldModel & wm,
                                           const ActionChainGraph & graph )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mOffensiveMove
         || ! setting->mOffensiveMove->mUseP9HalfSpaceSupportPreSupportU10 )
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
    GameAnalysisLogger::i().readPreSupportU10SharedState( wm,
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

    P9PreSupportU10PublicState st;
    st.active = active;
    st.anchor_cycle = anchor_cycle;
    st.target = target;
    st.reached = reached;
    st.cycles_to_reach = cycles_to_reach;
    st.logged_followup_horizons = logged_horizons;
    st.p9_carrier_cycle = p9_carrier_cycle;
    st.handoff_extended = handoff_extended;
    const P9PreSupportU10PublicState * st_ptr = &st;

    const int followup_base = ( st_ptr->handoff_extended && st_ptr->p9_carrier_cycle >= 0 )
        ? st_ptr->p9_carrier_cycle
        : st_ptr->anchor_cycle;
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
    if ( st_ptr->logged_followup_horizons & ( 1u << horizon ) )
    {
        return;
    }
    p9PreSupportU10MarkFollowupLogged( horizon );
    GameAnalysisLogger::i().updatePreSupportU10FollowupHorizons(
        wm,
        st_ptr->logged_followup_horizons | ( 1u << static_cast< unsigned >( horizon ) ) );

    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const rcsc::Vector2D p9_pos = wm.self().pos();
    const rcsc::AbstractPlayerObject * u10 = wm.ourPlayer( 10 );
    const rcsc::Vector2D u10_pos = u10 ? u10->pos() : rcsc::Vector2D::INVALIDATED;
    const rcsc::Vector2D pocket_target = st_ptr->target;

    bool pass_generated = false;
    bool pass_safe = false;
    bool pass_selected = false;
    double pass_score = -1.0e10;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() != CooperativeAction::Pass
             || action.targetPlayerUnum() != 10 )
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
    if ( selected
         && selected->category() == CooperativeAction::Pass
         && selected->targetPlayerUnum() == 10 )
    {
        pass_selected = true;
    }

    const char * reject = pass_generated ? "" : rejectReasonForU10( wm, graph );
    const double target_mark = gameAnalysisNearestOpponentDist( wm, pocket_target );
    const bool u10_in_pocket = u10_pos.isValid() && pocket_target.isValid()
        && u10_pos.dist( pocket_target ) <= kPocketReachDist;
    const bool p9_wing = std::strcmp( gameAnalysisAttackLaneFromPos( p9_pos ), "wing" ) == 0;
    const double p9_dist_goal = gameAnalysisDistToGoal( wm, p9_pos );

    const double u10_dist_to_target = u10_pos.isValid() && pocket_target.isValid()
        ? u10_pos.dist( pocket_target )
        : -1.0;
    const double u10_mark = u10_pos.isValid()
        ? gameAnalysisNearestOpponentDist( wm, u10_pos )
        : -1.0;
    const double ball_dist_goal = gameAnalysisDistToGoal( wm, ball_pos );

    if ( pass_generated && pass_safe
         && setting->mOffensiveMove->mP9HalfSpaceSupportReleaseOnReachedAndSafePass
         && u10_in_pocket )
    {
        p9PreSupportU10NotifySafePassAvailable();
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_presupport_u10_chain_followup" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "anchor_cycle" );
    writer.Int( st_ptr->anchor_cycle );
    writer.Key( "followup_base_cycle" );
    writer.Int( followup_base );
    writer.Key( "p9_carrier_cycle" );
    writer.Int( st_ptr->p9_carrier_cycle );
    writer.Key( "handoff_extended" );
    writer.Bool( st_ptr->handoff_extended );
    writer.Key( "horizon" );
    writer.Int( horizon );
    writer.Key( "horizon_from_p9_carrier" );
    writer.Bool( st_ptr->handoff_extended && st_ptr->p9_carrier_cycle >= 0 );
    writeVec2( writer, "ball_pos", ball_pos );
    writeVec2( writer, "p9_pos", p9_pos );
    if ( u10_pos.isValid() )
    {
        writeVec2( writer, "u10_pos", u10_pos );
    }
    writeVec2( writer, "target_pos", pocket_target );
    writer.Key( "u10_in_pocket" );
    writer.Bool( u10_in_pocket );
    writer.Key( "p9_wing" );
    writer.Bool( p9_wing );
    writer.Key( "p9_kickable" );
    writer.Bool( wm.self().isKickable() );
    writer.Key( "p9_dist_to_goal" );
    writer.Double( p9_dist_goal );
    writer.Key( "target_mark_dist" );
    writer.Double( target_mark );
    writer.Key( "u10_distance_to_target" );
    writer.Double( u10_dist_to_target );
    writer.Key( "u10_mark_dist" );
    writer.Double( u10_mark );
    writer.Key( "final_third" );
    writer.Bool( p9_dist_goal <= 35.0 );
    writer.Key( "inside30" );
    writer.Bool( p9_dist_goal <= 30.0 );
    writer.Key( "stagnant_proxy" );
    writer.Bool( ! u10_in_pocket && u10_dist_to_target > 8.0 );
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
    if ( reject && reject[0] != '\0' )
    {
        writer.Key( "reject_reason" );
        writer.String( reject );
    }
    const char * ball_lane = gameAnalysisAttackLaneFromPos( ball_pos );
    writer.Key( "ball_lane" );
    writer.String( ball_lane ? ball_lane : "unknown" );
    writer.Key( "ball_center_or_half_space" );
    writer.Bool( isCentralOrHalfSpaceLane( ball_lane ) );
    writer.Key( "p9_trap_proxy" );
    writer.Bool( p9_wing && wm.self().isKickable() );
    if ( selected )
    {
        writer.Key( "p9_selected_action" );
        switch ( selected->category() )
        {
        case CooperativeAction::Pass:
            writer.String( "pass" );
            break;
        case CooperativeAction::Dribble:
            writer.String( "dribble" );
            break;
        case CooperativeAction::Hold:
            writer.String( "hold" );
            break;
        case CooperativeAction::Shoot:
            writer.String( "shoot" );
            break;
        default:
            writer.String( "other" );
            break;
        }
    }
    writer.Key( "reached_target" );
    writer.Bool( st_ptr->reached );
    writer.Key( "cycles_to_reach" );
    writer.Int( st_ptr->cycles_to_reach );
    writer.Key( "possession_kept" );
    writer.Bool( wm.self().isKickable() );
    writer.EndObject();

    GameAnalysisLogger::i().appendSupportAnalysisLine( wm, buffer.GetString() );
}
