// -*-c++-*-

/*
 *Copyright:

 Copyright (C) Hiroki SHIMORA, Hidehisa AKIYAMA

 This code is free software; you can redistribute it and/or
 modify it under the terms of the GNU Lesser General Public
 License as published by the Free Software Foundation; either
 version 2.1 of the License, or (at your option) any later version.

 This library is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 Lesser General Public License for more details.

 You should have received a copy of the GNU Lesser General Public
 License along with this library; if not, write to the Free Software
 Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  USA

 *EndCopyright:
 */

/////////////////////////////////////////////////////////////////////

#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "bhv_chain_action.h"

#include "action_chain_holder.h"
#include "action_chain_graph.h"
#include "action_state_pair.h"
#include "field_analyzer.h"
#include "../data_extractor/offensive_data_extractor.h"
#include "../neck/neck_decision.h"
#include "bhv_pass_kick_find_receiver.h"
#include "bhv_normal_dribble.h"
#include "bhv_improved_dribble.h"
#include "blocked_wing_inside_dribble_preference.h"
#include "body_force_shoot.h"

#include <cstring>

#include "neck_turn_to_receiver.h"

#include "basic_actions/bhv_scan_field.h"
#include "basic_actions/body_clear_ball.h"
#include "basic_actions/body_go_to_point.h"
#include "basic_actions/body_hold_ball.h"
#include "basic_actions/body_turn_to_point.h"
#include "basic_actions/neck_scan_field.h"
#include "basic_actions/neck_turn_to_goalie_or_scan.h"
#include "basic_actions/body_stop_ball.h"

#include "basic_actions/kick_table.h"

#include <rcsc/player/intercept_table.h>
#include <rcsc/player/soccer_intention.h>
#include <rcsc/player/player_agent.h>
#include <rcsc/common/server_param.h>
#include <rcsc/common/logger.h>
#include "../bhv_basic_move.h"
#include "../strategy.h"
#include "debug/p9_pressure_relief_touch_k0.h"
#include "../debug/game_analysis_decision_log.h"
#include "../debug/game_analysis_chain_shoot_trace.h"
#include "../debug/game_analysis_chain_shoot_plan_followup.h"
#include "../debug/game_analysis_wing_progression_pass_support.h"
#include "../debug/game_analysis_wing_progression_choice_score.h"
#include "../debug/game_analysis_wing_support_pass_rescore_dryrun.h"
#include "../debug/game_analysis_p9_to_u10_escape_chain_score_audit.h"
#include "../debug/game_analysis_wing_dribble_vs_support_pass_score.h"
#include "../debug/game_analysis_wing_support_pass_target_audit.h"
#include "../debug/game_analysis_wing_support_pass_target_reject_audit.h"
#include "../debug/game_analysis_wing_support_pass_lane_blocker_audit.h"
#include "../debug/game_analysis_p9_presupport_u10_log.h"
#include "../debug/game_analysis_p9_u10_macro_half_space_support_log.h"
#include "../debug/game_analysis_p9_half_space_receive_pocket_log.h"
#include "../debug/game_analysis_p9_u11_short_escape_log.h"
#include "../debug/game_analysis_wing_blocked_corridor_exit_audit.h"
#include "../debug/game_analysis_wing_blocked_corridor_exit_choice_score.h"
#include "../debug/game_analysis_pre_trap_pass_to_9_decision_audit.h"
#include "../debug/game_analysis_blocked_wing_inside_dribble_selection_trace.h"
#include "../debug/game_analysis_blocked_wing_progressive_open_audit.h"
#include "../debug/game_analysis_blocked_wing_inside_dribble_safety_audit.h"
#include "../debug/game_analysis_center_inside_selection_preference_probe.h"
#include "../debug/game_analysis_u10_second_line_runner_probe.h"
#include "../debug/game_analysis_finalists_attack_inspired_probe.h"
#include "../debug/game_analysis_p9_pass_vs_dribble_pareto_shadow.h"
#include "../debug/game_analysis_chain_candidate_breakdown.h"
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_logger.h"
#include "../debug/game_analysis_trainer_context.h"
#include "../setting.h"
#include "shoot_generator.h"

#include <algorithm>
#include <cmath>
#include <map>
#include <string>
#include <vector>

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

using namespace rcsc;

