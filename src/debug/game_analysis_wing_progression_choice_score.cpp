#include "game_analysis_wing_progression_choice_score.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <vector>

namespace {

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
eligibleCarrier( const rcsc::WorldModel & wm )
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

const char *
passTypeFromDescription( const char * description )
{
    if ( ! description || description[0] == '\0' )
    {
        return "unknown";
    }
    if ( std::strstr( description, "through" ) ) return "through";
    if ( std::strstr( description, "lead" ) ) return "lead";
    if ( std::strstr( description, "direct" ) ) return "direct";
    return "other";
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

bool
isCentralOrHalfLane( const char * lane )
{
    return std::strcmp( lane, "center" ) == 0
           || std::strcmp( lane, "half_space" ) == 0;
}

struct ActionScoreDetail {
    const char * action_type = "";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    int receiver_unum = 0;
    const char * pass_type = "";
    double score = -1.0e10;
    double base_field_score = -1.0e10;
    double danger_eval = 0.0;
    double danger_penalty = 0.0;
    int action_danger = 0;
    int spend_time = 0;
    bool safe_with_noise = false;
    int normalized_intercept_margin = 0;
    double receiver_mark_dist = -1.0;
    double target_dist_to_goal = -1.0;
    double target_abs_y = -1.0;
    double target_x_gain = -1.0e10;
    const char * target_lane = "unknown";
    double expected_delta_dist_to_goal = 0.0;
    double expected_delta_abs_y = 0.0;
    double pre_scale_score = -1.0e10;
    double spend_penalty = 0.0;
    double intercept_scale = 1.0;
};

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

void
fillActionScoreDetail( const rcsc::WorldModel & wm,
                       const rcsc::Vector2D & carrier_pos,
                       const double carrier_dist,
                       const double carrier_abs_y,
                       const ActionChainFirstStepCandidate & row,
                       const bool danger_evaluation_enabled,
                       ActionScoreDetail & out )
{
    const CooperativeAction & action = row.pair.action();
    const GameAnalysisCandidateScoreBreakdown breakdown
        = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                    row.pair,
                                                    danger_evaluation_enabled );
    const rcsc::Vector2D target = action.targetPoint();

    out.action_type = categoryString( action.category() );
    out.target = target;
    out.score = row.evaluation;
    out.base_field_score = breakdown.field.total;
    out.danger_eval = breakdown.raw_danger_eval;
    out.danger_penalty = breakdown.danger_eval_penalty;
    out.action_danger = breakdown.action_danger;
    out.spend_time = static_cast< int >( row.pair.state().spendTime() );
    out.safe_with_noise = breakdown.safe_with_noise;
    out.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
    out.pre_scale_score = breakdown.pre_scale_score;
    out.spend_penalty = breakdown.spend_penalty;
    out.intercept_scale = breakdown.intercept_scale;

    if ( action.category() == CooperativeAction::Pass )
    {
        out.receiver_unum = action.targetPlayerUnum();
        out.pass_type = passTypeFromDescription( action.description() );
    }

    if ( target.isValid() )
    {
        out.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
        out.target_abs_y = std::fabs( target.y );
        out.target_x_gain = target.x - carrier_pos.x;
        out.target_lane = gameAnalysisAttackLaneFromPos( target );
        out.expected_delta_dist_to_goal = carrier_dist - out.target_dist_to_goal;
        out.expected_delta_abs_y = carrier_abs_y - out.target_abs_y;

        if ( action.category() == CooperativeAction::Pass && out.receiver_unum > 0 )
        {
            GameAnalysisKickDecisionRecord recv;
            gameAnalysisFillPassReceiver( wm,
                                          out.receiver_unum,
                                          target,
                                          recv );
            out.receiver_mark_dist = recv.receiver_nearest_opp_dist;
        }
    }
}

void
writeActionScoreDetail( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                        const char * key,
                        const ActionScoreDetail & d )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "action_type" ); writer.String( d.action_type );
    if ( d.target.isValid() )
    {
        writeVec2( writer, "target", d.target );
    }
    if ( d.receiver_unum > 0 )
    {
        writer.Key( "receiver_unum" ); writer.Int( d.receiver_unum );
    }
    if ( d.pass_type[0] != '\0' )
    {
        writer.Key( "pass_type" ); writer.String( d.pass_type );
    }
    writer.Key( "score" ); writer.Double( d.score );
    writer.Key( "base_field_score" ); writer.Double( d.base_field_score );
    writer.Key( "danger_eval" ); writer.Double( d.danger_eval );
    writer.Key( "danger_penalty" ); writer.Double( d.danger_penalty );
    writer.Key( "action_danger" ); writer.Int( d.action_danger );
    writer.Key( "spend_time" ); writer.Int( d.spend_time );
    writer.Key( "spend_penalty" ); writer.Double( d.spend_penalty );
    writer.Key( "pre_scale_score" ); writer.Double( d.pre_scale_score );
    writer.Key( "safe_with_noise" ); writer.Bool( d.safe_with_noise );
    writer.Key( "normalized_intercept_margin" ); writer.Int( d.normalized_intercept_margin );
    writer.Key( "intercept_scale" ); writer.Double( d.intercept_scale );
    if ( d.receiver_mark_dist >= 0.0 )
    {
        writer.Key( "receiver_mark_dist" ); writer.Double( d.receiver_mark_dist );
    }
    if ( d.target_dist_to_goal >= 0.0 )
    {
        writer.Key( "target_dist_to_goal" ); writer.Double( d.target_dist_to_goal );
        writer.Key( "target_abs_y" ); writer.Double( d.target_abs_y );
        writer.Key( "target_x_gain" ); writer.Double( d.target_x_gain );
        writer.Key( "target_lane" ); writer.String( d.target_lane );
        writer.Key( "expected_delta_dist_to_goal" ); writer.Double( d.expected_delta_dist_to_goal );
        writer.Key( "expected_delta_abs_y" ); writer.Double( d.expected_delta_abs_y );
    }
    writer.EndObject();
}

