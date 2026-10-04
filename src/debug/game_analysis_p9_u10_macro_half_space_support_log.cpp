#include "game_analysis_p9_u10_macro_half_space_support_log.h"

#include "../move_off/p9_u10_macro_half_space_support.h"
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

constexpr int kFollowupHorizons[] = { 1, 3, 5, 10 };
constexpr double kPocketReachDist = 3.0;

int S_last_pass_to_p9_cycle = -1;
int S_last_overlap_p9_wing_cycle = -1;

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

bool
p9WingCarrier( const rcsc::WorldModel & wm )
{
    const rcsc::Vector2D p9_pos = wm.self().pos();
    if ( ! p9_pos.isValid() )
    {
        return false;
    }
    const char * lane = gameAnalysisAttackLaneFromPos( p9_pos );
    const double dg = gameAnalysisDistToGoal( wm, p9_pos );
    return std::strcmp( lane, "wing" ) == 0
        && dg > 35.0 && dg <= 60.0 && std::fabs( p9_pos.y ) >= 18.0;
}

void
scanPassToP9( const rcsc::WorldModel & wm,
              const ActionChainGraph & graph )
{
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass
             && action.targetPlayerUnum() == 9 )
        {
            S_last_pass_to_p9_cycle = wm.time().cycle();
            break;
        }
    }
}