namespace {

struct FinalApproachCutInRecord {
    int cycle = -1;
    int unum = -1;
    bool had_after1 = false;
    bool had_after3 = false;
    bool lost_within10 = false;
    int courses_before = 0;
    double open_angle_before = 0.0;
    double dist_before = 0.0;
    double abs_y_before = 0.0;
    Vector2D target = Vector2D::INVALIDATED;
    const char * original_action = "";
    Vector2D original_target = Vector2D::INVALIDATED;
};

struct FinalApproachCutInEval {
    bool gate_unum9 = false;
    bool gate_kickable = false;
    bool gate_play_on = false;
    bool gate_final_third = false;
    bool gate_dist_min = false;
    bool gate_dist_max = false;
    bool gate_lane_wing = false;
    bool gate_abs_y_min = false;
    bool gate_abs_y_max = false;
    bool gate_no_courses = false;
    bool gate_selected_not_shoot = false;
    bool gate_nearest_opp_ok = false;
    bool gate_target_improves_dist = false;
    bool gate_target_improves_abs_y = false;
    bool would_apply_a = false;
    bool would_apply_b = false;
    bool would_apply_c = false;
    bool would_apply_d = false;
    bool would_apply = false;
    bool dry_run = false;
    bool carrier_still_same = true;
    int target_points_tested = -1;
    int courses_pushed = 0;
    double open_angle = 0.0;
    double self_dist = 0.0;
    double ball_dist = 0.0;
    double nearest_opp_dist = 999.0;
    std::vector< std::string > failed_gates;
};

std::map< int, FinalApproachCutInRecord > s_cutin_records;
std::map< int, bool > s_prev_kickable;
std::map< int, int > s_possession_id;
std::map< int, int > s_cutin_applied_possession;

bool
cutinLogReady( const WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

double
computeOpenAngle( const WorldModel & wm )
{
    AbstractPlayerObject::Cont opponents;
    const PlayerObject::Cont & opps = wm.opponentsFromSelf();
    opponents.reserve( opps.size() );
    for ( PlayerObject::Cont::const_iterator it = opps.begin(); it != opps.end(); ++it )
    {
        if ( *it && ( *it )->posCount() <= 10 )
        {
            opponents.push_back( *it );
        }
    }
    return FieldAnalyzer::can_shoot_from( true,
                                          wm.self().pos(),
                                          opponents,
                                          10 );
}

void
logFinalApproachCutIn( const WorldModel & wm,
                       const bool enabled,
                       const bool applied,
                       const char * skip_reason,
                       const char * selected_action_original,
                       const Vector2D * selected_target_original,
                       const int courses_before,
                       const double open_angle_before,
                       const double nearest_opp_dist,
                       const Vector2D * cutin_target,
                       const bool executed_dribble,
                       const FinalApproachCutInRecord * rec = 0 )
{
    if ( ! cutinLogReady( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "final_approach_cut_in_dribble" );
    writer.Key( "hook_seen" );
    writer.Bool( true );
    writer.Key( "enabled" );
    writer.Bool( enabled );
    writer.Key( "applied" );
    writer.Bool( applied );
    if ( skip_reason && skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( skip_reason );
    }
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "self_pos" );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( wm.self().pos().x );
    writer.Key( "y" ); writer.Double( wm.self().pos().y );
    writer.EndObject();
    writer.Key( "ball_pos" );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( wm.ball().pos().x );
    writer.Key( "y" ); writer.Double( wm.ball().pos().y );
    writer.EndObject();
    writer.Key( "self_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, wm.self().pos() ) );
    writer.Key( "abs_y" );
    writer.Double( wm.self().pos().absY() );
    writer.Key( "lane" );
    writer.String( gameAnalysisAttackLaneFromPos( wm.self().pos() ) );
    writer.Key( "selected_action_original" );
    writer.String( selected_action_original ? selected_action_original : "" );
    if ( selected_target_original && selected_target_original->isValid() )
    {
        writer.Key( "selected_target_original" );
        writer.StartObject();
        writer.Key( "x" ); writer.Double( selected_target_original->x );
        writer.Key( "y" ); writer.Double( selected_target_original->y );
        writer.EndObject();
    }
    writer.Key( "courses_pushed_before" );
    writer.Int( courses_before );
    writer.Key( "open_angle_before" );
    writer.Double( open_angle_before );
    writer.Key( "nearest_opponent_dist" );
    writer.Double( nearest_opp_dist );
    if ( cutin_target && cutin_target->isValid() )
    {
        writer.Key( "cutin_target" );
        writer.StartObject();
        writer.Key( "x" ); writer.Double( cutin_target->x );
        writer.Key( "y" ); writer.Double( cutin_target->y );
        writer.EndObject();
        writer.Key( "cutin_delta_x" );
        writer.Double( cutin_target->x - wm.self().pos().x );
        writer.Key( "cutin_delta_y" );
        writer.Double( cutin_target->y - wm.self().pos().y );
        writer.Key( "target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, *cutin_target ) );
        writer.Key( "target_abs_y" );
        writer.Double( cutin_target->absY() );
        writer.Key( "expected_dist_improvement" );
        writer.Double( gameAnalysisDistToGoal( wm, wm.self().pos() )
                       - gameAnalysisDistToGoal( wm, *cutin_target ) );
        writer.Key( "expected_abs_y_improvement" );
        writer.Double( wm.self().pos().absY() - cutin_target->absY() );
    }
    writer.Key( "executed_dribble" );
    writer.Bool( executed_dribble );
    if ( rec )
    {
        writer.Key( "after_1_cycle_still_kickable" );
        writer.Bool( rec->had_after1 );
        writer.Key( "after_3_cycle_still_kickable" );
        writer.Bool( rec->had_after3 );
        writer.Key( "possession_lost_within_10_cycles" );
        writer.Bool( rec->lost_within10 );
    }
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
logFinalApproachCutInEval( const WorldModel & wm,
                           const bool enabled,
                           const bool applied,
                           const char * skip_reason,
                           const char * selected_action_original,
                           const Vector2D * selected_target_original,
                           const Vector2D * cutin_target,
                           const bool executed_dribble,
                           const FinalApproachCutInEval & eval )
{
    if ( ! cutinLogReady( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "final_approach_cut_in_dribble" );
    writer.Key( "hook_seen" );
    writer.Bool( true );
    writer.Key( "enabled" ); writer.Bool( enabled );
    writer.Key( "applied" ); writer.Bool( applied );
    writer.Key( "would_apply" ); writer.Bool( eval.would_apply );
    writer.Key( "dry_run" ); writer.Bool( eval.dry_run );
    if ( skip_reason && skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( skip_reason );
    }
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "kickable" ); writer.Bool( wm.self().isKickable() );
    writer.Key( "play_mode" ); writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
    writer.Key( "self_pos" ); writer.StartObject();
    writer.Key( "x" ); writer.Double( wm.self().pos().x );
    writer.Key( "y" ); writer.Double( wm.self().pos().y );
    writer.EndObject();
    writer.Key( "ball_pos" ); writer.StartObject();
    writer.Key( "x" ); writer.Double( wm.ball().pos().x );
    writer.Key( "y" ); writer.Double( wm.ball().pos().y );
    writer.EndObject();
    writer.Key( "self_dist_to_goal" ); writer.Double( eval.self_dist );
    writer.Key( "ball_dist_to_goal" ); writer.Double( eval.ball_dist );
    writer.Key( "final_third" ); writer.Bool( gameAnalysisIsFinalThird( wm ) );
    writer.Key( "internal_field_zone" ); writer.String( gameAnalysisFieldZoneString( gameAnalysisFieldZone( wm ) ).c_str() );
    writer.Key( "lane" ); writer.String( gameAnalysisAttackLaneFromPos( wm.self().pos() ) );
    writer.Key( "abs_y" ); writer.Double( wm.self().pos().absY() );
    writer.Key( "nearest_opponent_dist" ); writer.Double( eval.nearest_opp_dist );
    writer.Key( "selected_action_original" ); writer.String( selected_action_original ? selected_action_original : "" );
    if ( selected_target_original && selected_target_original->isValid() )
    {
        writer.Key( "selected_target_original" );
        writer.StartObject();
        writer.Key( "x" ); writer.Double( selected_target_original->x );
        writer.Key( "y" ); writer.Double( selected_target_original->y );
        writer.EndObject();
    }
    writer.Key( "target_points_tested" ); writer.Int( eval.target_points_tested );
    writer.Key( "courses_pushed" ); writer.Int( eval.courses_pushed );
    writer.Key( "open_angle" ); writer.Double( eval.open_angle );

    writer.Key( "gate_unum9" ); writer.Bool( eval.gate_unum9 );
    writer.Key( "gate_kickable" ); writer.Bool( eval.gate_kickable );
    writer.Key( "gate_play_on" ); writer.Bool( eval.gate_play_on );
    writer.Key( "gate_final_third" ); writer.Bool( eval.gate_final_third );
    writer.Key( "gate_dist_min" ); writer.Bool( eval.gate_dist_min );
    writer.Key( "gate_dist_max" ); writer.Bool( eval.gate_dist_max );
    writer.Key( "gate_lane_wing" ); writer.Bool( eval.gate_lane_wing );
    writer.Key( "gate_abs_y_min" ); writer.Bool( eval.gate_abs_y_min );
    writer.Key( "gate_abs_y_max" ); writer.Bool( eval.gate_abs_y_max );
    writer.Key( "gate_no_courses" ); writer.Bool( eval.gate_no_courses );
    writer.Key( "gate_selected_not_shoot" ); writer.Bool( eval.gate_selected_not_shoot );
    writer.Key( "gate_nearest_opp_ok" ); writer.Bool( eval.gate_nearest_opp_ok );
    writer.Key( "gate_target_improves_dist" ); writer.Bool( eval.gate_target_improves_dist );
    writer.Key( "gate_target_improves_abs_y" ); writer.Bool( eval.gate_target_improves_abs_y );

    writer.Key( "would_apply_A" ); writer.Bool( eval.would_apply_a );
    writer.Key( "would_apply_B" ); writer.Bool( eval.would_apply_b );
    writer.Key( "would_apply_C" ); writer.Bool( eval.would_apply_c );
    writer.Key( "would_apply_D" ); writer.Bool( eval.would_apply_d );

    writer.Key( "all_failed_gates" );
    writer.StartArray();
    for ( std::vector< std::string >::const_iterator it = eval.failed_gates.begin();
          it != eval.failed_gates.end();
          ++it )
    {
        writer.String( it->c_str() );
    }
    writer.EndArray();

    if ( cutin_target && cutin_target->isValid() )
    {
        writer.Key( "cutin_target" );
        writer.StartObject();
        writer.Key( "x" ); writer.Double( cutin_target->x );
        writer.Key( "y" ); writer.Double( cutin_target->y );
        writer.EndObject();
        writer.Key( "expected_dist_improvement" );
        writer.Double( eval.self_dist - gameAnalysisDistToGoal( wm, *cutin_target ) );
        writer.Key( "expected_abs_y_improvement" );
        writer.Double( wm.self().pos().absY() - cutin_target->absY() );
    }
    writer.Key( "executed_dribble" ); writer.Bool( executed_dribble );
    writer.Key( "carrier_still_same" ); writer.Bool( eval.carrier_still_same );
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
updateFinalApproachFollowup( const WorldModel & wm )
{
    std::map< int, FinalApproachCutInRecord >::iterator it
        = s_cutin_records.find( wm.self().unum() );
    if ( it == s_cutin_records.end() )
    {
        return;
    }
    FinalApproachCutInRecord & rec = it->second;
    const int delta = wm.time().cycle() - rec.cycle;
    if ( delta <= 0 )
    {
        return;
    }
    if ( delta <= 10 && ! wm.self().isKickable() )
    {
        rec.lost_within10 = true;
    }
    if ( delta >= 1 ) rec.had_after1 = wm.self().isKickable();
    if ( delta >= 3 ) rec.had_after3 = wm.self().isKickable();
    if ( delta >= 3 || rec.lost_within10 || delta > 10 )
    {
        logFinalApproachCutIn( wm,
                               true,
                               true,
                               "",
                               rec.original_action,
                               &rec.original_target,
                               rec.courses_before,
                               rec.open_angle_before,
                               wm.opponentsFromSelf().empty() ? 999.0 : wm.opponentsFromSelf().front()->distFromSelf(),
                               &rec.target,
                               true,
                               &rec );
        s_cutin_records.erase( it );
    }
}

bool
maybeCentralizeChainDribbleTarget( const WorldModel & wm,
                                   Vector2D & dribble_target,
                                   const ActionChainGraph & graph )
{
    const ChainActionSetting * chain_setting = Setting::i()->mChainAction;
    const bool flag_enabled
        = chain_setting && chain_setting->mUseCentralizingChainDribble;

    const Vector2D old_target = dribble_target;
    Vector2D new_target = old_target;
    const double chain_score = graph.bestEvaluation();
    const int chain_length = static_cast< int >( graph.bestChainLength() );

    const bool internal_final_third = gameAnalysisIsFinalThird( wm );
    bool approach_zone = false;
    if ( chain_setting
         && chain_setting->mCentralizingChainDribbleUseApproachZone
         && old_target.isValid() )
    {
        approach_zone
            = ( wm.self().pos().x > chain_setting->mCentralizingChainDribbleMinSelfX
                || old_target.x > chain_setting->mCentralizingChainDribbleMinTargetX );
    }

    const bool in_zone = internal_final_third || approach_zone;

    const char * skip_reason = "";
    bool applied = false;

    if ( ! flag_enabled )
    {
        skip_reason = "flag_disabled";
    }
    else if ( ! old_target.isValid() )
    {
        skip_reason = "target_already_central";
    }
    else if ( ! wm.self().isKickable() )
    {
        skip_reason = "not_final_third_or_approach_zone";
    }
    else if ( wm.self().pos().absY() <= chain_setting->mCentralizingChainDribbleMinSelfAbsY )
    {
        skip_reason = "not_wide_self";
    }
    else if ( old_target.absY() <= chain_setting->mCentralizingChainDribbleMaxAbsY )
    {
        skip_reason = "target_already_central";
    }
    else if ( ! in_zone )
    {
        skip_reason = "not_final_third_or_approach_zone";
    }
    else
    {
        double new_y = old_target.y * chain_setting->mCentralizingChainDribbleYFactor;
        const double max_abs_y = chain_setting->mCentralizingChainDribbleMaxAbsY;
        if ( std::fabs( new_y ) > max_abs_y )
        {
            new_y = std::copysign( max_abs_y, new_y );
        }

        new_target.y = new_y;
        if ( std::fabs( new_target.y - old_target.y ) > 1.0e-6 )
        {
            dribble_target = new_target;
            applied = true;
            skip_reason = "";
        }
        else
        {
            skip_reason = "target_already_central";
        }
    }

    GameAnalysisDecisionLog::logCentralizingChainDribbleCandidate(
        wm,
        applied,
        skip_reason,
        old_target,
        new_target,
        chain_score,
        chain_length,
        internal_final_third,
        approach_zone );

    if ( applied && flag_enabled )
    {
        GameAnalysisDecisionLog::logCentralizingChainDribble(
            wm,
            flag_enabled,
            applied,
            old_target,
            new_target,
            chain_score,
            chain_length );
    }

    return applied;
}


const char *
cooperativeCategoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Hold:
        return "hold";
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Shoot:
        return "shoot";
    case CooperativeAction::Clear:
        return "clear";
    case CooperativeAction::Move:
        return "move";
    case CooperativeAction::NoAction:
        return "no_action";
    default:
        return "unknown";
    }
}

bool
isCentralOrHalfLane( const char * lane )
{
    return std::strcmp( lane, "center" ) == 0
           || std::strcmp( lane, "half_space" ) == 0;
}

GameAnalysisDecisionLog::ChainCandidateSummary
buildChainCandidateSummary( const WorldModel & wm,
                           const ActionChainGraph & graph )
{
    GameAnalysisDecisionLog::ChainCandidateSummary summary;
    summary.first_step_total = static_cast< int >( graph.firstStepCandidates().size() );

    if ( graph.getAllChain().empty() )
    {
        return summary;
    }

    const CooperativeAction & first = graph.getFirstAction();
    const Vector2D selected_target = first.targetPoint();
    const double self_dist_to_goal = gameAnalysisDistToGoal( wm, wm.self().pos() );

    summary.selected_chain_score = graph.bestEvaluation();
    summary.selected_candidate_action_type = cooperativeCategoryString( first.category() );
    if ( selected_target.isValid() )
    {
        summary.selected_lane = gameAnalysisAttackLaneFromPos( selected_target );
    }

    const ActionChainFirstStepCandidate * selected_candidate
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(), first );
    summary.selected_score
        = ( selected_candidate ? selected_candidate->evaluation
                               : graph.bestEvaluation() );

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
              it = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        const Vector2D & target = action.targetPoint();
        const char * lane = gameAnalysisAttackLaneFromPos( target );

        if ( std::strcmp( lane, "wing" ) == 0 )
        {
            ++summary.wing_candidate_count;
            summary.has_wing_candidate = true;
            summary.best_wing_score = std::max( summary.best_wing_score, it->evaluation );
        }
        else if ( std::strcmp( lane, "half_space" ) == 0 )
        {
            ++summary.half_space_candidate_count;
            summary.has_half_space_candidate = true;
            summary.best_half_space_score
                = std::max( summary.best_half_space_score, it->evaluation );
        }
        else if ( std::strcmp( lane, "center" ) == 0 )
        {
            ++summary.center_candidate_count;
            summary.has_center_candidate = true;
            summary.best_center_score
                = std::max( summary.best_center_score, it->evaluation );
        }

        if ( isCentralOrHalfLane( lane )
             && it->evaluation > summary.best_central_or_half_score )
        {
            summary.best_central_or_half_score = it->evaluation;
            summary.best_central_or_half_lane = lane;
        }

        if ( action.category() == CooperativeAction::Pass )
        {
            ++summary.pass_candidate_count;
            summary.best_pass_score = std::max( summary.best_pass_score, it->evaluation );
            if ( std::strcmp( lane, "half_space" ) == 0 )
            {
                ++summary.half_space_pass_candidate_count;
            }
            else if ( std::strcmp( lane, "center" ) == 0 )
            {
                ++summary.center_pass_candidate_count;
            }
        }
        else if ( action.category() == CooperativeAction::Dribble )
        {
            ++summary.dribble_candidate_count;
            summary.best_dribble_score
                = std::max( summary.best_dribble_score, it->evaluation );
            if ( std::strcmp( lane, "half_space" ) == 0 )
            {
                ++summary.half_space_dribble_candidate_count;
            }
            else if ( std::strcmp( lane, "center" ) == 0 )
            {
                ++summary.center_dribble_candidate_count;
            }
        }
        else if ( action.category() == CooperativeAction::Shoot )
        {
            ++summary.shoot_candidate_count;
            summary.best_shoot_score
                = std::max( summary.best_shoot_score, it->evaluation );
        }
        else if ( action.category() == CooperativeAction::Hold )
        {
            summary.best_hold_score = std::max( summary.best_hold_score, it->evaluation );
        }

        if ( target.isValid() )
        {
            const double target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
            if ( std::fabs( target.y ) + 1.0e-6 < std::fabs( wm.self().pos().y ) )
            {
                summary.any_reduces_abs_y = true;
            }
            if ( target_dist_to_goal <= 30.0 )
            {
                summary.any_inside_30m = true;
            }
            if ( self_dist_to_goal > 30.0 && target_dist_to_goal < self_dist_to_goal )
            {
                summary.any_approaches_30m = true;
            }
        }
    }

    summary.central_candidate_existed
        = summary.has_half_space_candidate || summary.has_center_candidate;
    if ( summary.central_candidate_existed )
    {
        summary.score_gap_selected_minus_best_central
            = summary.selected_score - summary.best_central_or_half_score;
        summary.selected_wing_over_better_central
            = ( summary.selected_lane && std::strcmp( summary.selected_lane, "wing" ) == 0
                && summary.best_central_or_half_score > summary.selected_score + 1.0e-6 );
    }

    if ( self_dist_to_goal <= 30.0 + 1.0e-6 )
    {
        rcsc::AbstractPlayerObject::Cont opponents;
        const rcsc::PlayerObject::Cont & opps = wm.opponentsFromSelf();
        opponents.reserve( opps.size() );
        for ( rcsc::PlayerObject::Cont::const_iterator it = opps.begin();
              it != opps.end();
              ++it )
        {
            if ( *it && ( *it )->posCount() <= 10 )
            {
                opponents.push_back( *it );
            }
        }

        summary.actgen_can_shoot_open_angle
            = FieldAnalyzer::can_shoot_from( true,
                                             wm.self().pos(),
                                             opponents,
                                             10 );

        if ( summary.shoot_candidate_count <= 0 )
        {
            static const double ACTGEN_SHOOT_MAX_DIST = 17.0;
            if ( self_dist_to_goal > ACTGEN_SHOOT_MAX_DIST + 1.0e-6 )
            {
                summary.chain_shoot_absence_reason = "actgen_dist_beyond_17m";
            }
            else if ( summary.actgen_can_shoot_open_angle <= 1.0e-6 )
            {
                summary.chain_shoot_absence_reason = "actgen_open_angle_zero";
            }
            else
            {
                summary.chain_shoot_absence_reason = "actgen_ok_but_missing_in_graph";
            }
        }

        for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
                  = graph.firstStepCandidates().begin();
              it != graph.firstStepCandidates().end();
              ++it )
        {
            if ( it->pair.action().category() == CooperativeAction::Shoot )
            {
                continue;
            }
            if ( it->evaluation > summary.best_non_shoot_score )
            {
                summary.best_non_shoot_score = it->evaluation;
                summary.best_non_shoot_action_type
                    = cooperativeCategoryString( it->pair.action().category() );
            }
        }
    }

    return summary;
}

std::vector< GameAnalysisDecisionLog::ChainCandidateRow >
buildTopCandidateRows( const WorldModel & wm,
                       const ActionChainGraph & graph,
                       const int top_n )
{
    std::vector< ActionChainFirstStepCandidate > sorted_candidates
        = graph.firstStepCandidates();
    std::sort( sorted_candidates.begin(),
               sorted_candidates.end(),
               []( const ActionChainFirstStepCandidate & lhs,
                   const ActionChainFirstStepCandidate & rhs ) {
                   return lhs.evaluation > rhs.evaluation;
               } );

    const int capped_top_n
        = std::min( top_n, static_cast< int >( sorted_candidates.size() ) );

    std::vector< GameAnalysisDecisionLog::ChainCandidateRow > rows;
    rows.reserve( capped_top_n );
    for ( int i = 0; i < capped_top_n; ++i )
    {
        const ActionStatePair & pair = sorted_candidates[i].pair;
        const CooperativeAction & action = pair.action();
        const GameAnalysisCandidateScoreBreakdown breakdown
            = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                        pair,
                                                        graph.dangerEvaluationEnabled() );
        GameAnalysisDecisionLog::ChainCandidateRow row;
        row.action_type = cooperativeCategoryString( action.category() );
        row.candidate_action_type = row.action_type;
        row.evaluation = sorted_candidates[i].evaluation;
        row.target = action.targetPoint();
        row.self_x = sorted_candidates[i].self_x;
        row.candidate_lane
            = ( row.target.isValid()
                ? gameAnalysisAttackLaneFromPos( row.target )
                : "unknown" );
        row.target_abs_y = breakdown.target_abs_y;
        row.progress_x = breakdown.progress_x;
        row.goal_distance_delta = breakdown.goal_distance_delta;
        row.centerline_distance = breakdown.centerline_distance;
        row.nearest_opp_to_target = breakdown.nearest_opp_to_target;
        row.field_eval_mode = breakdown.field.mode;
        row.base_field_score = breakdown.field.total;
        row.base_ball_x = breakdown.field.ball_x;
        row.base_goal_distance_bonus = breakdown.field.goal_distance_bonus;
        row.base_out_channel_bonus = breakdown.field.out_channel_bonus;
        row.base_goal_line_bonus = breakdown.field.goal_line_bonus;
        row.base_shoot_bonus = breakdown.field.shoot_bonus;
        row.base_self_shoot_bonus = breakdown.field.self_shoot_bonus;
        row.has_explicit_centrality_reward = false;
        row.has_explicit_abs_y_penalty = false;
        row.resulting_state_can_shoot = breakdown.resulting_state_can_shoot;
        row.resulting_shoot_potential = breakdown.resulting_shoot_potential;
        row.danger_evaluation_enabled = breakdown.danger_evaluation_enabled;
        row.safe_candidate = breakdown.safe_candidate;
        row.safe_with_noise = breakdown.safe_with_noise;
        row.action_danger = breakdown.action_danger;
        row.teammate_min_dif_cycle = breakdown.teammate_min_dif_cycle;
        row.opponent_min_dif_cycle = breakdown.opponent_min_dif_cycle;
        row.special_lane_bonus = breakdown.special_lane_bonus;
        row.close_opp_multi_kick_penalty = breakdown.close_opp_multi_kick_penalty;
        row.danger_eval_penalty = breakdown.danger_eval_penalty;
        row.spend_penalty = breakdown.spend_penalty;
        row.pre_scale_score = breakdown.pre_scale_score;
        row.intercept_scale = breakdown.intercept_scale;
        row.opp_can_intercept_before_kick = breakdown.opp_can_intercept_before_kick;
        row.opp_can_intercept_before_kick_maybe
            = breakdown.opp_can_intercept_before_kick_maybe;
        row.centrality_reward_enabled
            = sorted_candidates[i].centrality_reward_enabled;
        row.centrality_reward_applied
            = sorted_candidates[i].centrality_reward_applied;
        row.centrality_reward_value
            = sorted_candidates[i].centrality_reward_value;
        row.approach_central_lane_reward_enabled
            = sorted_candidates[i].approach_central_lane_reward_enabled;
        row.approach_central_lane_reward_applied
            = sorted_candidates[i].approach_central_lane_reward_applied;
        row.approach_central_lane_reward_value
            = sorted_candidates[i].approach_central_lane_reward_value;
        row.candidate_abs_y = sorted_candidates[i].candidate_abs_y;
        row.candidate_x = sorted_candidates[i].candidate_x;
        row.score_before_centrality
            = sorted_candidates[i].score_before_centrality;
        row.score_after_centrality
            = sorted_candidates[i].score_after_centrality;
        row.score_before_approach_central_reward
            = sorted_candidates[i].score_before_approach_central_reward;
        row.score_after_approach_central_reward
            = sorted_candidates[i].score_after_approach_central_reward;
        if ( action.category() == CooperativeAction::Pass
             && action.targetPlayerUnum() > 0 )
        {
            row.receiver_unum = action.targetPlayerUnum();
            GameAnalysisKickDecisionRecord receiver_info;
            gameAnalysisFillPassReceiver( wm,
                                          action.targetPlayerUnum(),
                                          action.targetPoint(),
                                          receiver_info );
            row.receiver_lane = receiver_info.receiver_lane;
            row.receiver_exists = true;
            row.receiver_dist_to_goal = receiver_info.receiver_dist_to_goal;
            row.receiver_nearest_opp_dist = receiver_info.receiver_nearest_opp_dist;
        }
        rows.push_back( row );
    }

