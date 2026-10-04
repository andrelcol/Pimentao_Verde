#include "game_analysis_wing_dribble_vs_support_pass_score.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../sample_field_evaluator_diagnostic.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr double MARK_DIST_THRESHOLD = 5.0;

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

bool
isCentralOrHalfLane( const char * lane )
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
    writer.Key( "x" ); writer.Double( v.x );
    writer.Key( "y" ); writer.Double( v.y );
    writer.EndObject();
}

struct FinalStateDiag {
    const ActionChainFirstStepCandidate * row = 0;
    GameAnalysisCandidateScoreBreakdown breakdown;
    SampleFieldEvaluatorComponents evaluator;
    rcsc::Vector2D ball_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D holder_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D self_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D receiver_pos = rcsc::Vector2D::INVALIDATED;
    int receiver_unum = 0;
    const char * lane = "unknown";
    double dist_to_goal = -1.0;
    double abs_y = -1.0;
    double receiver_mark_dist = -1.0;
    int normalized_intercept_margin = 0;
};

void
fillFinalState( const rcsc::WorldModel & wm,
                const ActionChainFirstStepCandidate & candidate,
                const bool danger_enabled,
                FinalStateDiag & out )
{
    out.row = &candidate;
    const PredictState & state = candidate.pair.state();
    const CooperativeAction & action = candidate.pair.action();

    out.breakdown
        = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                    candidate.pair,
                                                    danger_enabled );
    sampleFieldEvaluatorDecompose( state, wm, out.evaluator );

    out.ball_pos = state.ball().pos();
    out.self_pos = state.self().pos();
    const rcsc::AbstractPlayerObject * holder = state.ballHolder();
    if ( holder && holder->unum() > 0 )
    {
        out.holder_pos = holder->pos();
    }
    else
    {
        out.holder_pos = out.ball_pos;
    }

    if ( action.category() == CooperativeAction::Pass )
    {
        out.receiver_unum = action.targetPlayerUnum();
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( out.receiver_unum );
        if ( tm && tm->unum() == out.receiver_unum && tm->pos().isValid() )
        {
            out.receiver_pos = tm->pos();
        }
        else if ( action.targetPoint().isValid() )
        {
            out.receiver_pos = action.targetPoint();
        }
        GameAnalysisKickDecisionRecord recv;
        gameAnalysisFillPassReceiver( wm,
                                      out.receiver_unum,
                                      action.targetPoint(),
                                      recv );
        out.receiver_mark_dist = recv.receiver_nearest_opp_dist;
        out.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
    }

    out.lane = gameAnalysisAttackLaneFromPos( out.ball_pos );
    out.dist_to_goal = gameAnalysisDistToGoal( wm, out.ball_pos );
    out.abs_y = out.ball_pos.absY();
}

void
writeEvaluatorComponents( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                          const char * key,
                          const SampleFieldEvaluatorComponents & ev )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "eval_mode" ); writer.String( ev.eval_mode );
    writer.Key( "ball_x_term" ); writer.Double( ev.ball_x_term );
    writer.Key( "dist_goal_term" ); writer.Double( ev.dist_goal_term );
    writer.Key( "out_channel_bonus" ); writer.Double( ev.out_channel_bonus );
    writer.Key( "goal_line_bonus" ); writer.Double( ev.goal_line_bonus );
    writer.Key( "shoot_open_angle" ); writer.Double( ev.shoot_open_angle );
    writer.Key( "can_shoot_from" ); writer.Bool( ev.can_shoot_from );
    writer.Key( "shoot_bonus" ); writer.Double( ev.shoot_bonus );
    writer.Key( "shoot_self_bonus" ); writer.Double( ev.shoot_self_bonus );
    writer.Key( "holder_is_self" ); writer.Bool( ev.holder_is_self );
    writer.Key( "possession_owner_unum" ); writer.Int( ev.possession_owner_unum );
    writer.Key( "raw_evaluator_score" ); writer.Double( ev.raw_total );
    writer.EndObject();
}