const char *
classifyLossReason( const ActionScoreDetail & selected,
                    const ActionScoreDetail & best_pass,
                    const bool has_safe_pass )
{
    if ( ! has_safe_pass )
    {
        return "unknown";
    }
    if ( selected.action_type && std::strcmp( selected.action_type, "dribble" ) != 0 )
    {
        if ( selected.receiver_unum == 10 || selected.receiver_unum == 11 )
        {
            return "pass_candidate_exists_safe_and_selected";
        }
        return "unknown";
    }

    const double score_gap = selected.score - best_pass.score;
    if ( score_gap <= 1.0e-6 )
    {
        return "unknown";
    }

    const double base_delta = selected.base_field_score - best_pass.base_field_score;
    const double danger_delta = selected.danger_eval - best_pass.danger_eval;
    const double spend_delta = selected.spend_time - best_pass.spend_time;
    const double margin_delta
        = static_cast< double >( selected.normalized_intercept_margin )
          - static_cast< double >( best_pass.normalized_intercept_margin );
    const double mark_delta
        = ( selected.receiver_mark_dist >= 0.0 && best_pass.receiver_mark_dist >= 0.0
            ? selected.receiver_mark_dist - best_pass.receiver_mark_dist
            : 0.0 );
    const double progress_delta
        = selected.expected_delta_dist_to_goal - best_pass.expected_delta_dist_to_goal;

    if ( base_delta > 2.0 && base_delta >= score_gap * 0.5 )
    {
        return "lower_base_field_score";
    }
    if ( danger_delta < -0.5 )
    {
        return "higher_danger";
    }
    if ( spend_delta > 0 )
    {
        return "higher_spend_time";
    }
    if ( margin_delta < -1 )
    {
        return "lower_safety_margin";
    }
    if ( mark_delta < -1.0 )
    {
        return "receiver_more_marked";
    }
    if ( progress_delta < -0.5 )
    {
        return "less_progress";
    }
    if ( ! isCentralOrHalfLane( best_pass.target_lane ) )
    {
        return "pass_not_central_enough";
    }
    if ( base_delta > 0.5 && score_gap > 5.0 )
    {
        return "selected_dribble_score_outlier";
    }
    return "lower_base_field_score";
}