    return rows;
}

const char *
laneChangeLabel( const char * raw_lane,
                 const char * final_lane )
{
    if ( ! raw_lane || ! final_lane || raw_lane[0] == '\0' || final_lane[0] == '\0' )
    {
        return "unchanged";
    }
    if ( std::strcmp( raw_lane, "center" ) == 0
         && std::strcmp( final_lane, "wing" ) == 0 )
    {
        return "center_to_wing";
    }
    if ( std::strcmp( raw_lane, "half_space" ) == 0
         && std::strcmp( final_lane, "wing" ) == 0 )
    {
        return "half_space_to_wing";
    }
    if ( std::strcmp( raw_lane, "wing" ) == 0
         && std::strcmp( final_lane, "half_space" ) == 0 )
    {
        return "wing_to_half_space";
    }
    if ( std::strcmp( raw_lane, "wing" ) == 0
         && std::strcmp( final_lane, "wing" ) == 0 )
    {
        return "wing_to_wing";
    }
    return "unchanged";
}

const char *
actionChangeLabel( const char * raw_action,
                   const char * final_action )
{
    if ( ! raw_action || ! final_action
         || raw_action[0] == '\0' || final_action[0] == '\0'
         || std::strcmp( raw_action, final_action ) == 0 )
    {
        return "unchanged";
    }
    if ( std::strcmp( raw_action, "pass" ) == 0
         && std::strcmp( final_action, "dribble" ) == 0 )
    {
        return "pass_to_dribble";
    }
    if ( std::strcmp( raw_action, "dribble" ) == 0
         && std::strcmp( final_action, "pass" ) == 0 )
    {
        return "dribble_to_pass";
    }
    return "other";
}