void
writeFinalStateBlock( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                      const char * key,
                      const FinalStateDiag & st )
{
    writer.Key( key );
    writer.StartObject();
    writeVec2( writer, "final_ball_pos", st.ball_pos );
    writeVec2( writer, "final_self_pos", st.self_pos );
    writeVec2( writer, "final_holder_pos", st.holder_pos );
    if ( st.receiver_unum > 0 )
    {
        writer.Key( "receiver_unum" ); writer.Int( st.receiver_unum );
        if ( st.receiver_pos.isValid() )
        {
            writeVec2( writer, "receiver_pos", st.receiver_pos );
        }
        if ( st.receiver_mark_dist >= 0.0 )
        {
            writer.Key( "receiver_mark_dist" ); writer.Double( st.receiver_mark_dist );
        }
        writer.Key( "normalized_intercept_margin" );
        writer.Int( st.normalized_intercept_margin );
    }
    writer.Key( "final_ball_x" ); writer.Double( st.ball_pos.x );
    writer.Key( "final_abs_y" ); writer.Double( st.abs_y );
    writer.Key( "final_dist_to_goal" ); writer.Double( st.dist_to_goal );
    writer.Key( "final_lane" ); writer.String( st.lane );
    writer.Key( "chain_score" );
    writer.Double( st.row ? st.row->evaluation : -1.0e10 );
    writer.Key( "base_field_score" ); writer.Double( st.breakdown.field.total );
    writer.Key( "danger_eval" ); writer.Double( st.breakdown.raw_danger_eval );
    writer.Key( "danger_penalty" ); writer.Double( st.breakdown.danger_eval_penalty );
    writer.Key( "action_danger" ); writer.Int( st.breakdown.action_danger );
    writer.Key( "spend_time" );
    writer.Int( static_cast< int >( st.row ? st.row->pair.state().spendTime() : 0 ) );
    writer.Key( "spend_penalty" ); writer.Double( st.breakdown.spend_penalty );
    writer.Key( "pre_scale_score" ); writer.Double( st.breakdown.pre_scale_score );
    writer.Key( "safe_with_noise" ); writer.Bool( st.breakdown.safe_with_noise );
    writer.Key( "open_angle_state" );
    writer.Double( st.row ? st.row->pair.state().M_shoot_open_angle : 0.0 );
    writeEvaluatorComponents( writer, "evaluator", st.evaluator );
    writer.Key( "field_breakdown" );
    writer.StartObject();
    writer.Key( "mode" ); writer.String( st.breakdown.field.mode );
    writer.Key( "ball_x" ); writer.Double( st.breakdown.field.ball_x );
    writer.Key( "goal_distance_bonus" ); writer.Double( st.breakdown.field.goal_distance_bonus );
    writer.Key( "out_channel_bonus" ); writer.Double( st.breakdown.field.out_channel_bonus );
    writer.Key( "goal_line_bonus" ); writer.Double( st.breakdown.field.goal_line_bonus );
    writer.Key( "shoot_bonus" ); writer.Double( st.breakdown.field.shoot_bonus );
    writer.Key( "self_shoot_bonus" ); writer.Double( st.breakdown.field.self_shoot_bonus );
    writer.Key( "total" ); writer.Double( st.breakdown.field.total );
    writer.EndObject();
    writer.EndObject();
}

const char *
classifyDribbleWin( const FinalStateDiag & dribble,
                    const FinalStateDiag & pass,
                    const rcsc::WorldModel & wm )
{
    const double base_gap = dribble.breakdown.field.total - pass.breakdown.field.total;
    if ( base_gap <= 0.5 )
    {
        return "unknown";
    }

    const SampleFieldEvaluatorComponents & de = dribble.evaluator;
    const SampleFieldEvaluatorComponents & pe = pass.evaluator;

    if ( de.ball_x_term > pe.ball_x_term + 0.5 )
    {
        return "dribble_final_x_better";
    }
    if ( de.possession_owner_unum == 9 && pe.possession_owner_unum != 9 )
    {
        return "dribble_keeps_ball_owner";
    }
    if ( de.shoot_self_bonus > pe.shoot_self_bonus + 1.0 )
    {
        return "pass_loses_self_shoot_bonus";
    }
    if ( de.shoot_bonus > pe.shoot_bonus + 1.0 && de.can_shoot_from && ! pe.can_shoot_from )
    {
        return "pass_loses_self_shoot_bonus";
    }
    if ( pe.dist_goal_term + 0.5 < de.dist_goal_term
         && ! isCentralOrHalfLane( pass.lane ) )
    {
        return "pass_target_base_region_worse";
    }
    if ( pass.receiver_pos.isValid()
         && pass.receiver_pos.x < wm.self().pos().x + 1.0 )
    {
        return "pass_receiver_not_advanced_enough";
    }
    if ( pass.abs_y > wm.self().pos().absY() + 2.0
         && ! isCentralOrHalfLane( pass.lane ) )
    {
        return "pass_receiver_too_wide";
    }
    if ( de.out_channel_bonus + de.goal_line_bonus
         > pe.out_channel_bonus + pe.goal_line_bonus + 0.5 )
    {
        return "evaluator_no_support_value";
    }
    return "unknown";
}