bool
isLateralNoGainDribble( const ActionScoreDetail & dribble )
{
    return dribble.expected_delta_dist_to_goal < 0.3
           && std::fabs( dribble.expected_delta_abs_y ) < 1.0
           && std::strcmp( dribble.target_lane, "wing" ) == 0;
}

} // namespace

void
gameAnalysisLogWingProgressionChoiceScore( const rcsc::WorldModel & wm,
                                           const char * selected_action,
                                           const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    bool has_pass_to_91011 = false;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() != CooperativeAction::Pass )
        {
            continue;
        }
        const int recv = action.targetPlayerUnum();
        if ( recv == 10 || recv == 11 )
        {
            has_pass_to_91011 = true;
            break;
        }
    }
    if ( ! has_pass_to_91011 )
    {
        return;
    }

    const char * sel_str = selected_action ? selected_action : "";
    if ( std::strcmp( sel_str, "dribble" ) != 0
         && std::strcmp( sel_str, "pass" ) != 0
         && std::strcmp( sel_str, "hold" ) != 0 )
    {
        return;
    }

    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier_pos );
    const double carrier_abs_y = carrier_pos.absY();
    const CooperativeAction & selected_action_obj = graph.getFirstAction();
    const bool danger_enabled = graph.dangerEvaluationEnabled();

    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       selected_action_obj );
    if ( ! selected_row )
    {
        return;
    }

    ActionScoreDetail selected_detail;
    fillActionScoreDetail( wm,
                           carrier_pos,
                           carrier_dist,
                           carrier_abs_y,
                           *selected_row,
                           danger_enabled,
                           selected_detail );

    const ActionChainFirstStepCandidate * best_safe_pass_row = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() != CooperativeAction::Pass )
        {
            continue;
        }
        const int recv = action.targetPlayerUnum();
        if ( recv != 10 && recv != 11 )
        {
            continue;
        }
        if ( ! action.safeWithNoise() || action.danger() > 0 )
        {
            continue;
        }
        if ( ! best_safe_pass_row || it->evaluation > best_safe_pass_row->evaluation )
        {
            best_safe_pass_row = &( *it );
        }
    }

    ActionScoreDetail best_pass_detail;
    bool has_safe_pass = false;
    if ( best_safe_pass_row )
    {
        has_safe_pass = true;
        fillActionScoreDetail( wm,
                               carrier_pos,
                               carrier_dist,
                               carrier_abs_y,
                               *best_safe_pass_row,
                               danger_enabled,
                               best_pass_detail );
    }

    const double score_gap
        = ( has_safe_pass
            ? selected_detail.score - best_pass_detail.score
            : 0.0 );

    const char * loss_reason
        = classifyLossReason( selected_detail, best_pass_detail, has_safe_pass );

    const bool lateral_no_gain
        = ( std::strcmp( selected_detail.action_type, "dribble" ) == 0
            && isLateralNoGainDribble( selected_detail ) );

    const bool pass_forward_safe
        = ( has_safe_pass
            && best_pass_detail.target.isValid()
            && best_pass_detail.target.x > carrier_pos.x + 0.5 );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_progression_choice_score" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "dist_to_goal" ); writer.Double( carrier_dist );
    writer.Key( "abs_y" ); writer.Double( carrier_abs_y );
    writer.Key( "lane" ); writer.String( "wing" );
    writer.Key( "selected_action" ); writer.String( sel_str );
    writer.Key( "has_safe_pass_to_10_11" ); writer.Bool( has_safe_pass );
    writer.Key( "pass_to_10_11_candidate_count" );
    int pass_count = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass )
        {
            const int recv = action.targetPlayerUnum();
            if ( recv == 10 || recv == 11 )
            {
                ++pass_count;
            }
        }
    }
    writer.Int( pass_count );

    writeActionScoreDetail( writer, "selected", selected_detail );
    if ( has_safe_pass )
    {
        writeActionScoreDetail( writer, "best_safe_pass_10_11", best_pass_detail );
    }

    writer.Key( "deltas" );
    writer.StartObject();
    writer.Key( "score_gap" ); writer.Double( score_gap );
    if ( has_safe_pass )
    {
        writer.Key( "base_score_delta" );
        writer.Double( selected_detail.base_field_score - best_pass_detail.base_field_score );
        writer.Key( "danger_delta" );
        writer.Double( selected_detail.danger_eval - best_pass_detail.danger_eval );
        writer.Key( "spend_time_delta" );
        writer.Int( selected_detail.spend_time - best_pass_detail.spend_time );
        writer.Key( "safety_margin_delta" );
        writer.Int( selected_detail.normalized_intercept_margin
                    - best_pass_detail.normalized_intercept_margin );
        writer.Key( "receiver_mark_dist_delta" );
        writer.Double( selected_detail.receiver_mark_dist - best_pass_detail.receiver_mark_dist );
        writer.Key( "dist_to_goal_delta" );
        writer.Double( selected_detail.target_dist_to_goal - best_pass_detail.target_dist_to_goal );
        writer.Key( "abs_y_delta" );
        writer.Double( selected_detail.target_abs_y - best_pass_detail.target_abs_y );
        writer.Key( "x_gain_delta" );
        writer.Double( selected_detail.target_x_gain - best_pass_detail.target_x_gain );
    }
    writer.EndObject();

    writer.Key( "probable_loss_reason" );
    writer.String( loss_reason );

    writer.Key( "counterfactuals" );
    writer.StartObject();
    if ( has_safe_pass )
    {
        writer.Key( "would_choose_pass_if_bonus_safe_forward_10_11_plus_1" );
        writer.Bool( pass_forward_safe
                     && ( best_pass_detail.score + 1.0 > selected_detail.score ) );
        writer.Key( "would_choose_pass_if_bonus_safe_forward_10_11_plus_2" );
        writer.Bool( pass_forward_safe
                     && ( best_pass_detail.score + 2.0 > selected_detail.score ) );
        const bool half_space_recv = isCentralOrHalfLane( best_pass_detail.target_lane );
        writer.Key( "would_choose_pass_if_bonus_half_space_receiver_plus_1" );
        writer.Bool( half_space_recv
                     && ( best_pass_detail.score + 1.0 > selected_detail.score ) );
    }
    writer.Key( "would_choose_pass_if_penalize_lateral_dribble_no_gain_minus_1" );
    writer.Bool( lateral_no_gain && has_safe_pass
                 && ( selected_detail.score - 1.0 < best_pass_detail.score ) );
    writer.Key( "would_choose_pass_if_penalize_lateral_dribble_no_gain_minus_2" );
    writer.Bool( lateral_no_gain && has_safe_pass
                 && ( selected_detail.score - 2.0 < best_pass_detail.score ) );
    writer.EndObject();

    if ( std::strcmp( selected_detail.action_type, "dribble" ) == 0
         && selected_detail.target.isValid() )
    {
        writer.Key( "dribble_diag" );
        writer.StartObject();
        writer.Key( "improves_dist_to_goal" );
        writer.Bool( selected_detail.expected_delta_dist_to_goal > 0.3 );
        writer.Key( "improves_abs_y" );
        writer.Bool( selected_detail.expected_delta_abs_y > 0.3 );
        writer.Key( "target_still_wing" );
        writer.Bool( std::strcmp( selected_detail.target_lane, "wing" ) == 0 );
        writer.Key( "lateral_no_gain" );
        writer.Bool( lateral_no_gain );
        const char * dribble_class = "unknown";
        if ( lateral_no_gain )
        {
            dribble_class = "lateral_no_gain";
        }
        else if ( selected_detail.expected_delta_dist_to_goal > 0.5
                  && std::strcmp( selected_detail.target_lane, "wing" ) != 0 )
        {
            dribble_class = "useful_progressive_dribble";
        }
        else if ( selected_detail.expected_delta_dist_to_goal > 0.3
                  && std::strcmp( selected_detail.target_lane, "wing" ) == 0 )
        {
            dribble_class = "keeps_wing";
        }
        else if ( has_safe_pass && score_gap > 0.5 )
        {
            dribble_class = "loses_opportunity";
        }
        writer.Key( "dribble_class" );
        writer.String( dribble_class );
        writer.EndObject();
    }

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