bool
actionsDiffer( const CooperativeAction & raw_action,
               const CooperativeAction & final_action )
{
    if ( raw_action.category() != final_action.category() )
    {
        return true;
    }
    if ( raw_action.targetPlayerUnum() != final_action.targetPlayerUnum() )
    {
        return true;
    }
    if ( raw_action.targetPoint().isValid() != final_action.targetPoint().isValid() )
    {
        return true;
    }
    if ( raw_action.targetPoint().isValid()
         && raw_action.targetPoint().dist( final_action.targetPoint() ) > 0.2 )
    {
        return true;
    }
    return false;
}

void
logChainActionCandidates( const WorldModel & wm,
                          const char * selected_action,
                          const ActionChainGraph & graph )
{
    if ( graph.getAllChain().empty() )
    {
        return;
    }

    const GameAnalysisSetting * game_analysis = Setting::i()->mGameAnalysis;
    if ( ! game_analysis )
    {
        return;
    }

    const CooperativeAction & first = graph.getFirstAction();
    const Vector2D selected_target = first.targetPoint();
    const bool selected_target_valid = selected_target.isValid();

    GameAnalysisDecisionLog::ChainCandidateSummary summary
        = buildChainCandidateSummary( wm, graph );

    const int configured_top_n
        = std::max( 1, game_analysis->mGameAnalysisTopNCandidates );
    summary.logged_top_n
        = std::min( configured_top_n,
                    static_cast< int >( graph.firstStepCandidates().size() ) );

    GameAnalysisDecisionLog::logChainActionCandidates(
        wm,
        selected_action,
        selected_target,
        selected_target_valid,
        summary,
        buildTopCandidateRows( wm, graph, configured_top_n ) );

    gameAnalysisFinalizeChainShootGenerationTrace( wm,
                                                   graph,
                                                   summary,
                                                   selected_action );
}

void
logChainActionFinalChoice( const WorldModel & wm,
                           const char * selected_action,
                           const ActionChainGraph & graph )
{
    if ( graph.getAllChain().empty() )
    {
        return;
    }

    GameAnalysisDecisionLog::ChainActionFinalChoiceRecord rec;
    rec.executed_action = selected_action;
    rec.central_raw_tiebreak_enabled = graph.centralRawTieBreakEnabled();
    rec.central_raw_tiebreak_applied = graph.centralRawTieBreakApplied();
    rec.score_margin = graph.centralRawTieBreakScoreMargin();

    const GameAnalysisDecisionLog::ChainCandidateSummary summary
        = buildChainCandidateSummary( wm, graph );
    rec.central_candidate_existed = summary.central_candidate_existed;
    rec.best_central_or_half_score = summary.best_central_or_half_score;

    const CooperativeAction & final_action = graph.getFirstAction();
    rec.final_selected_action_type = cooperativeCategoryString( final_action.category() );
    rec.final_selected_target = final_action.targetPoint();
    rec.final_selected_score = summary.selected_score;
    rec.reason = graph.finalChoiceReason();

    if ( ! graph.rawOriginalChain().empty() )
    {
        const CooperativeAction & raw_original = graph.rawOriginalChain().front().action();
        rec.raw_original_action_type
            = cooperativeCategoryString( raw_original.category() );
        rec.raw_original_target = raw_original.targetPoint();

        const ActionChainFirstStepCandidate * raw_original_candidate
            = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                               raw_original );
        rec.raw_original_score
            = ( raw_original_candidate ? raw_original_candidate->evaluation
                                       : graph.rawOriginalEvaluation() );
    }

    if ( ! graph.rawBestChain().empty() )
    {
        const CooperativeAction & raw_action = graph.rawBestChain().front().action();
        rec.raw_best_action_type = cooperativeCategoryString( raw_action.category() );
        rec.raw_best_target = raw_action.targetPoint();

        const ActionChainFirstStepCandidate * raw_candidate
            = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(), raw_action );
        if ( raw_candidate )
        {
            rec.raw_best_score = raw_candidate->evaluation;
        }
        else
        {
            rec.raw_best_score = graph.rawBestEvaluation();
        }

        rec.final_choice_differs_from_raw = actionsDiffer( raw_action, final_action );
        rec.action_changed
            = actionChangeLabel( rec.raw_best_action_type,
                                 rec.final_selected_action_type );
        rec.lane_changed
            = laneChangeLabel( gameAnalysisAttackLaneFromPos( rec.raw_best_target ),
                               gameAnalysisAttackLaneFromPos( rec.final_selected_target ) );
    }

    if ( rec.central_raw_tiebreak_applied )
    {
        rec.replacement_action_type = rec.raw_best_action_type;
        rec.replacement_target = rec.raw_best_target;
        rec.replacement_score = rec.raw_best_score;
        if ( ! graph.rawBestChain().empty() )
        {
            rec.choose_better_changed_tiebreak
                = actionsDiffer( graph.rawBestChain().front().action(),
                                 final_action );
        }
    }

    if ( rec.central_candidate_existed
         && summary.best_central_or_half_score > -1.0e8
         && rec.final_selected_score > -1.0e8 )
    {
        rec.score_gap_final_minus_best_central
            = rec.final_selected_score - summary.best_central_or_half_score;
    }
    if ( rec.raw_best_score > -1.0e8 && rec.final_selected_score > -1.0e8 )
    {
        rec.score_gap_final_minus_raw_best
            = rec.final_selected_score - rec.raw_best_score;
    }

    GameAnalysisDecisionLog::logChainActionFinalChoice( wm, rec );
}