void
logOverlapAtP9WingCarrier( const rcsc::WorldModel & wm,
                           const ActionChainGraph & graph )
{
    if ( wm.self().unum() != 9 || ! wm.self().isKickable() )
    {
        return;
    }
    if ( ! p9WingCarrier( wm ) )
    {
        return;
    }
    const int cycle = wm.time().cycle();
    if ( cycle == S_last_overlap_p9_wing_cycle )
    {
        return;
    }
    S_last_overlap_p9_wing_cycle = cycle;

    const rcsc::Vector2D p9_pos = wm.self().pos();
    const rcsc::AbstractPlayerObject * u10 = wm.ourPlayer( 10 );
    const rcsc::Vector2D u10_pos = u10 ? u10->pos() : rcsc::Vector2D::INVALIDATED;
    const P9U10MacroHalfSpacePublicState * st = p9U10MacroHalfSpacePublicState();

    const bool macro_active_15 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 15 );
    const bool macro_active_12 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 12 );
    const bool macro_active_10 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 10 );
    const bool macro_active_8 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 8 );
    const bool macro_active_5 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 5 );
    const bool macro_active_3 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 3 );
    const bool macro_active_1 = p9U10MacroHalfSpaceWasActiveWithin( cycle, 1 );
    const bool macro_near_pass_p9 = S_last_pass_to_p9_cycle >= 0
        && cycle - S_last_pass_to_p9_cycle <= 5
        && p9U10MacroHalfSpaceWasActiveWithin( S_last_pass_to_p9_cycle, 5 );

    rcsc::Vector2D target = st && st->target.isValid()
        ? st->target : rcsc::Vector2D::INVALIDATED;
    const double u10_dist_p9 = u10_pos.isValid() ? u10_pos.dist( p9_pos ) : -1.0;
    const double u10_dist_target = u10_pos.isValid() && target.isValid()
        ? u10_pos.dist( target ) : -1.0;

    const bool carrier_without_assignment = ! macro_active_10;

    int assignment_age = -1;
    const char * stage_at_carrier = "";
    if ( st && st->active && st->anchor_cycle >= 0 )
    {
        assignment_age = cycle - st->anchor_cycle;
    }
    if ( st && st->stage && st->stage[0] != '\0' )
    {
        stage_at_carrier = st->stage;
    }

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

    const double u10_x_rel_p9 = u10_pos.isValid() ? u10_pos.x - p9_pos.x : -1.0;
    const char * u10_lane = u10_pos.isValid()
        ? gameAnalysisAttackLaneFromPos( u10_pos ) : "unknown";
    const double u10_mark = u10_pos.isValid()
        ? gameAnalysisNearestOpponentDist( wm, u10_pos ) : -1.0;
    const char * u10_rel_p9 = "unknown";
    if ( u10_pos.isValid() )
    {
        const double dx = u10_pos.x - p9_pos.x;
        if ( dx > 0.5 )
        {
            u10_rel_p9 = "forward";
        }
        else if ( dx >= -1.0 )
        {
            u10_rel_p9 = "aligned";
        }
        else
        {
            u10_rel_p9 = "backward";
        }
    }

    const bool target_fwd = target.isValid() && p9_pos.isValid()
        && ( target.x >= p9_pos.x - 1.0 );
    const bool target_hs = target.isValid()
        && std::strcmp( gameAnalysisAttackLaneFromPos( target ), "half_space" ) == 0;
    const double p9_target_dist = target.isValid() ? p9_pos.dist( target ) : -1.0;
    const bool target_good = target_fwd && target_hs
        && p9_target_dist >= 8.0 && p9_target_dist <= 16.0;
    const bool body_fwd = std::strcmp( u10_rel_p9, "forward" ) == 0
        || std::strcmp( u10_rel_p9, "aligned" ) == 0;
    const bool body_hs = u10_pos.isValid()
        && std::strcmp( u10_lane, "half_space" ) == 0;
    const bool body_good = body_fwd && body_hs
        && u10_dist_p9 >= 8.0 && u10_dist_p9 <= 15.0
        && ( u10_mark < 0.0 || u10_mark >= 3.0 );

    const char * pass_gen_dir = "none";
    rcsc::Vector2D pass_target = rcsc::Vector2D::INVALIDATED;
    if ( pass_generated )
    {
        for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
                  = graph.firstStepCandidates().begin();
              it != graph.firstStepCandidates().end();
              ++it )
        {
            const CooperativeAction & action = it->pair.action();
            if ( action.category() == CooperativeAction::Pass
                 && action.targetPlayerUnum() == 10 )
            {
                pass_target = action.targetPoint();
                break;
            }
        }
        if ( pass_target.isValid() )
        {
            const double dx = pass_target.x - p9_pos.x;
            if ( dx > 0.5 )
            {
                pass_gen_dir = "forward";
            }
            else if ( dx >= -1.0 )
            {
                pass_gen_dir = "aligned";
            }
            else
            {
                pass_gen_dir = "backward";
            }
        }
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_u10_macro_half_space_support_overlap" );
    writer.Key( "cycle" );
    writer.Int( cycle );
    writeVec2( writer, "p9_pos", p9_pos );
    if ( u10_pos.isValid() )
    {
        writeVec2( writer, "u10_pos", u10_pos );
    }
    if ( target.isValid() )
    {
        writeVec2( writer, "target_pos", target );
    }
    writer.Key( "macro_active_last_15" );
    writer.Bool( macro_active_15 );
    writer.Key( "macro_active_last_12" );
    writer.Bool( macro_active_12 );
    writer.Key( "macro_active_last_10" );
    writer.Bool( macro_active_10 );
    writer.Key( "macro_active_last_8" );
    writer.Bool( macro_active_8 );
    writer.Key( "macro_active_last_5" );
    writer.Bool( macro_active_5 );
    writer.Key( "macro_active_last_3" );
    writer.Bool( macro_active_3 );
    writer.Key( "macro_active_last_1" );
    writer.Bool( macro_active_1 );
    writer.Key( "macro_active_near_pass_to_p9" );
    writer.Bool( macro_near_pass_p9 );
    writer.Key( "u10_dist_to_p9" );
    writer.Double( u10_dist_p9 );
    writer.Key( "u10_gap_to_slot" );
    writer.Double( u10_dist_target );
    writer.Key( "u10_dist_to_target" );
    writer.Double( u10_dist_target );
    writer.Key( "u10_x_relative_to_p9" );
    writer.Double( u10_x_rel_p9 );
    writer.Key( "u10_lane" );
    writer.String( u10_lane );
    writer.Key( "u10_mark_dist" );
    writer.Double( u10_mark );
    writer.Key( "u10_forward_aligned" );
    writer.String( u10_rel_p9 );
    writer.Key( "pass_generated" );
    writer.Bool( pass_generated );
    writer.Key( "pass_safe" );
    writer.Bool( pass_safe );
    writer.Key( "pass_selected" );
    writer.Bool( pass_selected );
    if ( pass_generated )
    {
        writer.Key( "pass_score" );
        writer.Double( pass_score );
        writer.Key( "pass_generated_direction" );
        writer.String( pass_gen_dir );
    }
    writer.Key( "macro_currently_active" );
    writer.Bool( st && st->active );
    writer.Key( "assignment_age_at_carrier" );
    writer.Int( assignment_age );
    if ( stage_at_carrier && stage_at_carrier[0] != '\0' )
    {
        writer.Key( "stage_at_carrier" );
        writer.String( stage_at_carrier );
    }
    writer.Key( "target_good" );
    writer.Bool( target_good );
    writer.Key( "body_good" );
    writer.Bool( body_good );
    writer.Key( "body_pocket_good" );
    writer.Bool( body_good );
    writer.Key( "target_good_body_bad" );
    writer.Bool( target_good && ! body_good );
    writer.Key( "carrier_without_assignment_marker" );
    writer.Bool( carrier_without_assignment );
    if ( st && st->assignment_id > 0 )
    {
        writer.Key( "assignment_id" );
        writer.Int( st->assignment_id );
    }
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisLogP9U10MacroHalfSpaceSupportFollowup( const rcsc::WorldModel & wm,
                                                   const ActionChainGraph & graph )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mOffensiveMove
         || ! setting->mOffensiveMove->mUseP9U10MacroHalfSpaceSupport )
    {
        return;
    }
    if ( ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog
         || ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    scanPassToP9( wm, graph );

    if ( wm.self().unum() == 9 )
    {
        logOverlapAtP9WingCarrier( wm, graph );
    }

    if ( wm.self().unum() != 9 || ! wm.self().isKickable() )
    {
        return;
    }

    const P9U10MacroHalfSpacePublicState * st = p9U10MacroHalfSpacePublicState();
    const bool macro_recent = p9U10MacroHalfSpaceWasActiveWithin(
        wm.time().cycle(), 10 );
    if ( ! st || ( ! st->active && ! macro_recent ) )
    {
        return;
    }

    const int anchor = st && st->active ? st->anchor_cycle : wm.time().cycle();
    const int horizon = wm.time().cycle() - anchor;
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
    if ( st && st->logged_followup_horizons & ( 1u << horizon ) )
    {
        return;
    }
    p9U10MacroHalfSpaceMarkFollowupLogged( horizon );

    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const rcsc::Vector2D p9_pos = wm.self().pos();
    const rcsc::AbstractPlayerObject * u10 = wm.ourPlayer( 10 );
    const rcsc::Vector2D u10_pos = u10 ? u10->pos() : rcsc::Vector2D::INVALIDATED;
    const rcsc::Vector2D target = st && st->target.isValid()
        ? st->target : rcsc::Vector2D::INVALIDATED;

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

    const double anchor_dist = gameAnalysisDistToGoal( wm, p9_pos );
    const char * ball_lane = gameAnalysisAttackLaneFromPos( ball_pos );
    const double nd = gameAnalysisDistToGoal( wm, ball_pos );
    const bool ball_wing = std::strcmp( ball_lane, "wing" ) == 0;
    const bool ball_hs = std::strcmp( ball_lane, "half_space" ) == 0
        || std::strcmp( ball_lane, "center" ) == 0;
    const bool trap = ball_wing && nd > anchor_dist - 1.0 && horizon >= 3;
    const bool stagnant = std::fabs( nd - anchor_dist ) < 1.0;
    const bool inside30 = nd <= 30.0;
    const bool final_third = ball_pos.x >= 35.0;
    const bool p9_still = wm.self().isKickable();
    const bool u10_in_pocket = u10_pos.isValid() && target.isValid()
        && u10_pos.dist( target ) <= kPocketReachDist;
    const double u10_dist_p9 = u10_pos.isValid() ? u10_pos.dist( p9_pos ) : -1.0;
    const double u10_mark = u10_pos.isValid()
        ? gameAnalysisNearestOpponentDist( wm, u10_pos )
        : -1.0;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_u10_macro_half_space_support_followup" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "anchor_cycle" );
    writer.Int( anchor );
    writer.Key( "horizon" );
    writer.Int( horizon );
    writeVec2( writer, "ball_pos", ball_pos );
    writeVec2( writer, "p9_pos", p9_pos );
    if ( u10_pos.isValid() )
    {
        writeVec2( writer, "u10_pos", u10_pos );
    }
    if ( target.isValid() )
    {
        writeVec2( writer, "target_pos", target );
    }
    writer.Key( "u10_in_pocket" );
    writer.Bool( u10_in_pocket );
    writer.Key( "u10_dist_to_p9" );
    writer.Double( u10_dist_p9 );
    writer.Key( "u10_mark_dist" );
    writer.Double( u10_mark );
    writer.Key( "pass_generated" );
    writer.Bool( pass_generated );
    writer.Key( "pass_safe" );
    writer.Bool( pass_safe );
    writer.Key( "pass_selected" );
    writer.Bool( pass_selected );
    if ( pass_generated )
    {
        writer.Key( "pass_score" );
        writer.Double( pass_score );
    }
    writer.Key( "kept" );
    writer.Bool( p9_still );
    writer.Key( "lost" );
    writer.Bool( ! p9_still && ! wm.kickableTeammate() );
    writer.Key( "trap" );
    writer.Bool( trap );
    writer.Key( "stagnant" );
    writer.Bool( stagnant );
    writer.Key( "ball_wing" );
    writer.Bool( ball_wing );
    writer.Key( "ball_half_space_center" );
    writer.Bool( ball_hs );
    writer.Key( "final_third" );
    writer.Bool( final_third );
    writer.Key( "inside30" );
    writer.Bool( inside30 );
    writer.Key( "p9_still_carrier" );
    writer.Bool( p9_still );
    writer.Key( "macro_active_last_10" );
    writer.Bool( p9U10MacroHalfSpaceWasActiveWithin( wm.time().cycle(), 10 ) );
    writer.Key( "macro_active_last_5" );
    writer.Bool( p9U10MacroHalfSpaceWasActiveWithin( wm.time().cycle(), 5 ) );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
