#include "game_analysis_p9_to_u10_escape_chain_score_audit.h"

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
eligibleP9WingCarrier( const rcsc::WorldModel & wm )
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

const char *
categoryString( const CooperativeAction::ActionCategory cat )
{
    switch ( cat )
    {
    case CooperativeAction::Pass: return "pass";
    case CooperativeAction::Dribble: return "dribble";
    case CooperativeAction::Hold: return "hold";
    case CooperativeAction::Shoot: return "shoot";
    default: return "other";
    }
}

struct CandidateDiag {
    const ActionChainFirstStepCandidate * row = 0;
    int rank = -1;
    GameAnalysisCandidateScoreBreakdown breakdown;
    SampleFieldEvaluatorComponents evaluator;
    rcsc::Vector2D ball_pos = rcsc::Vector2D::INVALIDATED;
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    int receiver_unum = 0;
    const char * lane = "unknown";
    double dist_to_goal = -1.0;
    double abs_y = -1.0;
    double ball_x_delta = -1.0e10;
    double abs_y_delta = -1.0e10;
    double dist_to_goal_delta = -1.0e10;
};

void
fillCandidateDiag( const rcsc::WorldModel & wm,
                     const ActionChainFirstStepCandidate & candidate,
                     const rcsc::Vector2D & carrier_pos,
                     const double carrier_dist,
                     const double carrier_abs_y,
                     const bool danger_enabled,
                     CandidateDiag & out )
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
    out.target = action.targetPoint();
    out.lane = gameAnalysisAttackLaneFromPos( out.ball_pos );
    out.dist_to_goal = gameAnalysisDistToGoal( wm, out.ball_pos );
    out.abs_y = out.ball_pos.absY();
    out.ball_x_delta = out.ball_pos.x - carrier_pos.x;
    out.abs_y_delta = carrier_abs_y - out.abs_y;
    out.dist_to_goal_delta = carrier_dist - out.dist_to_goal;

    if ( action.category() == CooperativeAction::Pass )
    {
        out.receiver_unum = action.targetPlayerUnum();
    }
}

void
writeEvaluatorBlock( rapidjson::Writer< rapidjson::StringBuffer > & writer,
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
    writer.Key( "shoot_bonus" ); writer.Double( ev.shoot_bonus );
    writer.Key( "shoot_self_bonus" ); writer.Double( ev.shoot_self_bonus );
    writer.Key( "raw_evaluator_score" ); writer.Double( ev.raw_total );
    writer.EndObject();
}

void
writeCandidateBlock( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                     const char * key,
                     const CandidateDiag & cd )
{
    writer.Key( key );
    writer.StartObject();
    if ( cd.row )
    {
        writer.Key( "rank" ); writer.Int( cd.rank );
        writer.Key( "action_type" );
        writer.String( categoryString( cd.row->pair.action().category() ) );
        writer.Key( "score_total" ); writer.Double( cd.row->evaluation );
        writer.Key( "added_to_chain" ); writer.Bool( true );
    }
    if ( cd.receiver_unum > 0 )
    {
        writer.Key( "receiver_unum" ); writer.Int( cd.receiver_unum );
    }
    if ( cd.target.isValid() )
    {
        writeVec2( writer, "target", cd.target );
    }
    writeVec2( writer, "result_ball_pos", cd.ball_pos );
    writer.Key( "target_lane" ); writer.String( cd.lane );
    writer.Key( "target_x" ); writer.Double( cd.ball_pos.x );
    writer.Key( "target_y" ); writer.Double( cd.ball_pos.y );
    writer.Key( "target_abs_y" ); writer.Double( cd.abs_y );
    writer.Key( "target_dist_to_goal" ); writer.Double( cd.dist_to_goal );
    writer.Key( "ball_x_delta" ); writer.Double( cd.ball_x_delta );
    writer.Key( "abs_y_delta" ); writer.Double( cd.abs_y_delta );
    writer.Key( "dist_to_goal_delta" ); writer.Double( cd.dist_to_goal_delta );
    writer.Key( "base_field_score" ); writer.Double( cd.breakdown.field.total );
    writer.Key( "field_ball_x" ); writer.Double( cd.breakdown.field.ball_x );
    writer.Key( "field_goal_distance_bonus" );
    writer.Double( cd.breakdown.field.goal_distance_bonus );
    writer.Key( "safe_with_noise" ); writer.Bool( cd.breakdown.safe_with_noise );
    writer.Key( "safe_candidate" ); writer.Bool( cd.breakdown.safe_candidate );
    writer.Key( "action_danger" ); writer.Int( cd.breakdown.action_danger );
    writer.Key( "danger_eval_penalty" ); writer.Double( cd.breakdown.danger_eval_penalty );
    writer.Key( "spend_penalty" ); writer.Double( cd.breakdown.spend_penalty );
    writer.Key( "pre_scale_score" ); writer.Double( cd.breakdown.pre_scale_score );
    writeEvaluatorBlock( writer, "evaluator", cd.evaluator );
    writer.EndObject();
}