void
logChainKickDecision( const WorldModel & wm,
                      const char * selected_action,
                      const ActionChainGraph & graph,
                      const Vector2D * dribble_target_override = 0 )
{
    GameAnalysisKickDecisionRecord rec;
    rec.decision_path = "chain_action";
    rec.selected_action = selected_action;

    if ( ! graph.getAllChain().empty() )
    {
        const CooperativeAction & first = graph.getFirstAction();
        rec.chain_first_action_type = cooperativeCategoryString( first.category() );
        rec.chain_length = static_cast< int >( graph.bestChainLength() );
        rec.chain_score = graph.bestEvaluation();
        rec.chain_has_shoot_candidate
            = graph.bestChainContainsCategory( CooperativeAction::Shoot );

        const Vector2D action_target
            = ( dribble_target_override && dribble_target_override->isValid()
                ? *dribble_target_override
                : first.targetPoint() );

        if ( action_target.isValid() )
        {
            rec.target_point = action_target;
            rec.target_point_valid = true;
        }

        if ( first.category() == CooperativeAction::Pass )
        {
            gameAnalysisFillPassReceiver( wm,
                                          first.targetPlayerUnum(),
                                          first.targetPoint(),
                                          rec );
        }
        else if ( first.category() == CooperativeAction::Dribble )
        {
            rec.dribble_direction = gameAnalysisDribbleDirection( wm, action_target );
        }
    }

    GameAnalysisDecisionLog::logKickDecision( wm, rec );
    gameAnalysisMarkChainPlanCycleExecution( wm, selected_action );
    logChainActionCandidates( wm, selected_action, graph );
    gameAnalysisLogWingProgressionPassSupport( wm, selected_action, graph );
    gameAnalysisLogWingProgressionChoiceScore( wm, selected_action, graph );
    gameAnalysisLogWingSupportPassRescoreDryRun( wm, selected_action, graph );
    gameAnalysisLogWingDribbleVsSupportPassScore( wm, selected_action, graph );
    gameAnalysisLogP9ToU10EscapeChainScoreAudit( wm, selected_action, graph );
    gameAnalysisLogWingSupportPassTargetAudit( wm, graph );
    gameAnalysisLogWingSupportPassTargetRejectAudit( wm, graph );
    gameAnalysisLogWingSupportPassLaneBlockerAudit( wm, graph );
    gameAnalysisLogP9PreSupportU10ChainFollowup( wm, graph );
    gameAnalysisLogP9U10MacroHalfSpaceSupportFollowup( wm, graph );
    gameAnalysisLogP9HalfSpaceReceivePocketFollowup( wm, graph );
    gameAnalysisLogP9U11ShortEscapeChainFollowup( wm, graph );
    gameAnalysisRegisterWingBlockedCorridorExitAudit( wm, selected_action, graph );
    gameAnalysisRegisterWingBlockedCorridorExitChoiceScore( wm, selected_action, graph );
    gameAnalysisRegisterPreTrapPassTo9DecisionAudit( wm, selected_action, graph );
    gameAnalysisLogBlockedWingInsideDribbleSelectionTrace( wm, selected_action, graph );
    gameAnalysisRegisterBlockedWingProgressiveOpenAudit( wm, selected_action, graph );
    gameAnalysisRegisterBlockedWingInsideDribbleSafetyAudit( wm, selected_action, graph );
    gameAnalysisLogCenterInsideSelectionPreferenceProbe( wm, selected_action, graph );
    gameAnalysisLogU10SecondLineRunnerProbe( wm, selected_action, graph );
    gameAnalysisLogFinalistsAttackInspiredProbe( wm, selected_action, graph );
    gameAnalysisLogP9PassVsDribbleParetoShadow( wm, selected_action, graph );
    logChainActionFinalChoice( wm, selected_action, graph );

    const GameAnalysisDecisionLog::LineBreakPassPreferenceRecord & pref
        = graph.lineBreakPassPreference();
    if ( pref.line_break_pass_preference_enabled
         || pref.line_break_pass_preference_dry_run
         || pref.progressive_pass_tier_bonus_enabled )
    {
        GameAnalysisDecisionLog::logLineBreakPassPreference( wm, pref );
    }
}


class IntentionTurnTo
		: public SoccerIntention {
		private:
	int M_step;
	Vector2D M_target_point;

		public:

	IntentionTurnTo( const Vector2D & target_point )
		: M_step( 0 ),
		  M_target_point( target_point )
		{ }

	bool finished( const PlayerAgent * agent );

	bool execute( PlayerAgent * agent );

		private:

};

/*-------------------------------------------------------------------*/
/*!

 */
bool
IntentionTurnTo::finished( const PlayerAgent * agent )
{
	++M_step;

	dlog.addText( Logger::TEAM,
			__FILE__": (finished) step=%d",
			M_step );

	if ( M_step >= 2 )
	{
		dlog.addText( Logger::TEAM,
				__FILE__": (finished) time over" );
		return true;
	}

	const WorldModel &wm = OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE ? agent->fullstateWorld() : agent->world();

	//
	// check kickable
	//

	if ( ! wm.self().isKickable() )
	{
		dlog.addText( Logger::TEAM,
				__FILE__": (finished) no kickable" );
		return true;
	}

	//
	// check opponent
	//

	if ( wm.kickableOpponent() )
	{
		dlog.addText( Logger::TEAM,
				__FILE__": (finished) exist kickable opponent" );
		return true;
	}

	if ( wm.interceptTable().opponentStep() <= 1 )
	{
		dlog.addText( Logger::TEAM,
				__FILE__": (finished) opponent may be kickable" );
		return true;
	}

	//
	// check next kickable
	//

	double kickable2 = std::pow( wm.self().playerType().kickableArea()
			- wm.self().vel().r() * ServerParam::i().playerRand()
			- wm.ball().vel().r() * ServerParam::i().ballRand()
			- 0.15,
			2 );
	Vector2D self_next = wm.self().pos() + wm.self().vel();
	Vector2D ball_next = wm.ball().pos() + wm.ball().vel();

	if ( self_next.dist2( ball_next ) > kickable2 )
	{
		// unkickable if turn is performed.
		dlog.addText( Logger::TEAM,
				__FILE__": (finished) unkickable at next cycle" );
		return true;
	}

	return false;
}

/*-------------------------------------------------------------------*/
/*!

 */
bool
IntentionTurnTo::execute( PlayerAgent * agent )
{
	dlog.addText( Logger::TEAM,
			__FILE__": (intention) facePoint=(%.1f %.1f)",
			M_target_point.x, M_target_point.y );
	agent->debugClient().addMessage( "IntentionTurnToForward" );

	Body_TurnToPoint( M_target_point ).execute( agent );
	agent->setNeckAction( new Neck_ScanField() );

	return true;
}

}

/*-------------------------------------------------------------------*/
/*!

 */
Bhv_ChainAction::Bhv_ChainAction( const ActionChainGraph & chain_graph )
: M_chain_graph( chain_graph )
{

}

/*-------------------------------------------------------------------*/
/*!

 */
Bhv_ChainAction::Bhv_ChainAction()
: M_chain_graph( ActionChainHolder::i().graph() )
{

}

/*-------------------------------------------------------------------*/
/*!

 */
