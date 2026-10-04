#include "game_analysis_wing_blocked_corridor_exit_choice_score.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "../chain_action/predict_state.h"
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

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10 };
constexpr int NUM_HORIZONS = 4;
constexpr double MARK_SAFE = 5.0;

struct ActionScoreDetail {
    bool valid = false;
    const char * action_type = "";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    int receiver_unum = 0;
    const char * pass_direction = "";
    double score = -1.0e10;
    double base_field_score = -1.0e10;
    double danger_eval = 0.0;
    int spend_time = 0;
    bool safe_with_noise = false;
    int normalized_intercept_margin = 0;
    double receiver_mark_dist = -1.0;
    double target_dist_to_goal = -1.0;
    double target_abs_y = -1.0;
    const char * target_lane = "unknown";
    double delta_dist_to_goal = 0.0;
    double delta_abs_y = 0.0;
    double nearest_opponent_dist = -1.0;
    int chain_length = 0;
    rcsc::Vector2D predicted_ball_pos = rcsc::Vector2D::INVALIDATED;
    double predicted_ball_x = -1.0e10;
    double predicted_abs_y = -1.0e10;
};

struct HorizonSnap {
    int horizon = 0;
    int cycle = -1;
    bool recorded = false;
    bool possession_kept = false;
    bool kickable = false;
    bool dist_improved = false;
    bool abs_y_improved = false;
    bool left_wing = false;
    bool lost_possession = false;
    bool bucket_35_45 = false;
    bool bucket_30_35 = false;
    bool bucket_17_30 = false;
};

struct PendingChoice {
    int anchor_cycle = -1;
    double anchor_ball_dist = -1.0;
    double anchor_abs_y = -1.0;
    ActionScoreDetail selected;
    ActionScoreDetail recycle;
    ActionScoreDetail inside;
    char probable_reason[48];
    HorizonSnap horizons[NUM_HORIZONS];
};

std::vector< PendingChoice > s_pending;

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
nearestOpponent( const rcsc::WorldModel & wm, const rcsc::Vector2D & point )
{
    double best = -1.0;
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
        }
    }
    return best;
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
    default:
        return "other";
    }
}