int
rankAmongCandidates( const std::vector< ActionChainFirstStepCandidate > & candidates,
                     const ActionChainFirstStepCandidate * target )
{
    if ( ! target )
    {
        return -1;
    }
    std::vector< const ActionChainFirstStepCandidate * > sorted;
    sorted.reserve( candidates.size() );
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        sorted.push_back( &( *it ) );
    }
    std::sort( sorted.begin(), sorted.end(),
               []( const ActionChainFirstStepCandidate * a,
                   const ActionChainFirstStepCandidate * b )
               {
                   return a->evaluation > b->evaluation;
               } );
    for ( std::size_t i = 0; i < sorted.size(); ++i )
    {
        if ( sorted[i] == target )
        {
            return static_cast< int >( i ) + 1;
        }
    }
    return -1;
}

const ActionChainFirstStepCandidate *
findU10PassAny( const ActionChainGraph & graph )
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
            return &( *it );
        }
    }
    return 0;
}

} // namespace

void
gameAnalysisLogP9ToU10EscapeChainScoreAudit( const rcsc::WorldModel & wm,
                                             const char * selected_action,
                                             const ActionChainGraph & graph )
{
    if ( ! eligibleP9WingCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }

    const ActionChainFirstStepCandidate * u10_pass = findU10PassAny( graph );
    if ( ! u10_pass || ! u10_pass->pair.action().safeWithNoise() )
    {
        return;
    }

    const bool danger_enabled = graph.dangerEvaluationEnabled();
    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier_pos );
    const double carrier_abs_y = carrier_pos.absY();

    const CooperativeAction & selected_obj = graph.getFirstAction();
    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       selected_obj );

    CandidateDiag pass_diag;
    fillCandidateDiag( wm, *u10_pass, carrier_pos, carrier_dist, carrier_abs_y,
                       danger_enabled, pass_diag );
    pass_diag.rank = rankAmongCandidates( graph.firstStepCandidates(), u10_pass );

    CandidateDiag selected_diag;
    if ( selected_row )
    {
        fillCandidateDiag( wm, *selected_row, carrier_pos, carrier_dist, carrier_abs_y,
                           danger_enabled, selected_diag );
        selected_diag.rank = rankAmongCandidates( graph.firstStepCandidates(), selected_row );
    }

    const rcsc::AbstractPlayerObject * u10 = wm.ourPlayer( 10 );
    const rcsc::Vector2D u10_pos = u10 ? u10->pos() : rcsc::Vector2D::INVALIDATED;
    const char * u10_lane = u10_pos.isValid()
        ? gameAnalysisAttackLaneFromPos( u10_pos )
        : "unknown";

    const rcsc::Vector2D pass_target = u10_pass->pair.action().targetPoint();
    const bool pass_selected = selected_obj.category() == CooperativeAction::Pass
        && selected_obj.targetPlayerUnum() == 10;

    const char * sel_lane = selected_diag.lane;
    const bool selected_wing_dribble
        = selected_obj.category() == CooperativeAction::Dribble
        && std::strcmp( sel_lane, "wing" ) == 0;
    const bool selected_keeps_wing = std::strcmp( sel_lane, "wing" ) == 0;
    const bool selected_center_hs = isCentralOrHalfLane( sel_lane );

    double score_gap = -1.0e10;
    if ( selected_row )
    {
        score_gap = selected_row->evaluation - u10_pass->evaluation;
    }

    bool presupport_active = false;
    int presupport_anchor = -1;
    rcsc::Vector2D presupport_target = rcsc::Vector2D::INVALIDATED;
    bool presupport_reached = false;
    int presupport_cycles_to_reach = -1;
    unsigned presupport_logged = 0;
    int presupport_p9_carrier = -1;
    bool presupport_handoff = false;
    GameAnalysisLogger::i().readPreSupportU10SharedState(
        wm,
        presupport_active,
        presupport_anchor,
        presupport_target,
        presupport_reached,
        presupport_cycles_to_reach,
        presupport_logged,
        presupport_p9_carrier,
        presupport_handoff );

    const Setting * setting = Setting::i();
    const double slot_dx = setting && setting->mOffensiveMove
        ? setting->mOffensiveMove->mP9HalfSpaceSupportU10SlotDx
        : 0.0;
    const double slot_inward = setting && setting->mOffensiveMove
        ? setting->mOffensiveMove->mP9HalfSpaceSupportU10SlotInward
        : 0.0;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "p9_to_u10_escape_chain_score_audit" );
    writer.Key( "cycle" ); writer.Int( wm.time().cycle() );
    writer.Key( "unum" ); writer.Int( wm.self().unum() );
    writeVec2( writer, "p9_pos", carrier_pos );
    if ( u10_pos.isValid() )
    {
        writeVec2( writer, "u10_pos", u10_pos );
    }
    writer.Key( "u10_lane" ); writer.String( u10_lane );
    writer.Key( "p9_dist_to_goal" ); writer.Double( carrier_dist );
    writer.Key( "u10_slot_dx" ); writer.Double( slot_dx );
    writer.Key( "u10_slot_inward" ); writer.Double( slot_inward );
    writer.Key( "presupport_active" ); writer.Bool( presupport_active );
    writer.Key( "presupport_anchor_cycle" ); writer.Int( presupport_anchor );
    if ( presupport_target.isValid() )
    {
        writeVec2( writer, "presupport_target", presupport_target );
    }

    writer.Key( "pass_generated" ); writer.Bool( true );
    writer.Key( "pass_safe" ); writer.Bool( true );
    writer.Key( "pass_selected" ); writer.Bool( pass_selected );
    writeVec2( writer, "ball_pos", wm.ball().pos() );
    if ( pass_target.isValid() )
    {
        writeVec2( writer, "target_pos", pass_target );
        writeVec2( writer, "pass_target_pos", pass_target );
    }
    writer.Key( "pass_rank" ); writer.Int( pass_diag.rank );
    writer.Key( "pass_score" ); writer.Double( u10_pass->evaluation );
    if ( selected_row )
    {
        writer.Key( "selected_score" ); writer.Double( selected_row->evaluation );
    }
    writer.Key( "receiver_cycle" );
    writer.Int( u10_pass->pair.action().M_generator_receiver_step );
    writer.Key( "ball_x_gap" );
    writer.Double( selected_diag.ball_pos.x - pass_diag.ball_pos.x );
    writeCandidateBlock( writer, "p9_to_u10", pass_diag );

    writer.Key( "selected_action_type" );
    writer.String( selected_action ? selected_action : categoryString( selected_obj.category() ) );
    if ( selected_row )
    {
        writeCandidateBlock( writer, "selected", selected_diag );
    }
    writer.Key( "score_gap" ); writer.Double( score_gap );
    writer.Key( "selected_wing_dribble" ); writer.Bool( selected_wing_dribble );
    writer.Key( "selected_keeps_ball_in_wing" ); writer.Bool( selected_keeps_wing );
    writer.Key( "selected_moves_to_center_or_half_space" ); writer.Bool( selected_center_hs );

    writer.Key( "score_component_gap" );
    writer.StartObject();
    writer.Key( "ball_x_term" );
    writer.Double( selected_diag.evaluator.ball_x_term - pass_diag.evaluator.ball_x_term );
    writer.Key( "dist_goal_term" );
    writer.Double( selected_diag.evaluator.dist_goal_term - pass_diag.evaluator.dist_goal_term );
    writer.Key( "out_channel" );
    writer.Double( selected_diag.evaluator.out_channel_bonus
                   - pass_diag.evaluator.out_channel_bonus );
    writer.Key( "goal_line" );
    writer.Double( selected_diag.evaluator.goal_line_bonus
                   - pass_diag.evaluator.goal_line_bonus );
    writer.Key( "shoot_bonus" );
    writer.Double( selected_diag.evaluator.shoot_bonus - pass_diag.evaluator.shoot_bonus );
    writer.Key( "shoot_self_bonus" );
    writer.Double( selected_diag.evaluator.shoot_self_bonus
                   - pass_diag.evaluator.shoot_self_bonus );
    writer.Key( "base_field_score" );
    writer.Double( selected_diag.breakdown.field.total - pass_diag.breakdown.field.total );
    writer.Key( "chain_score" ); writer.Double( score_gap );
    writer.EndObject();

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