bool
Bhv_ChainAction::execute( PlayerAgent * agent )
{
	dlog.addText( Logger::TEAM,
			__FILE__": Bhv_ChainAction" );
    const ServerParam & SP = ServerParam::i();
    const WorldModel & wm = agent->world();
    updateFinalApproachFollowup( wm );
    updateBlockedWingInsidePreferenceFollowup( wm );
    const int unum_self = wm.self().unum();
    const bool prev_kickable = s_prev_kickable[unum_self];
    if ( wm.self().isKickable() && ! prev_kickable )
    {
        ++s_possession_id[unum_self];
    }
    s_prev_kickable[unum_self] = wm.self().isKickable();

    if ( doTurnToForward( agent ) )
	{
        logChainKickDecision( wm, "chain_turn_forward", M_chain_graph );
		return true;
	}

    if (M_chain_graph.getAllChain().empty())
        return false;
	const CooperativeAction & first_action = M_chain_graph.getFirstAction();
    agent->debugClient().setTarget(first_action.targetPoint());
//    dlog.addCircle(Logger::ACTION_CHAIN,first_action.targetPoint(),0.1,150,150,0,false);
	ActionChainGraph::debug_send_chain( agent, M_chain_graph.getAllChain() );

    // K0: after Shoot/Pass priority is known, before chain actuation.
    // tryApply may own the cycle with Body_KickOneStep; otherwise shadow log only.
    if ( first_action.category() != CooperativeAction::Shoot
         && first_action.category() != CooperativeAction::Pass )
    {
        if ( P9PressureReliefTouchK0::tryRandomizedPilotV212(
                 agent,
                 cooperativeCategoryString( first_action.category() ) ) )
        {
            return true;
        }
        if ( P9PressureReliefTouchK0::tryApplyV212(
                 agent,
                 cooperativeCategoryString( first_action.category() ) ) )
        {
            return true;
        }
        if ( P9PressureReliefTouchK0::tryApply(
                 agent,
                 cooperativeCategoryString( first_action.category() ) ) )
        {
            return true;
        }
        P9PressureReliefTouchK0::shadowMaybeLog(
            agent,
            cooperativeCategoryString( first_action.category() ),
            "shadow_only_chain_non_shoot_pass_continues" );
    }

	Vector2D goal_pos = SP.theirTeamGoalPos();
    if(wm.gameMode().isPenaltyKickMode())
        goal_pos*=sign(wm.ball().pos().x);
    NeckDecisionWithBall().setNeck(agent, NeckDecisionType::chain_action_first);

    const ChainActionSetting * chain_setting = Setting::i()->mChainAction;
    const bool cutin_enabled = chain_setting && chain_setting->mUseFinalApproachCutInDribble;
    Vector2D cutin_target = Vector2D::INVALIDATED;
    bool cutin_executed = false;
    if ( cutin_enabled )
    {
        FinalApproachCutInEval eval;
        eval.dry_run = chain_setting->mFinalApproachCutInDryRun;
        eval.self_dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
        eval.ball_dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
        eval.nearest_opp_dist
            = wm.opponentsFromSelf().empty() ? 999.0 : wm.opponentsFromSelf().front()->distFromSelf();
        eval.courses_pushed = static_cast< int >( ShootGenerator::instance().courses( wm, 0.0 ).size() );
        eval.open_angle = computeOpenAngle( wm );
        const int unum = wm.self().unum();
        const int possession = s_possession_id[unum];
        const bool lane_wing = ( std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) == 0 );
        const bool in_final_or_30 = gameAnalysisIsFinalThird( wm )
                                    || eval.self_dist <= 30.0;

        eval.gate_unum9 = ( ! chain_setting->mFinalApproachCutInOnlyForUnum9 || unum == 9 );
        eval.gate_kickable = wm.self().isKickable();
        eval.gate_play_on = ( wm.gameMode().type() == GameMode::PlayOn );
        eval.gate_final_third = ( ! chain_setting->mFinalApproachCutInRequireFinalThird || in_final_or_30 );
        eval.gate_dist_min = ( eval.self_dist > chain_setting->mFinalApproachCutInMinDistToGoal );
        eval.gate_dist_max = ( eval.self_dist <= chain_setting->mFinalApproachCutInMaxDistToGoal );
        eval.gate_lane_wing = lane_wing;
        eval.gate_abs_y_min = ( wm.self().pos().absY() >= chain_setting->mFinalApproachCutInMinAbsY );
        eval.gate_abs_y_max = ( wm.self().pos().absY() <= chain_setting->mFinalApproachCutInMaxAbsY );
        eval.gate_no_courses = ( ! chain_setting->mFinalApproachCutInRequireNoCourses || eval.courses_pushed <= 0 );
        eval.gate_selected_not_shoot = ( first_action.category() != CooperativeAction::Shoot );
        eval.gate_nearest_opp_ok = ( eval.nearest_opp_dist >= chain_setting->mFinalApproachCutInMaxNearestOpponentDist );
        eval.carrier_still_same = true;

        const double dir_x = ( goal_pos.x >= wm.self().pos().x ? 1.0 : -1.0 );
        cutin_target = wm.self().pos();
        cutin_target.x += dir_x * chain_setting->mFinalApproachCutInGoalStep;
        cutin_target.y -= ( wm.self().pos().y >= 0.0 ? 1.0 : -1.0 )
                          * chain_setting->mFinalApproachCutInCenterStep;
        cutin_target.x = std::max( -52.0, std::min( 52.0, cutin_target.x ) );
        cutin_target.y = std::max( -33.0, std::min( 33.0, cutin_target.y ) );
        eval.gate_target_improves_dist
            = ( gameAnalysisDistToGoal( wm, cutin_target ) < eval.self_dist );
        eval.gate_target_improves_abs_y
            = ( cutin_target.absY() < wm.self().pos().absY() );

        eval.would_apply_a
            = eval.gate_unum9 && eval.gate_kickable && eval.gate_play_on
              && gameAnalysisIsFinalThird( wm ) && eval.gate_dist_min && eval.gate_dist_max
              && eval.gate_lane_wing && eval.gate_abs_y_min && eval.gate_abs_y_max
              && eval.gate_no_courses && eval.gate_selected_not_shoot
              && eval.gate_nearest_opp_ok && eval.gate_target_improves_dist
              && eval.gate_target_improves_abs_y;
        eval.would_apply_b
            = eval.gate_unum9 && eval.gate_kickable && eval.gate_play_on
              && ( eval.self_dist <= 35.0 ) && eval.gate_lane_wing
              && eval.gate_abs_y_min && eval.gate_no_courses
              && eval.gate_selected_not_shoot && eval.gate_nearest_opp_ok
              && eval.gate_target_improves_dist && eval.gate_target_improves_abs_y;
        eval.would_apply_c
            = ( unum == 9 || unum == 10 || unum == 11 )
              && eval.gate_kickable && eval.gate_play_on && ( eval.self_dist <= 35.0 )
              && eval.gate_lane_wing && eval.gate_abs_y_min && eval.gate_no_courses
              && eval.gate_selected_not_shoot && eval.gate_nearest_opp_ok
              && eval.gate_target_improves_dist && eval.gate_target_improves_abs_y;
        eval.would_apply_d
            = eval.gate_unum9 && eval.gate_kickable && eval.gate_play_on
              && ( eval.self_dist > 17.0 && eval.self_dist <= 35.0 )
              && eval.gate_lane_wing && eval.gate_no_courses && eval.gate_selected_not_shoot
              && eval.gate_nearest_opp_ok && eval.gate_target_improves_dist
              && eval.gate_target_improves_abs_y;

        eval.would_apply
            = eval.gate_unum9 && eval.gate_kickable && eval.gate_play_on && eval.gate_final_third
              && eval.gate_dist_min && eval.gate_dist_max && eval.gate_lane_wing
              && eval.gate_abs_y_min && eval.gate_abs_y_max && eval.gate_no_courses
              && eval.gate_selected_not_shoot && eval.gate_nearest_opp_ok
              && eval.gate_target_improves_dist && eval.gate_target_improves_abs_y;

        if ( ! eval.gate_unum9 ) eval.failed_gates.push_back( "gate_unum9" );
        if ( ! eval.gate_kickable ) eval.failed_gates.push_back( "gate_kickable" );
        if ( ! eval.gate_play_on ) eval.failed_gates.push_back( "gate_play_on" );
        if ( ! eval.gate_final_third ) eval.failed_gates.push_back( "gate_final_third" );
        if ( ! eval.gate_dist_min ) eval.failed_gates.push_back( "gate_dist_min" );
        if ( ! eval.gate_dist_max ) eval.failed_gates.push_back( "gate_dist_max" );
        if ( ! eval.gate_lane_wing ) eval.failed_gates.push_back( "gate_lane_wing" );
        if ( ! eval.gate_abs_y_min ) eval.failed_gates.push_back( "gate_abs_y_min" );
        if ( ! eval.gate_abs_y_max ) eval.failed_gates.push_back( "gate_abs_y_max" );
        if ( ! eval.gate_no_courses ) eval.failed_gates.push_back( "gate_no_courses" );
        if ( ! eval.gate_selected_not_shoot ) eval.failed_gates.push_back( "gate_selected_not_shoot" );
        if ( ! eval.gate_nearest_opp_ok ) eval.failed_gates.push_back( "gate_nearest_opp_ok" );
        if ( ! eval.gate_target_improves_dist ) eval.failed_gates.push_back( "gate_target_improves_dist" );
        if ( ! eval.gate_target_improves_abs_y ) eval.failed_gates.push_back( "gate_target_improves_abs_y" );

        const char * cutin_skip_reason = "";
        if ( ! eval.failed_gates.empty() )
        {
            cutin_skip_reason = eval.failed_gates.front().c_str();
        }
        if ( s_cutin_applied_possession[unum] == possession
             && chain_setting->mFinalApproachCutInMaxCyclesPerPossession <= 1 )
        {
            eval.failed_gates.push_back( "gate_max_cycles_per_possession" );
            cutin_skip_reason = "gate_max_cycles_per_possession";
            eval.would_apply = false;
        }

        if ( eval.would_apply && ! eval.dry_run )
        {
            NeckAction::Ptr neck( new Neck_TurnToGoalieOrScan( 0 ) );
            if ( Bhv_NormalDribble( first_action, neck, ViewAction::Ptr(), cutin_target ).execute( agent ) )
            {
                cutin_executed = true;
                s_cutin_applied_possession[unum] = possession;
                FinalApproachCutInRecord rec;
                rec.cycle = wm.time().cycle();
                rec.unum = unum;
                rec.courses_before = eval.courses_pushed;
                rec.open_angle_before = eval.open_angle;
                rec.dist_before = eval.self_dist;
                rec.abs_y_before = wm.self().pos().absY();
                rec.target = cutin_target;
                rec.original_action = cooperativeCategoryString( first_action.category() );
                rec.original_target = first_action.targetPoint();
                s_cutin_records[unum] = rec;
                logFinalApproachCutInEval( wm,
                                           true,
                                           true,
                                           "",
                                           rec.original_action,
                                           &rec.original_target,
                                           &cutin_target,
                                           true,
                                           eval );
                logChainKickDecision( wm, "dribble", M_chain_graph, &cutin_target );
                return true;
            }
            cutin_skip_reason = "dribble_execute_failed";
        }

        logFinalApproachCutInEval( wm,
                                   true,
                                   false,
                                   cutin_skip_reason,
                                   cooperativeCategoryString( first_action.category() ),
                                   &first_action.targetPoint(),
                                   cutin_target.isValid() ? &cutin_target : 0,
                                   false,
                                   eval );
    }

    rcsc::Vector2D inside_exec_target = rcsc::Vector2D::INVALIDATED;
    if ( tryBlockedWingInsideDribblePreference( agent,
                                                M_chain_graph,
                                                s_possession_id[unum_self],
                                                &inside_exec_target ) )
    {
        logChainKickDecision( wm, "dribble", M_chain_graph,
                              inside_exec_target.isValid() ? &inside_exec_target : 0 );
        return true;
    }

	switch ( first_action.category() ) {
	case CooperativeAction::Shoot:
	{
		dlog.addText( Logger::TEAM,
				__FILE__" (Bhv_ChainAction) shoot" );
		if ( Body_ForceShoot().execute( agent ) )
		{
			agent->setNeckAction( new Neck_TurnToGoalieOrScan(0) );
            logChainKickDecision( wm, "shoot", M_chain_graph );
			return true;
        }else{
            return hold_ball(agent);
        }

		break;
	}

	case CooperativeAction::Dribble:
	{
		if ( wm.gameMode().type() != GameMode::PlayOn
				&& ! wm.gameMode().isPenaltyKickMode() )
		{
			agent->debugClient().addMessage( "CancelChainDribble" );
			dlog.addText( Logger::TEAM,
					__FILE__" (Bhv_ChainAction) cancel dribble" );
			return false;
		}

		Vector2D dribble_target = first_action.targetPoint();
        maybeCentralizeChainDribbleTarget( wm, dribble_target, M_chain_graph );
        agent->debugClient().setTarget( dribble_target );

		dlog.addText( Logger::TEAM,
				__FILE__" (Bhv_ChainAction) dribble target=(%.1f %.1f)",
				dribble_target.x, dribble_target.y );

		NeckAction::Ptr neck;
		double goal_dist = goal_pos.dist( dribble_target );
		if ( goal_dist < 18.0 )
		{
			int count_thr = 0;
			if ( goal_dist < 13.0 )
			{
				count_thr = -1;
			}
			agent->debugClient().addMessage( "ChainDribble:LookGoalie" );
			neck = NeckAction::Ptr( new Neck_TurnToGoalieOrScan( count_thr ) );
		}

		if ( first_action.description() != nullptr
			 && std::strcmp( first_action.description(), PIMENTAO_IMPROVED_DRIBBLE_DESC ) == 0 )
		{
			if ( Bhv_ImprovedDribble( first_action, neck, ViewAction::Ptr(), dribble_target ).execute( agent ) )
			{
                logChainKickDecision( wm, "dribble", M_chain_graph, &dribble_target );
				return true;
			}
			return hold_ball( agent );
		}

		if ( Bhv_NormalDribble( first_action, neck, ViewAction::Ptr(), dribble_target ).execute( agent ) )
		{
            logChainKickDecision( wm, "dribble", M_chain_graph, &dribble_target );
			return true;
        }else{
            return hold_ball(agent);
        }
		break;
	}

	case CooperativeAction::Hold:
	{
        return hold_ball(agent);
		break;
	}

	case CooperativeAction::Pass:
	{
		dlog.addText( Logger::TEAM,
				__FILE__" (Bhv_ChainAction) pass" );
        if(Bhv_PassKickFindReceiver( M_chain_graph ).execute( agent ))
        {
            logChainKickDecision( wm, "pass", M_chain_graph );
            return true;
        }
        else
            return hold_ball(agent);
		break;
	}

	case CooperativeAction::Move:
	{
		dlog.addText( Logger::TEAM,
				__FILE__" (Bhv_ChainAction) move" );

		if ( Body_GoToPoint( first_action.targetPoint(),
				1.0,
				SP.maxDashPower() ).execute( agent ) )
		{
			agent->setNeckAction( new Neck_ScanField() );
            logChainKickDecision( wm, "move", M_chain_graph );
			return true;
		}

		break;
	}

	case CooperativeAction::NoAction:
	{
		dlog.addText( Logger::TEAM,
				__FILE__" (Bhv_ChainAction) no action" );

        logChainKickDecision( wm, "no_action", M_chain_graph );
		return true;
		break;
	}

	default:
		dlog.addText( Logger::TEAM,
				__FILE__" (Bhv_ChainAction) invalid category" );
		break;
	}

    return false;
}