const char *
recyclePassDirection( const rcsc::WorldModel & wm,
                      const CooperativeAction & action )
{
    const double self_x = wm.self().pos().x;
    const double self_y = wm.self().pos().y;
    const rcsc::Vector2D target = action.targetPoint();
    const int recv = action.targetPlayerUnum();
    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    if ( tm && tm->unum() == recv
         && self_y * tm->pos().y < 0.0
         && std::fabs( tm->pos().y ) > 12.0 )
    {
        return "switch";
    }
    if ( target.x < self_x - 1.0 )
    {
        return "backward";
    }
    if ( recv >= 5 && recv <= 8 )
    {
        return "support";
    }
    return "lateral";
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

void
fillDetail( const rcsc::WorldModel & wm,
            const rcsc::Vector2D & carrier_pos,
            const double carrier_dist,
            const double carrier_abs_y,
            const ActionChainFirstStepCandidate & row,
            const ActionChainGraph & graph,
            const bool danger_enabled,
            const char * pass_dir_override,
            ActionScoreDetail & out )
{
    const CooperativeAction & action = row.pair.action();
    const GameAnalysisCandidateScoreBreakdown breakdown
        = gameAnalysisBuildCandidateScoreBreakdown( wm,
                                                    row.pair,
                                                    danger_enabled );
    const rcsc::Vector2D target = action.targetPoint();
    const PredictState & post = row.pair.state();

    out.valid = true;
    out.action_type = categoryString( action.category() );
    out.target = target;
    out.score = row.evaluation;
    out.base_field_score = breakdown.field.total;
    out.danger_eval = breakdown.raw_danger_eval;
    out.spend_time = static_cast< int >( post.spendTime() );
    out.safe_with_noise = breakdown.safe_with_noise;
    out.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
    out.chain_length = static_cast< int >( graph.getAllChain().size() );

    if ( action.category() == CooperativeAction::Pass )
    {
        out.receiver_unum = action.targetPlayerUnum();
        out.pass_direction = pass_dir_override
            ? pass_dir_override
            : recyclePassDirection( wm, action );
    }

    if ( target.isValid() )
    {
        out.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
        out.target_abs_y = std::fabs( target.y );
        out.target_lane = gameAnalysisAttackLaneFromPos( target );
        out.delta_dist_to_goal = carrier_dist - out.target_dist_to_goal;
        out.delta_abs_y = carrier_abs_y - out.target_abs_y;
        out.nearest_opponent_dist = nearestOpponent( wm, target );

        if ( action.category() == CooperativeAction::Pass && out.receiver_unum > 0 )
        {
            GameAnalysisKickDecisionRecord recv;
            gameAnalysisFillPassReceiver( wm, out.receiver_unum, target, recv );
            out.receiver_mark_dist = recv.receiver_nearest_opp_dist;
        }
    }

    out.predicted_ball_pos = post.ball().pos();
    if ( out.predicted_ball_pos.isValid() )
    {
        out.predicted_ball_x = out.predicted_ball_pos.x;
        out.predicted_abs_y = std::fabs( out.predicted_ball_pos.y );
    }
}

void
writeDetail( rapidjson::Writer< rapidjson::StringBuffer > & writer,
             const char * key,
             const ActionScoreDetail & d )
{
    if ( ! d.valid )
    {
        writer.Key( key );
        writer.Null();
        return;
    }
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
    if ( d.pass_direction && d.pass_direction[0] != '\0' )
    {
        writer.Key( "pass_direction" ); writer.String( d.pass_direction );
    }
    writer.Key( "score" ); writer.Double( d.score );
    writer.Key( "base_field_score" ); writer.Double( d.base_field_score );
    writer.Key( "danger_eval" ); writer.Double( d.danger_eval );
    writer.Key( "spend_time" ); writer.Int( d.spend_time );
    writer.Key( "safe_with_noise" ); writer.Bool( d.safe_with_noise );
    writer.Key( "normalized_intercept_margin" ); writer.Int( d.normalized_intercept_margin );
    if ( d.receiver_mark_dist >= 0.0 )
    {
        writer.Key( "receiver_mark_dist" ); writer.Double( d.receiver_mark_dist );
    }
    if ( d.target_dist_to_goal >= 0.0 )
    {
        writer.Key( "target_dist_to_goal" ); writer.Double( d.target_dist_to_goal );
        writer.Key( "target_abs_y" ); writer.Double( d.target_abs_y );
        writer.Key( "target_lane" ); writer.String( d.target_lane );
        writer.Key( "delta_dist_to_goal" ); writer.Double( d.delta_dist_to_goal );
        writer.Key( "delta_abs_y" ); writer.Double( d.delta_abs_y );
    }
    if ( d.nearest_opponent_dist >= 0.0 )
    {
        writer.Key( "nearest_opponent_dist" ); writer.Double( d.nearest_opponent_dist );
    }
    writer.Key( "chain_length" ); writer.Int( d.chain_length );
    if ( d.predicted_ball_pos.isValid() )
    {
        writeVec2( writer, "predicted_final_ball_pos", d.predicted_ball_pos );
        writer.Key( "predicted_final_ball_x" ); writer.Double( d.predicted_ball_x );
        writer.Key( "predicted_final_abs_y" ); writer.Double( d.predicted_abs_y );
    }
    writer.EndObject();
}

bool
wouldChooseAlt( const double selected_score,
                const double alt_score,
                const double alt_bonus )
{
    return ( alt_score + alt_bonus > selected_score + 1.0e-6 );
}

const char *
classifyProbableReason( const ActionScoreDetail & selected,
                        const ActionScoreDetail & recycle,
                        const ActionScoreDetail & inside )
{
    if ( ! recycle.valid && ! inside.valid )
    {
        return "unknown";
    }
    if ( recycle.valid
         && selected.predicted_ball_x > recycle.predicted_ball_x + 0.5 )
    {
        return "selected_dribble_has_higher_ball_x";
    }
    if ( recycle.valid
         && recycle.base_field_score < selected.base_field_score - 0.25 )
    {
        return "recycle_lower_base_score";
    }
    if ( recycle.valid
         && std::strcmp( recycle.pass_direction, "backward" ) == 0
         && selected.spend_time < recycle.spend_time )
    {
        return "recycle_backward_penalized";
    }
    if ( inside.valid
         && inside.base_field_score < selected.base_field_score - 0.25 )
    {
        return "inside_dribble_lower_base_score";
    }
    if ( inside.valid && inside.danger_eval > selected.danger_eval + 0.5 )
    {
        return "inside_dribble_more_dangerous";
    }
    if ( inside.valid && inside.delta_abs_y < 1.0 )
    {
        return "inside_dribble_not_enough_centering";
    }
    if ( std::strcmp( selected.target_lane, "wing" ) == 0
         && inside.valid
         && ( std::strcmp( inside.target_lane, "half_space" ) == 0
              || std::strcmp( inside.target_lane, "center" ) == 0 ) )
    {
        return "evaluator_prefers_keep_wing_progress";
    }
    return "unknown";
}

int
ourKickableHolderUnum( const rcsc::WorldModel & wm )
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
        if ( tm && tm->unum() == u && tm->pos().isValid()
             && ball.dist( tm->pos() ) < kickable )
        {
            return u;
        }
    }
    return 0;
}