bool
buildBestRescorePass( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & carrier_pos,
                      const double carrier_dist,
                      const double carrier_abs_y,
                      const ActionChainGraph & graph,
                      const bool danger_enabled,
                      FinalStateDiag & out )
{
    const ActionChainFirstStepCandidate * best = 0;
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
        if ( action.M_generator_opp_minus_ball_step < 1 )
        {
            continue;
        }
        const rcsc::Vector2D target = action.targetPoint();
        if ( ! target.isValid() )
        {
            continue;
        }
        GameAnalysisKickDecisionRecord recv_info;
        gameAnalysisFillPassReceiver( wm, recv, target, recv_info );
        if ( recv_info.receiver_nearest_opp_dist < MARK_DIST_THRESHOLD )
        {
            continue;
        }
        const double tgt_dist = gameAnalysisDistToGoal( wm, target );
        const char * lane = gameAnalysisAttackLaneFromPos( target );
        const double dist_improve = carrier_dist - tgt_dist;
        if ( dist_improve <= 0.0 && ! isCentralOrHalfLane( lane ) )
        {
            continue;
        }
        if ( ! best || it->evaluation > best->evaluation )
        {
            best = &( *it );
        }
    }
    if ( ! best )
    {
        return false;
    }
    fillFinalState( wm, *best, danger_enabled, out );
    return true;
}

} // namespace

void
gameAnalysisLogWingDribbleVsSupportPassScore( const rcsc::WorldModel & wm,
                                              const char * selected_action,
                                              const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }
    if ( ! selected_action || std::strcmp( selected_action, "dribble" ) != 0 )
    {
        return;
    }

    const CooperativeAction & selected_obj = graph.getFirstAction();
    if ( selected_obj.category() != CooperativeAction::Dribble )
    {
        return;
    }

    const bool danger_enabled = graph.dangerEvaluationEnabled();
    const ActionChainFirstStepCandidate * dribble_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       selected_obj );
    if ( ! dribble_row )
    {
        return;
    }

    FinalStateDiag dribble_state;
    fillFinalState( wm, *dribble_row, danger_enabled, dribble_state );

    FinalStateDiag pass_state;
    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier_pos );
    const double carrier_abs_y = carrier_pos.absY();
    if ( ! buildBestRescorePass( wm,
                                 carrier_pos,
                                 carrier_dist,
                                 carrier_abs_y,
                                 graph,
                                 danger_enabled,
                                 pass_state ) )
    {
        return;
    }

    const char * win_class = classifyDribbleWin( dribble_state, pass_state, wm );
    const double base_gap
        = dribble_state.breakdown.field.total - pass_state.breakdown.field.total;
    const double chain_gap = dribble_row->evaluation - pass_state.row->evaluation;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_dribble_vs_support_pass_score" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writer.Key( "carrier_dist_to_goal" ); writer.Double( carrier_dist );
    writer.Key( "carrier_abs_y" ); writer.Double( carrier_abs_y );
    writer.Key( "lane" ); writer.String( "wing" );
    writer.Key( "selected_score" ); writer.Double( dribble_row->evaluation );
    writer.Key( "pass_score" ); writer.Double( pass_state.row->evaluation );
    writer.Key( "base_field_score_gap" ); writer.Double( base_gap );
    writer.Key( "chain_score_gap" ); writer.Double( chain_gap );
    writer.Key( "win_classification" ); writer.String( win_class );

    writer.Key( "score_component_gap" );
    writer.StartObject();
    writer.Key( "ball_x" );
    writer.Double( dribble_state.evaluator.ball_x_term - pass_state.evaluator.ball_x_term );
    writer.Key( "dist_goal" );
    writer.Double( dribble_state.evaluator.dist_goal_term - pass_state.evaluator.dist_goal_term );
    writer.Key( "out_channel" );
    writer.Double( dribble_state.evaluator.out_channel_bonus
                   - pass_state.evaluator.out_channel_bonus );
    writer.Key( "goal_line" );
    writer.Double( dribble_state.evaluator.goal_line_bonus
                   - pass_state.evaluator.goal_line_bonus );
    writer.Key( "shoot_bonus" );
    writer.Double( dribble_state.evaluator.shoot_bonus - pass_state.evaluator.shoot_bonus );
    writer.Key( "shoot_self_bonus" );
    writer.Double( dribble_state.evaluator.shoot_self_bonus
                   - pass_state.evaluator.shoot_self_bonus );
    writer.EndObject();

    writeFinalStateBlock( writer, "dribble", dribble_state );
    writeFinalStateBlock( writer, "pass", pass_state );

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