bool Bhv_ChainAction::hold_ball(PlayerAgent *agent)
{
    const WorldModel &wm = OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE ? agent->fullstateWorld() : agent->world();
    const ServerParam & SP = ServerParam::i();

    if ( wm.gameMode().type() != GameMode::PlayOn )
    {
        agent->debugClient().addMessage( "CancelChainHold" );
        dlog.addText( Logger::TEAM,
                __FILE__" (Bhv_ChainAction) cancel hold" );
        return false;
    }

    if ( wm.ball().pos().x < -SP.pitchHalfLength() + 15.0
            && wm.ball().pos().absY() < SP.goalHalfWidth() + 8.0 )
    {
        agent->debugClient().addMessage( "ChainHold:Clear" );
        dlog.addText( Logger::TEAM,
                __FILE__" (Bhv_ChainAction) cancel hold. clear ball" );
        if(wm.opponentsFromBall().size() > 0){
            if(wm.opponentsFromBall().front()->distFromBall() < 4){
                Body_ClearBall().execute( agent );
                NeckDecisionWithBall().setNeck(agent, NeckDecisionType::chain_action);
                logChainKickDecision( wm, "clear", M_chain_graph );
                return true;
            }
        }
    }

    agent->debugClient().addMessage( "hold" );
    dlog.addText( Logger::TEAM,
            __FILE__" (Bhv_ChainAction) hold" );

    Vector2D face = hold_body_face(wm);
    static int last_time_keep_in_target = 0;
    if(wm.interceptTable().opponentStep() > 2 && wm.time().cycle() > last_time_keep_in_target + 1){
        last_time_keep_in_target = wm.time().cycle();
        Vector2D self_next = wm.self().inertiaPoint(1);
        Vector2D target = self_next + Vector2D::polar2vector(0.3,(self_next - face).th());
        if(Body_HoldBall2008(true,face, target).execute( agent )){
            NeckDecisionWithBall().setNeck(agent, NeckDecisionType::chain_action);
            logChainKickDecision( wm, "hold", M_chain_graph );
            return true;
        }
    }else{
        if(Body_HoldBall2008(true,face).execute( agent )){
            NeckDecisionWithBall().setNeck(agent, NeckDecisionType::chain_action);
            logChainKickDecision( wm, "hold", M_chain_graph );
            return true;
        }
    }


    static int holdballtime = wm.time().cycle();
    static int stopballtime = 0;
    if(wm.interceptTable().opponentStep() > 2){
        if(holdballtime > stopballtime + 1){
            if(wm.ball().inertiaPoint(1).dist(wm.self().inertiaPoint(1)) < wm.self().playerTypePtr()->kickableArea() - 0.5){
                doTurnToForward(agent);
                agent->setNeckAction( new Neck_ScanField() );
                logChainKickDecision( wm, "chain_turn_forward", M_chain_graph );
                return true;
            }else{
                Body_StopBall().execute(agent);
                stopballtime = holdballtime;
                NeckDecisionWithBall().setNeck(agent, NeckDecisionType::chain_action);
                logChainKickDecision( wm, "hold", M_chain_graph );
                return true;
            }
        }
    }

    if(wm.interceptTable().opponentStep() > 3){
        Body_StopBall().execute(agent);
    }
    else if(holdballtime+1 == wm.time().cycle())
    {
        Body_StopBall().execute(agent);
    }else{
        holdballtime = wm.time().cycle();
        Body_HoldBall().execute( agent );
    }
    NeckDecisionWithBall().setNeck(agent, NeckDecisionType::chain_action);
    logChainKickDecision( wm, "hold", M_chain_graph );
    return true;
}


/*-------------------------------------------------------------------*/
/*!

 */