void
fillHorizon( const rcsc::WorldModel & wm,
             const PendingChoice & pending,
             HorizonSnap & snap )
{
    snap.recorded = true;
    snap.cycle = wm.time().cycle();
    const int holder = ourKickableHolderUnum( wm );
    snap.possession_kept = ( holder > 0 );
    snap.kickable = wm.self().isKickable();
    snap.lost_possession = ! snap.possession_kept;

    const rcsc::Vector2D ball = wm.ball().pos();
    const double ball_dist = gameAnalysisDistToGoal( wm, ball );
    const double ball_abs_y = std::fabs( ball.y );
    snap.dist_improved = ( ball_dist < pending.anchor_ball_dist - 0.5 );
    snap.abs_y_improved = ( ball_abs_y < pending.anchor_abs_y - 0.5 );
    snap.left_wing = ( std::strcmp( gameAnalysisAttackLaneFromPos( ball ), "wing" ) != 0 );
    snap.bucket_35_45 = ( ball_dist > 35.0 && ball_dist <= 45.0 );
    snap.bucket_30_35 = ( ball_dist > 30.0 && ball_dist <= 35.0 );
    snap.bucket_17_30 = ( ball_dist > 17.0 && ball_dist <= 30.0 );
}

void
flushWingTrapRecycleAudit( const rcsc::WorldModel & wm, const PendingChoice & p )
{
    if ( ! p.recycle.valid )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, self_pos );
    const double carrier_abs_y = self_pos.absY();
    const double dribble_penalty
        = ( std::strcmp( p.selected.action_type, "dribble" ) == 0 ? 2.0 : 0.0 );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_trap_recycle_choice_score_audit" );
    writer.Key( "anchor_cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "cycle" ); writer.Int( p.anchor_cycle );

    writeVec2( writer, "self_pos", self_pos );
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "dist_to_goal" ); writer.Double( carrier_dist );
    writer.Key( "abs_y" ); writer.Double( carrier_abs_y );
    writer.Key( "nearest_opponent_dist" );
    writer.Double( nearestOpponent( wm, self_pos ) );
    writer.Key( "trap_origin" ); writer.String( "unknown" );

    writeDetail( writer, "selected", p.selected );
    writeDetail( writer, "best_safe_recycle", p.recycle );

    writer.Key( "deltas" );
    writer.StartObject();
    writer.Key( "selected_score_minus_recycle_score" );
    writer.Double( p.selected.score - p.recycle.score );
    writer.Key( "selected_base_minus_recycle_base" );
    writer.Double( p.selected.base_field_score - p.recycle.base_field_score );
    writer.Key( "selected_danger_minus_recycle_danger" );
    writer.Double( p.selected.danger_eval - p.recycle.danger_eval );
    writer.Key( "selected_spend_minus_recycle_spend" );
    writer.Double( static_cast< double >( p.selected.spend_time - p.recycle.spend_time ) );
    writer.Key( "selected_delta_dist_minus_recycle" );
    writer.Double( p.selected.delta_dist_to_goal - p.recycle.delta_dist_to_goal );
    writer.Key( "selected_delta_abs_y_minus_recycle" );
    writer.Double( p.selected.delta_abs_y - p.recycle.delta_abs_y );
    writer.EndObject();

    writer.Key( "recycle_classification" );
    writer.String( classifyProbableReason( p.selected, p.recycle, p.inside ) );

    writer.Key( "counterfactual" );
    writer.StartObject();
    writer.Key( "would_choose_recycle_if_bonus_plus_1" );
    writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 1.0 ) );
    writer.Key( "would_choose_recycle_if_bonus_plus_2" );
    writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 2.0 ) );
    writer.Key( "would_choose_recycle_if_bonus_plus_3" );
    writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 3.0 ) );
    writer.Key( "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1" );
    writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 1.0 ) );
    writer.Key( "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2" );
    writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 2.0 ) );
    writer.Key( "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3" );
    writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 3.0 ) );
    writer.Key( "would_choose_recycle_if_lost_possession_risk_penalty_minus_2" );
    writer.Bool( wouldChooseAlt( p.selected.score - dribble_penalty, p.recycle.score, 0.0 ) );
    writer.EndObject();

    writer.Key( "probable_reason" );
    writer.String( p.probable_reason );

    auto writeHorizonKey = [&]( const char * key, const HorizonSnap & h ) {
        writer.Key( key );
        writer.StartObject();
        writer.Key( "cycle" ); writer.Int( h.cycle );
        writer.Key( "possession_kept" ); writer.Bool( h.possession_kept );
        writer.Key( "kickable" ); writer.Bool( h.kickable );
        writer.Key( "dist_improved" ); writer.Bool( h.dist_improved );
        writer.Key( "abs_y_improved" ); writer.Bool( h.abs_y_improved );
        writer.Key( "left_wing" ); writer.Bool( h.left_wing );
        writer.Key( "lost_possession" ); writer.Bool( h.lost_possession );
        writer.Key( "bucket_35_45" ); writer.Bool( h.bucket_35_45 );
        writer.Key( "bucket_30_35" ); writer.Bool( h.bucket_30_35 );
        writer.Key( "bucket_17_30" ); writer.Bool( h.bucket_17_30 );
        writer.EndObject();
    };
    writeHorizonKey( "selected_followup_after_1", p.horizons[0] );
    writeHorizonKey( "selected_followup_after_3", p.horizons[1] );
    writeHorizonKey( "selected_followup_after_5", p.horizons[2] );
    writeHorizonKey( "selected_followup_after_10", p.horizons[3] );

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
flushPending( const rcsc::WorldModel & wm, const PendingChoice & p )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "wing_blocked_corridor_exit_choice_score" );
    writer.Key( "anchor_cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "cycle" ); writer.Int( p.anchor_cycle );

    writeDetail( writer, "selected", p.selected );
    writeDetail( writer, "best_safe_recycle", p.recycle );
    writeDetail( writer, "best_dribble_inside", p.inside );

    writer.Key( "deltas" );
    writer.StartObject();
    if ( p.recycle.valid )
    {
        writer.Key( "selected_score_minus_recycle_score" );
        writer.Double( p.selected.score - p.recycle.score );
        writer.Key( "selected_base_minus_recycle_base" );
        writer.Double( p.selected.base_field_score - p.recycle.base_field_score );
        writer.Key( "selected_danger_minus_recycle_danger" );
        writer.Double( p.selected.danger_eval - p.recycle.danger_eval );
        writer.Key( "selected_spend_minus_recycle_spend" );
        writer.Double( static_cast< double >( p.selected.spend_time - p.recycle.spend_time ) );
        writer.Key( "selected_delta_dist_minus_recycle" );
        writer.Double( p.selected.delta_dist_to_goal - p.recycle.delta_dist_to_goal );
        writer.Key( "selected_delta_abs_y_minus_recycle" );
        writer.Double( p.selected.delta_abs_y - p.recycle.delta_abs_y );
    }
    if ( p.inside.valid )
    {
        writer.Key( "selected_score_minus_inside_score" );
        writer.Double( p.selected.score - p.inside.score );
        writer.Key( "selected_base_minus_inside_base" );
        writer.Double( p.selected.base_field_score - p.inside.base_field_score );
        writer.Key( "selected_danger_minus_inside_danger" );
        writer.Double( p.selected.danger_eval - p.inside.danger_eval );
        writer.Key( "selected_spend_minus_inside_spend" );
        writer.Double( static_cast< double >( p.selected.spend_time - p.inside.spend_time ) );
        writer.Key( "selected_delta_dist_minus_inside" );
        writer.Double( p.selected.delta_dist_to_goal - p.inside.delta_dist_to_goal );
        writer.Key( "selected_delta_abs_y_minus_inside" );
        writer.Double( p.selected.delta_abs_y - p.inside.delta_abs_y );
    }
    writer.EndObject();

    writer.Key( "counterfactual" );
    writer.StartObject();
    if ( p.recycle.valid )
    {
        writer.Key( "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_1" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 1.0 ) );
        writer.Key( "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_2" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 2.0 ) );
        writer.Key( "would_choose_recycle_if_penalize_blocked_wing_dribble_minus_3" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 3.0 ) );
        writer.Key( "would_choose_recycle_if_bonus_safe_recycle_plus_1" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 1.0 ) );
        writer.Key( "would_choose_recycle_if_bonus_safe_recycle_plus_2" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 2.0 ) );
        writer.Key( "would_choose_recycle_if_bonus_safe_recycle_plus_3" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.recycle.score, 3.0 ) );
    }
    if ( p.inside.valid )
    {
        writer.Key( "would_choose_inside_if_bonus_dribble_inside_plus_1" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.inside.score, 1.0 ) );
        writer.Key( "would_choose_inside_if_bonus_dribble_inside_plus_2" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.inside.score, 2.0 ) );
        writer.Key( "would_choose_inside_if_bonus_dribble_inside_plus_3" );
        writer.Bool( wouldChooseAlt( p.selected.score, p.inside.score, 3.0 ) );
    }
    writer.EndObject();

    writer.Key( "probable_reason" );
    writer.String( p.probable_reason );

    auto writeHorizonKey = [&]( const char * key, const HorizonSnap & h ) {
        writer.Key( key );
        writer.StartObject();
        writer.Key( "cycle" ); writer.Int( h.cycle );
        writer.Key( "possession_kept" ); writer.Bool( h.possession_kept );
        writer.Key( "kickable" ); writer.Bool( h.kickable );
        writer.Key( "dist_improved" ); writer.Bool( h.dist_improved );
        writer.Key( "abs_y_improved" ); writer.Bool( h.abs_y_improved );
        writer.Key( "left_wing" ); writer.Bool( h.left_wing );
        writer.Key( "lost_possession" ); writer.Bool( h.lost_possession );
        writer.Key( "bucket_35_45" ); writer.Bool( h.bucket_35_45 );
        writer.Key( "bucket_30_35" ); writer.Bool( h.bucket_30_35 );
        writer.Key( "bucket_17_30" ); writer.Bool( h.bucket_17_30 );
        writer.EndObject();
    };
    writeHorizonKey( "selected_followup_after_1", p.horizons[0] );
    writeHorizonKey( "selected_followup_after_3", p.horizons[1] );
    writeHorizonKey( "selected_followup_after_5", p.horizons[2] );
    writeHorizonKey( "selected_followup_after_10", p.horizons[3] );

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
    flushWingTrapRecycleAudit( wm, p );
}

} // namespace