Vector2D Bhv_ChainAction::hold_body_face(const WorldModel & wm){
	Vector2D ballpos = wm.ball().inertiaPoint(1);
	if(ballpos.x < -10){
		return Vector2D(0,0);
	}else if(ballpos.x < 30){
		if(ballpos.x > wm.offsideLineX() - 10.0){
			if(ballpos.y > 0){
				return Vector2D(ballpos.x,ballpos.y -10);
			}else{
				return Vector2D(ballpos.x,ballpos.y +10);
			}
		}else{
			return Vector2D(wm.offsideLineX(),0);
		}
	}else{
		if(ballpos.x > 40 && ballpos.absY() > 25){
			if(ballpos.y > 0){
				return Vector2D(35,20);
			}else{
				return Vector2D(35,-20);
			}
		}else if(ballpos.x < 40){
			return Vector2D(43,0);
		}else if(ballpos.absY() > 10){
			return Vector2D(47,0);
		}else{
			return Vector2D(52,0);
		}
	}
}
bool
Bhv_ChainAction::doTurnToForward( PlayerAgent * agent )
{
	const WorldModel &wm = OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE ? agent->fullstateWorld() : agent->world();

	if ( wm.gameMode().type() != GameMode::PlayOn )
	{
		return false;
	}

	Vector2D face_point( 42.0, 0.0 );

	const double body_angle_diff = ( ( face_point - wm.self().pos() ).th() - wm.self().body() ).abs();
	if ( body_angle_diff < 110.0 )
	{
		dlog.addText( Logger::TEAM,
				__FILE__" (doTurnToForward) already facing the forward direction. angle_diff=%.1f",
				body_angle_diff );
		return false;
	}

	dlog.addText( Logger::TEAM,
			__FILE__" (doTurnToForward) angle_diff=%.1f. try turn",
			body_angle_diff );

	// const double opponent_dist_thr = ( wm.self().pos().x > ServerParam::i().theirPenaltyAreaLineX() - 2.0
	//                                    && wm.self().pos().absY() > ServerParam::i().goalHalfWidth()
	//                                    ? 2.7
	//                                    : 4.0 );
	const double opponent_dist_thr = 4.0;

    for ( PlayerObject::Cont::const_iterator o = wm.opponentsFromSelf().begin(),
            end = wm.opponentsFromSelf().end();
        o != end;
        ++o )
    {
		double dist = (*o)->distFromSelf();
		dist -= bound( 0, (*o)->posCount(), 3 ) * (*o)->playerTypePtr()->realSpeedMax();

		if ( dist < opponent_dist_thr )
		{
			dlog.addText( Logger::TEAM,
					__FILE__" (doTurnToForward) exist opponent" );
			return false;
		}

		if ( dist > 10.0 )
		{
			break;
		}
	}

	// TODO: find the best scan target angle
	face_point.y = wm.self().pos().y * 0.5;


	double kickable2 = std::pow( wm.self().playerType().kickableArea()
			- wm.self().vel().r() * ServerParam::i().playerRand()
			- wm.ball().vel().r() * ServerParam::i().ballRand()
			- 0.2,
			2 );

	Vector2D self_pos = wm.self().pos();
	Vector2D ball_pos = wm.ball().pos();
	Vector2D self_next = wm.self().pos() + wm.self().vel();
	Vector2D ball_next = wm.ball().pos() + wm.ball().vel();
	double dif = (wm.self().body() - (ball_pos - self_pos).th()).abs();
	if(dif > 180)dif = 360 - dif;
	double dif_next = ((face_point-self_next).th() - (ball_next- self_next).th()).abs();
	if(dif_next > 180)dif_next = 360 - dif_next;
	if ( self_next.dist2( ball_next ) < kickable2 && self_next.dist2( ball_next ) < self_pos.dist2(ball_pos) + 0.2 && dif_next < dif + 10.0)
	{
        if (!Body_GoToPoint(face_point, 1.0, ServerParam::i().maxDashPower()).doBiTurn(agent))
		    Body_TurnToPoint( face_point ).execute( agent );
		agent->setNeckAction( new Neck_ScanField() );
		return true;
	}
	return false;

	//	Vector2D ball_vel = getKeepBallVel( agent->world() );
	//
	//	if ( ! ball_vel.isValid() )
	//	{
	//		dlog.addText( Logger::TEAM,
	//				__FILE__": (doKeepBall) no candidate." );
	//
	//		return false;
	//	}
	//
	//
	// perform first kick
	//

	//	Vector2D kick_accel = ball_vel - wm.ball().vel();
	//	double kick_power = kick_accel.r() / wm.self().kickRate();
	//	AngleDeg kick_angle = kick_accel.th() - wm.self().body();
	//
	//	dlog.addText( Logger::TEAM,
	//			__FILE__": (doTurnToForward) "
	//			" ballVel=(%.2f %.2f)"
	//			" kickPower=%.1f kickAngle=%.1f",
	//			ball_vel.x, ball_vel.y,
	//			kick_power,
	//			kick_angle.degree() );
	//
	//	if ( kick_power > ServerParam::i().maxPower() )
	//	{
	//		dlog.addText( Logger::TEAM,
	//				__FILE__": (doTurnToForward) over kick power" );
	//		Body_HoldBall( true,
	//				face_point ).execute( agent );
	//		agent->setNeckAction( new Neck_ScanField() );
	//	}
	//	else
	//	{
	//		agent->doKick( kick_power, kick_angle );
	//		agent->setNeckAction( new Neck_ScanField() );
	//	}
	//
	//	agent->debugClient().addMessage( "Chain:Turn:Keep" );
	//	agent->debugClient().setTarget( face_point );
	//
	//	//
	//	// set turn intention
	//	//
	//
	//	dlog.addText( Logger::TEAM,
	//			__FILE__": (doTurnToFoward) register intention" );
	//	agent->setIntention( new IntentionTurnTo( face_point ) );

	return true;
}

/*-------------------------------------------------------------------*/
/*!

 */
Vector2D
Bhv_ChainAction::getKeepBallVel( const WorldModel & wm )
{
	static GameTime s_update_time( 0, 0 );
	static Vector2D s_best_ball_vel( 0.0, 0.0 );

	if ( s_update_time == wm.time() )
	{
		return s_best_ball_vel;
	}
	s_update_time = wm.time();

	//
	//
	//

	const int ANGLE_DIVS = 12;

	const ServerParam & SP = ServerParam::i();
	const PlayerType & ptype = wm.self().playerType();
	const double collide_dist2 = std::pow( ptype.playerSize()
			+ SP.ballSize(),
			2 );
	const double keep_dist = ptype.playerSize()
        																+ ptype.kickableMargin() * 0.5
																		+ ServerParam::i().ballSize();

	const Vector2D next_self_pos
	= wm.self().pos() + wm.self().vel();
	const Vector2D next2_self_pos
	= next_self_pos
	+ wm.self().vel() * ptype.playerDecay();

	//
	// create keep target point
	//

	Vector2D best_ball_vel = Vector2D::INVALIDATED;
	int best_opponent_step = 0;
	double best_ball_speed = 1000.0;


	for ( int a = 0; a < ANGLE_DIVS; ++a )
	{
		Vector2D keep_pos
		= next2_self_pos
		+ Vector2D::from_polar( keep_dist,
				360.0/ANGLE_DIVS * a );
		if ( keep_pos.absX() > SP.pitchHalfLength() - 0.2
				|| keep_pos.absY() > SP.pitchHalfWidth() - 0.2 )
		{
			continue;
		}

		Vector2D ball_move = keep_pos - wm.ball().pos();
		double ball_speed = ball_move.r() / ( 1.0 + SP.ballDecay() );

		Vector2D max_vel
		= KickTable::calc_max_velocity( ball_move.th(),
				wm.self().kickRate(),
				wm.ball().vel() );
		if ( max_vel.r2() < std::pow( ball_speed, 2 ) )
		{
			continue;
		}

		Vector2D ball_next_next = keep_pos;

		Vector2D ball_vel = ball_move.setLengthVector( ball_speed );
		Vector2D ball_next = wm.ball().pos() + ball_vel;

		if ( next_self_pos.dist2( ball_next ) < collide_dist2 )
		{
			ball_next_next = ball_next;
			ball_next_next += ball_vel * ( SP.ballDecay() * -0.1 );
		}

#ifdef DEBUG_PRINT
		dlog.addText( Logger::TEAM,
				__FILE__": (getKeepBallVel) %d: ball_move th=%.1f speed=%.2f max=%.2f",
				a,
				ball_move.th().degree(),
				ball_speed,
				max_vel.r() );
		dlog.addText( Logger::TEAM,
				__FILE__": __ ball_next=(%.2f %.2f) ball_next2=(%.2f %.2f)",
				ball_next.x, ball_next.y,
				ball_next_next.x, ball_next_next.y );
#endif

		//
		// check opponent
		//

		int min_step = 1000;
		for ( PlayerObject::Cont::const_iterator o = wm.opponentsFromSelf().begin(),
				end = wm.opponentsFromSelf().end();
			o != end;
			++o )
		{
			if ( (*o)->distFromSelf() > 10.0 )
			{
				break;
			}

			int o_step = FieldAnalyzer::predict_player_reach_cycle( *o,
					ball_next_next,
					(*o)->playerTypePtr()->kickableArea(),
					0.0, // penalty distance
					1, // body count thr
					1, // default turn step
					0, // wait cycle
					true );

			if ( o_step <= 0 )
			{
				break;
			}

			if ( o_step < min_step )
			{
				min_step = o_step;
			}
		}
#ifdef DEBUG_PRINT
		dlog.addText( Logger::TEAM,
				__FILE__": (getKeepBallVel) %d: keepPos=(%.2f %.2f)"
				" ballNext2=(%.2f %.2f) ballVel=(%.2f %.2f) speed=%.2f o_step=%d",
				a,
				keep_pos.x, keep_pos.y,
				ball_next_next.x, ball_next_next.y,
				ball_vel.x, ball_vel.y,
				ball_speed,
				min_step );
#endif
		if ( min_step > best_opponent_step )
		{
			best_ball_vel = ball_vel;
			best_opponent_step = min_step;
			best_ball_speed = ball_speed;
		}
		else if ( min_step == best_opponent_step )
		{
			if ( best_ball_speed > ball_speed )
			{
				best_ball_vel = ball_vel;
				best_opponent_step = min_step;
				best_ball_speed = ball_speed;
			}
		}
	}

	s_best_ball_vel = best_ball_vel;
	return s_best_ball_vel;
}