void
gameAnalysisRegisterWingBlockedCorridorExitChoiceScore( const rcsc::WorldModel & wm,
                                                        const char * selected_action,
                                                        const ActionChainGraph & graph )
{
    if ( ! eligibleCarrier( wm ) || ! diagReady( wm ) || graph.getAllChain().empty() )
    {
        return;
    }
    if ( hasSafeProgressivePassTo1011( wm, graph ) )
    {
        return;
    }

    const rcsc::Vector2D carrier_pos = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier_pos );
    const double carrier_abs_y = carrier_pos.absY();
    const bool danger_enabled = graph.dangerEvaluationEnabled();

    bool has_recycle = false;
    bool has_inside = false;
    const ActionChainFirstStepCandidate * best_recycle_row = 0;
    const ActionChainFirstStepCandidate * best_inside_row = 0;
    double best_recycle_score = -1.0e10;
    double best_inside_score = -1.0e10;

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass && isSafePass( action ) )
        {
            if ( action.targetPoint().x < carrier_pos.x - 1.0 )
            {
                has_recycle = true;
                if ( ! best_recycle_row || it->evaluation > best_recycle_score )
                {
                    best_recycle_row = &( *it );
                    best_recycle_score = it->evaluation;
                }
            }
        }
        if ( action.category() == CooperativeAction::Dribble
             && action.targetPoint().isValid() )
        {
            const rcsc::Vector2D t = action.targetPoint();
            if ( t.absY() < carrier_abs_y - 0.5
                 && nearestOpponent( wm, t ) >= MARK_SAFE )
            {
                has_inside = true;
                if ( ! best_inside_row || it->evaluation > best_inside_score )
                {
                    best_inside_row = &( *it );
                    best_inside_score = it->evaluation;
                }
            }
        }
    }

    if ( ! has_recycle && ! has_inside )
    {
        return;
    }

    for ( std::vector< PendingChoice >::const_iterator it = s_pending.begin();
          it != s_pending.end();
          ++it )
    {
        if ( it->anchor_cycle == wm.time().cycle() )
        {
            return;
        }
    }

    const CooperativeAction & first = graph.getFirstAction();
    const ActionChainFirstStepCandidate * selected_row
        = gameAnalysisFindFirstStepCandidateForAction( graph.firstStepCandidates(),
                                                       first );
    if ( ! selected_row )
    {
        return;
    }

    PendingChoice pending;
    pending.anchor_cycle = wm.time().cycle();
    pending.anchor_ball_dist = gameAnalysisDistToGoal( wm, wm.ball().pos() );
    pending.anchor_abs_y = carrier_abs_y;

    fillDetail( wm,
                carrier_pos,
                carrier_dist,
                carrier_abs_y,
                *selected_row,
                graph,
                danger_enabled,
                0,
                pending.selected );

    if ( best_recycle_row )
    {
        fillDetail( wm,
                    carrier_pos,
                    carrier_dist,
                    carrier_abs_y,
                    *best_recycle_row,
                    graph,
                    danger_enabled,
                    recyclePassDirection( wm, best_recycle_row->pair.action() ),
                    pending.recycle );
    }
    if ( best_inside_row )
    {
        fillDetail( wm,
                    carrier_pos,
                    carrier_dist,
                    carrier_abs_y,
                    *best_inside_row,
                    graph,
                    danger_enabled,
                    0,
                    pending.inside );
    }

    std::strncpy( pending.probable_reason,
                  classifyProbableReason( pending.selected,
                                          pending.recycle,
                                          pending.inside ),
                  sizeof( pending.probable_reason ) - 1 );

    for ( int i = 0; i < NUM_HORIZONS; ++i )
    {
        pending.horizons[i].horizon = HORIZONS[i];
    }

    s_pending.push_back( pending );
    if ( s_pending.size() > 32 )
    {
        flushPending( wm, s_pending.front() );
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessWingBlockedCorridorExitChoiceScoreFollowup( const rcsc::WorldModel & wm )
{
    if ( wm.self().unum() != 9 )
    {
        return;
    }
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    const int cycle = wm.time().cycle();
    std::vector< PendingChoice >::iterator it = s_pending.begin();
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
            if ( diagReady( wm ) )
            {
                flushPending( wm, *it );
            }
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
