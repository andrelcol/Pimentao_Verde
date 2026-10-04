#include "game_analysis_pre_trap_pass_to_9_decision_audit.h"

#include "game_analysis_chain_candidate_breakdown.h"
#include "game_analysis_context.h"
#include "game_analysis_decision_log.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/predict_state.h"
#include "../chain_action/simple_pass_checker_diagnostic.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/player_object.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr int HORIZONS[] = { 1, 3, 5, 10, 20 };
constexpr int NUM_HORIZONS = 5;
constexpr double MARK_SAFE = 5.0;
constexpr double WING_ABS_Y_MIN = 15.0;

struct ActionScoreDetail {
    bool valid = false;
    bool exists = false;
    const char * action_type = "";
    rcsc::Vector2D target = rcsc::Vector2D::INVALIDATED;
    int receiver_unum = 0;
    const char * pass_direction = "";
    double score = -1.0e10;
    double base_field_score = -1.0e10;
    double raw_eval = -1.0e10;
    double danger_eval = 0.0;
    double danger_penalty = 0.0;
    double spend_penalty = 0.0;
    int spend_time = 0;
    bool safe_with_noise = false;
    int normalized_intercept_margin = 0;
    double receiver_mark_dist = -1.0;
    double target_dist_to_goal = -1.0;
    double target_abs_y = -1.0;
    const char * target_lane = "unknown";
    const char * eval_mode = "unknown";
    double ball_x_term = -1.0e10;
    double dist_goal_term = -1.0e10;
    double out_channel_term = -1.0e10;
    double goal_line_term = -1.0e10;
    double can_shoot_bonus = 0.0;
    double open_angle_bonus = 0.0;
    double pre_scale_score = -1.0e10;
    double intercept_scale = 1.0;
    double score_gap_vs_selected_pass9 = 0.0;
};

struct FollowHorizon {
    int horizon = 0;
    int cycle = -1;
    bool recorded = false;
    bool p9_kickable = false;
    bool p9_wing_trap_35_60 = false;
    bool corridor_blocked = false;
    bool possession_kept = false;
    bool lost_possession = false;
    bool dist_improved = false;
    bool left_wing = false;
    bool went_backward = false;
    bool shoot_path = false;
    double p9_dist_to_goal = -1.0;
};

struct PendingPassTo9 {
    int anchor_cycle = -1;
    int passer_unum = 0;
    rcsc::Vector2D passer_pos;
    rcsc::Vector2D ball_pos;
    const char * passer_lane = "unknown";
    double passer_dist_to_goal = -1.0;
    double selected_score = -1.0e10;
    const char * selected_pass_type = "chain_pass";
    rcsc::Vector2D selected_target;
    const char * selected_target_lane = "unknown";
    double selected_target_dist_to_goal = -1.0;
    double selected_target_abs_y = -1.0;
    rcsc::Vector2D p9_pos;
    const char * p9_lane = "unknown";
    double p9_dist_to_goal = -1.0;
    double p9_mark_dist = -1.0;
    int p9_nearest_opponent_unum = 0;
    double p9_nearest_opponent_dist = -1.0;
    rcsc::Vector2D predicted_p9_pos;
    const char * predicted_p9_lane = "unknown";
    double predicted_p9_dist = -1.0;
    double predicted_p9_abs_y = -1.0;
    bool predicted_progressive_1011 = false;
    bool predicted_corridor_blocked = false;
    int predicted_blocker_unum = 0;
    bool target_wing_35_60 = false;
    bool receiver9_marked = false;
    bool no_forward_safe_for_9 = true;
    bool likely_blocked_corridor = false;
    double trap_risk_score = 0.0;
    bool predicted_emit = false;
    bool trap_confirmed = false;
    int trap_confirm_cycle = -1;
    double anchor_ball_dist = -1.0;
    ActionScoreDetail pass_to_9;
    ActionScoreDetail best_safe_recycle;
    ActionScoreDetail best_safe_switch;
    ActionScoreDetail best_safe_pass_10;
    ActionScoreDetail best_safe_pass_11;
    ActionScoreDetail best_safe_pass_5678;
    ActionScoreDetail best_safe_forward_non9;
    ActionScoreDetail best_safe_central;
    ActionScoreDetail best_dribble;
    ActionScoreDetail best_hold;
    char classification[64];
    FollowHorizon horizons[NUM_HORIZONS];
};

std::vector< PendingPassTo9 > s_pending;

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
isSafePass( const CooperativeAction & action )
{
    return ( action.category() == CooperativeAction::Pass
             && action.safeWithNoise()
             && action.danger() <= 0
             && action.M_generator_opp_minus_ball_step >= 1 );
}

bool
isSafeCandidate( const CooperativeAction & action )
{
    if ( action.category() == CooperativeAction::Pass )
    {
        return isSafePass( action );
    }
    if ( action.category() == CooperativeAction::Dribble
         || action.category() == CooperativeAction::Hold )
    {
        return action.safeWithNoise() && action.danger() <= 0;
    }
    return false;
}

bool
isWingTrapDist( const double dist )
{
    return dist > 35.0 && dist <= 60.0;
}

bool
isWingTrapPos( const rcsc::WorldModel & wm, const rcsc::Vector2D & pos )
{
    if ( ! pos.isValid() )
    {
        return false;
    }
    const double dist = gameAnalysisDistToGoal( wm, pos );
    if ( ! isWingTrapDist( dist ) )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( pos ), "wing" ) == 0
           || pos.absY() >= WING_ABS_Y_MIN;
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

double
nearestOpponent( const rcsc::WorldModel & wm,
                 const rcsc::Vector2D & point,
                 int * unum_out )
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
passDirection( const rcsc::WorldModel & wm,
               const rcsc::Vector2D & carrier,
               const CooperativeAction & action )
{
    const rcsc::Vector2D target = action.targetPoint();
    const int recv = action.targetPlayerUnum();
    const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
    if ( tm && tm->unum() == recv && carrier.y * tm->pos().y < 0.0
         && std::fabs( tm->pos().y ) > 12.0 )
    {
        return "switch";
    }
    if ( target.x < carrier.x - 1.0 )
    {
        return "backward";
    }
    if ( recv >= 5 && recv <= 8 )
    {
        return "support";
    }
    if ( target.x > carrier.x + 0.5 )
    {
        return "forward";
    }
    return "lateral";
}

bool
predictProgressive1011( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & carrier,
                        int * blocker_unum )
{
    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    if ( ! p9 || p9->unum() != 9 || ! p9->pos().isValid() )
    {
        return false;
    }

    for ( int recv_u = 10; recv_u <= 11; ++recv_u )
    {
        const rcsc::AbstractPlayerObject * recv = wm.ourPlayer( recv_u );
        if ( ! recv || recv->unum() != recv_u || ! recv->pos().isValid() )
        {
            continue;
        }
        const double half_y = ( carrier.y > 0.0 ? 15.0 : -15.0 );
        const rcsc::Vector2D alt_target( carrier.x + 5.0, half_y );
        PredictState st( wm );
        SimplePassCheckDiag diag;
        simplePassCheckerDiagnose( st, *p9, *recv, alt_target, 2.0, diag );
        if ( diag.pass_check_ok
             && diag.blocker_opponent_unum_cone <= 0
             && alt_target.x > carrier.x + 0.5 )
        {
            return true;
        }
        if ( blocker_unum && diag.blocker_opponent_unum_cone > 0 )
        {
            *blocker_unum = diag.blocker_opponent_unum_cone;
        }
    }
    return false;
}

void
updateBest( ActionScoreDetail & best, const ActionScoreDetail & cand )
{
    if ( ! cand.valid )
    {
        return;
    }
    if ( ! best.valid || cand.score > best.score )
    {
        best = cand;
        best.exists = true;
    }
}

void
fillDetail( const rcsc::WorldModel & wm,
            const rcsc::Vector2D & carrier_pos,
            const double carrier_dist,
            const double carrier_abs_y,
            const ActionChainFirstStepCandidate & row,
            const ActionChainGraph & graph,
            const double selected_pass9_score,
            ActionScoreDetail & out )
{
    const CooperativeAction & action = row.pair.action();
    const GameAnalysisCandidateScoreBreakdown breakdown
        = gameAnalysisBuildCandidateScoreBreakdown( wm, row.pair, true );
    const rcsc::Vector2D target = action.targetPoint();

    out.valid = true;
    out.exists = true;
    out.action_type = categoryString( action.category() );
    out.target = target;
    out.score = row.evaluation;
    out.base_field_score = breakdown.field.total;
    out.raw_eval = breakdown.pre_scale_score;
    out.danger_eval = breakdown.raw_danger_eval;
    out.danger_penalty = breakdown.danger_eval_penalty;
    out.spend_penalty = breakdown.spend_penalty;
    out.spend_time = static_cast< int >( row.pair.state().spendTime() );
    out.safe_with_noise = breakdown.safe_with_noise;
    out.normalized_intercept_margin = action.M_generator_opp_minus_ball_step;
    out.pre_scale_score = breakdown.pre_scale_score;
    out.intercept_scale = breakdown.intercept_scale;
    out.eval_mode = breakdown.field.mode ? breakdown.field.mode : "unknown";
    out.ball_x_term = breakdown.field.ball_x;
    out.dist_goal_term = breakdown.field.goal_distance_bonus;
    out.out_channel_term = breakdown.field.out_channel_bonus;
    out.goal_line_term = breakdown.field.goal_line_bonus;
    out.can_shoot_bonus = breakdown.field.shoot_bonus;
    out.open_angle_bonus = breakdown.field.self_shoot_bonus;
    out.score_gap_vs_selected_pass9 = selected_pass9_score - out.score;

    if ( action.category() == CooperativeAction::Pass )
    {
        out.receiver_unum = action.targetPlayerUnum();
        out.pass_direction = passDirection( wm, carrier_pos, action );
    }

    if ( target.isValid() )
    {
        out.target_dist_to_goal = gameAnalysisDistToGoal( wm, target );
        out.target_abs_y = std::fabs( target.y );
        out.target_lane = gameAnalysisAttackLaneFromPos( target );
        if ( action.category() == CooperativeAction::Pass && out.receiver_unum > 0 )
        {
            GameAnalysisKickDecisionRecord recv;
            gameAnalysisFillPassReceiver( wm, out.receiver_unum, target, recv );
            out.receiver_mark_dist = recv.receiver_nearest_opp_dist;
        }
    }
}

void
scanCategoryAlternatives( const rcsc::WorldModel & wm,
                          const ActionChainGraph & graph,
                          const double selected_pass9_score,
                          PendingPassTo9 & pending )
{
    const rcsc::Vector2D carrier = wm.self().pos();
    const double carrier_dist = gameAnalysisDistToGoal( wm, carrier );
    const double carrier_abs_y = carrier.absY();

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it
              = graph.firstStepCandidates().begin();
          it != graph.firstStepCandidates().end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafeCandidate( action ) )
        {
            continue;
        }

        ActionScoreDetail detail;
        fillDetail( wm, carrier, carrier_dist, carrier_abs_y, *it, graph,
                    selected_pass9_score, detail );

        if ( action.category() == CooperativeAction::Hold )
        {
            updateBest( pending.best_hold, detail );
            continue;
        }
        if ( action.category() == CooperativeAction::Dribble )
        {
            updateBest( pending.best_dribble, detail );
            const char * lane = detail.target_lane;
            if ( lane && ( std::strcmp( lane, "center" ) == 0
                           || std::strcmp( lane, "half_space" ) == 0 ) )
            {
                updateBest( pending.best_safe_central, detail );
            }
            continue;
        }

        const int recv = action.targetPlayerUnum();
        const rcsc::Vector2D target = action.targetPoint();
        if ( recv == 9 )
        {
            updateBest( pending.pass_to_9, detail );
            continue;
        }
        if ( recv == 10 )
        {
            updateBest( pending.best_safe_pass_10, detail );
        }
        if ( recv == 11 )
        {
            updateBest( pending.best_safe_pass_11, detail );
        }
        if ( recv >= 5 && recv <= 8 )
        {
            updateBest( pending.best_safe_pass_5678, detail );
        }
        if ( target.x < carrier.x - 1.0 )
        {
            updateBest( pending.best_safe_recycle, detail );
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( recv );
        if ( tm && tm->unum() == recv
             && carrier.y * tm->pos().y < 0.0
             && std::fabs( tm->pos().y ) > 12.0 )
        {
            updateBest( pending.best_safe_switch, detail );
        }
        if ( recv != 9 && target.x > carrier.x + 0.5 )
        {
            updateBest( pending.best_safe_forward_non9, detail );
        }
        const char * lane = detail.target_lane;
        if ( lane && ( std::strcmp( lane, "center" ) == 0
                       || std::strcmp( lane, "half_space" ) == 0 ) )
        {
            updateBest( pending.best_safe_central, detail );
        }
    }
}

bool
hasAnySafeAlternative( const PendingPassTo9 & p )
{
    return p.best_safe_recycle.exists
           || p.best_safe_switch.exists
           || p.best_safe_pass_10.exists
           || p.best_safe_pass_11.exists
           || p.best_safe_pass_5678.exists
           || p.best_safe_forward_non9.exists
           || p.best_safe_central.exists
           || p.best_dribble.exists
           || p.best_hold.exists;
}

double
bestSafeScore( const PendingPassTo9 & p )
{
    double best = -1.0e10;
    const ActionScoreDetail * arr[] = {
        &p.best_safe_recycle, &p.best_safe_switch, &p.best_safe_pass_10,
        &p.best_safe_pass_11, &p.best_safe_pass_5678, &p.best_safe_forward_non9,
        &p.best_safe_central, &p.best_dribble, &p.best_hold
    };
    for ( std::size_t i = 0; i < sizeof( arr ) / sizeof( arr[0] ); ++i )
    {
        if ( arr[i]->exists && arr[i]->score > best )
        {
            best = arr[i]->score;
        }
    }
    return best;
}

void
classifyPending( PendingPassTo9 & p )
{
    const double sel = p.selected_score;
    const double best = bestSafeScore( p );
    const bool high_risk = p.trap_risk_score >= 2.0;

    if ( p.best_safe_recycle.exists
         && p.best_safe_recycle.score >= sel - 1.0
         && p.best_safe_recycle.normalized_intercept_margin
                >= p.pass_to_9.normalized_intercept_margin + 1 )
    {
        std::strncpy( p.classification,
                      "pass_to_9_chosen_despite_safe_recycle",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( p.best_safe_switch.exists && p.best_safe_switch.score >= sel - 1.0 )
    {
        std::strncpy( p.classification,
                      "pass_to_9_chosen_despite_safe_switch",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( ( p.best_safe_forward_non9.exists
           && p.best_safe_forward_non9.score >= sel - 1.0 )
         || ( ( p.best_safe_pass_10.exists || p.best_safe_pass_11.exists )
              && best >= sel - 1.0 ) )
    {
        std::strncpy( p.classification,
                      "pass_to_9_chosen_despite_safe_forward_non9",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( p.best_safe_central.exists && p.best_safe_central.score >= sel - 1.0 )
    {
        std::strncpy( p.classification,
                      "pass_to_9_chosen_despite_safe_central",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( sel > best + 5.0 && high_risk )
    {
        std::strncpy( p.classification, "pass_to_9_score_outlier",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( high_risk && ! hasAnySafeAlternative( p ) )
    {
        std::strncpy( p.classification, "pass_to_9_high_trap_risk_no_alternative",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( high_risk && hasAnySafeAlternative( p ) )
    {
        std::strncpy( p.classification, "pass_to_9_high_trap_risk_with_alternative",
                      sizeof( p.classification ) - 1 );
        return;
    }
    if ( ! hasAnySafeAlternative( p ) || sel >= best - 0.5 )
    {
        std::strncpy( p.classification, "pass_to_9_best_available",
                      sizeof( p.classification ) - 1 );
        return;
    }
    std::strncpy( p.classification, "unknown", sizeof( p.classification ) - 1 );
}

void
writeScoreOutlierSide( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                       const char * key,
                       const ActionScoreDetail & d )
{
    writer.Key( key );
    writer.StartObject();
    if ( d.receiver_unum > 0 )
    {
        writer.Key( "receiver" ); writer.Int( d.receiver_unum );
    }
    if ( d.action_type && d.action_type[0] != '\0' )
    {
        writer.Key( "action_type" ); writer.String( d.action_type );
    }
    writer.Key( "score" ); writer.Double( d.score );
    writer.Key( "base_field_score" ); writer.Double( d.base_field_score );
    writer.Key( "raw_eval" ); writer.Double( d.raw_eval );
    writer.Key( "danger_eval" ); writer.Double( d.danger_eval );
    writer.Key( "danger_penalty" ); writer.Double( d.danger_penalty );
    writer.Key( "spend_time" ); writer.Int( d.spend_time );
    writer.Key( "spend_penalty" ); writer.Double( d.spend_penalty );
    writer.Key( "safe_with_noise" ); writer.Bool( d.safe_with_noise );
    writer.Key( "normalized_intercept_margin" ); writer.Int( d.normalized_intercept_margin );
    if ( d.receiver_mark_dist >= 0.0 )
    {
        writer.Key( "receiver_mark_dist" ); writer.Double( d.receiver_mark_dist );
    }
    if ( d.target.isValid() )
    {
        writeVec2( writer, "target", d.target );
        writer.Key( "predicted_ball_x" ); writer.Double( d.target.x );
        writer.Key( "predicted_ball_y" ); writer.Double( d.target.y );
    }
    if ( d.target_lane && d.target_lane[0] != '\0' )
    {
        writer.Key( "target_lane" ); writer.String( d.target_lane );
        writer.Key( "predicted_ball_lane" ); writer.String( d.target_lane );
    }
    if ( d.target_dist_to_goal >= 0.0 )
    {
        writer.Key( "target_dist_to_goal" ); writer.Double( d.target_dist_to_goal );
        writer.Key( "target_abs_y" ); writer.Double( d.target_abs_y );
    }
    if ( d.eval_mode && d.eval_mode[0] != '\0' )
    {
        writer.Key( "evaluator_branch" ); writer.String( d.eval_mode );
    }
    writer.Key( "ball_x_term" ); writer.Double( d.ball_x_term );
    writer.Key( "dist_goal_term" ); writer.Double( d.dist_goal_term );
    writer.Key( "out_channel_term" ); writer.Double( d.out_channel_term );
    writer.Key( "goal_line_term" ); writer.Double( d.goal_line_term );
    writer.Key( "can_shoot_bonus" ); writer.Double( d.can_shoot_bonus );
    writer.Key( "open_angle_bonus" ); writer.Double( d.open_angle_bonus );
    writer.Key( "pre_scale_score" ); writer.Double( d.pre_scale_score );
    writer.Key( "intercept_scale" ); writer.Double( d.intercept_scale );
    if ( d.pass_direction && d.pass_direction[0] != '\0' )
    {
        writer.Key( "pass_direction" ); writer.String( d.pass_direction );
    }
    writer.EndObject();
}

const ActionScoreDetail *
bestSafeAlternativeDetail( const PendingPassTo9 & p, const char ** category_out )
{
    struct Entry {
        const char * category;
        const ActionScoreDetail * detail;
    };
    const Entry entries[] = {
        { "central", &p.best_safe_central },
        { "forward_non9", &p.best_safe_forward_non9 },
        { "recycle", &p.best_safe_recycle },
        { "pass_5_8", &p.best_safe_pass_5678 },
        { "pass_10_11", 0 },
        { "switch", &p.best_safe_switch },
    };

    const ActionScoreDetail * best = 0;
    const char * best_cat = "unknown";
    double best_score = -1.0e10;

    for ( std::size_t i = 0; i < sizeof( entries ) / sizeof( entries[0] ); ++i )
    {
        if ( std::strcmp( entries[i].category, "pass_10_11" ) == 0 )
        {
            if ( p.best_safe_pass_10.exists
                 && p.best_safe_pass_10.score > best_score )
            {
                best_score = p.best_safe_pass_10.score;
                best = &p.best_safe_pass_10;
                best_cat = "pass_10_11";
            }
            if ( p.best_safe_pass_11.exists
                 && p.best_safe_pass_11.score > best_score )
            {
                best_score = p.best_safe_pass_11.score;
                best = &p.best_safe_pass_11;
                best_cat = "pass_10_11";
            }
            continue;
        }
        const ActionScoreDetail * d = entries[i].detail;
        if ( d && d->exists && d->score > best_score )
        {
            best_score = d->score;
            best = d;
            best_cat = entries[i].category;
        }
    }

    if ( category_out )
    {
        *category_out = best_cat;
    }
    return best;
}

const char *
classifyScoreOutlierReason( const PendingPassTo9 & p,
                            const ActionScoreDetail & pass9,
                            const ActionScoreDetail & alt )
{
    const double score_gap = pass9.score - alt.score;
    if ( score_gap <= 0.5 )
    {
        return "unknown";
    }

    const double base_gap = pass9.base_field_score - alt.base_field_score;
    const double danger_delta = pass9.danger_eval - alt.danger_eval;
    const double spend_delta = pass9.spend_time - alt.spend_time;
    const double margin_delta
        = static_cast< double >( pass9.normalized_intercept_margin )
          - static_cast< double >( alt.normalized_intercept_margin );
    const double mark_gap
        = ( pass9.receiver_mark_dist >= 0.0 && alt.receiver_mark_dist >= 0.0
            ? pass9.receiver_mark_dist - alt.receiver_mark_dist
            : 0.0 );
    const double ball_x_gap = pass9.ball_x_term - alt.ball_x_term;

    if ( pass9.can_shoot_bonus > 0.5 || pass9.open_angle_bonus > 0.5 )
    {
        return "can_shoot_bonus";
    }
    if ( alt.pass_direction && std::strcmp( alt.pass_direction, "backward" ) == 0
         && base_gap > 2.0 && base_gap >= score_gap * 0.35 )
    {
        return "alternative_backward_base_penalty";
    }
    if ( ball_x_gap > 2.0 && base_gap >= score_gap * 0.35 )
    {
        return "pass9_higher_ball_x";
    }
    if ( alt.ball_x_term < pass9.ball_x_term - 3.0 && base_gap > 1.0 )
    {
        return "alternative_low_ball_x";
    }
    if ( danger_delta < -1.0 && std::fabs( danger_delta ) >= score_gap * 0.15 )
    {
        return "pass9_lower_danger";
    }
    if ( spend_delta < -1 )
    {
        return "pass9_lower_spend";
    }
    if ( mark_gap < -1.0 )
    {
        return "pass9_receiver_less_marked";
    }
    if ( margin_delta > 1 )
    {
        return "pass9_higher_safety_margin";
    }
    if ( base_gap > 1.0 )
    {
        return "pass9_higher_ball_x";
    }
    if ( p.trap_risk_score >= 2.0 && score_gap > 5.0 )
    {
        return "evaluator_ignores_trap_risk";
    }
    return "unknown";
}

void
flushScoreOutlierAudit( const rcsc::WorldModel & wm, PendingPassTo9 & p )
{
    if ( ! p.pass_to_9.exists || ! hasAnySafeAlternative( p ) )
    {
        return;
    }

    const char * alt_category = "unknown";
    const ActionScoreDetail * alt = bestSafeAlternativeDetail( p, &alt_category );
    if ( ! alt )
    {
        return;
    }

    const ActionScoreDetail & pass9 = p.pass_to_9;
    const double score_gap = pass9.score - alt->score;
    const double base_gap = pass9.base_field_score - alt->base_field_score;
    const double raw_gap = pass9.raw_eval - alt->raw_eval;
    const double danger_delta = pass9.danger_eval - alt->danger_eval;
    const double spend_delta = pass9.spend_time - alt->spend_time;
    const double margin_delta
        = static_cast< double >( pass9.normalized_intercept_margin )
          - static_cast< double >( alt->normalized_intercept_margin );
    const double mark_gap
        = ( pass9.receiver_mark_dist >= 0.0 && alt->receiver_mark_dist >= 0.0
            ? pass9.receiver_mark_dist - alt->receiver_mark_dist
            : 0.0 );
    const double ball_x_gap = pass9.ball_x_term - alt->ball_x_term;
    const double abs_y_gap = pass9.target_abs_y - alt->target_abs_y;
    const double dist_goal_gap = pass9.target_dist_to_goal - alt->target_dist_to_goal;
    const bool lane_change = ( pass9.target_lane && alt->target_lane
                               && std::strcmp( pass9.target_lane, alt->target_lane ) != 0 );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "pre_trap_pass_to_9_score_outlier_audit" );
    writer.Key( "anchor_cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "passer_unum" ); writer.Int( p.passer_unum );
    writer.Key( "classification" ); writer.String( p.classification );
    writer.Key( "why_pass9_wins" );
    writer.String( classifyScoreOutlierReason( p, pass9, *alt ) );
    writer.Key( "best_safe_category" ); writer.String( alt_category );

    writer.Key( "deltas" );
    writer.StartObject();
    writer.Key( "score_gap" ); writer.Double( score_gap );
    writer.Key( "base_gap" ); writer.Double( base_gap );
    writer.Key( "raw_eval_gap" ); writer.Double( raw_gap );
    writer.Key( "danger_delta" ); writer.Double( danger_delta );
    writer.Key( "spend_delta" ); writer.Double( spend_delta );
    writer.Key( "safety_margin_delta" ); writer.Double( margin_delta );
    writer.Key( "ball_x_gap" ); writer.Double( ball_x_gap );
    writer.Key( "abs_y_gap" ); writer.Double( abs_y_gap );
    writer.Key( "dist_to_goal_gap" ); writer.Double( dist_goal_gap );
    writer.Key( "lane_change" ); writer.Bool( lane_change );
    writer.Key( "receiver_mark_gap" ); writer.Double( mark_gap );
    writer.EndObject();

    writer.Key( "trap_risk" );
    writer.StartObject();
    writer.Key( "target_wing_35_60" ); writer.Bool( p.target_wing_35_60 );
    writer.Key( "trap_confirmed" ); writer.Bool( p.trap_confirmed );
    writer.Key( "trap_risk_score" ); writer.Double( p.trap_risk_score );
    writer.Key( "predicted_p9_corridor_blocked" ); writer.Bool( p.predicted_corridor_blocked );
    writer.Key( "receiver9_marked" ); writer.Bool( p.receiver9_marked );
    writer.EndObject();

    writeScoreOutlierSide( writer, "selected_pass9", pass9 );
    writeScoreOutlierSide( writer, "best_safe_alternative", *alt );
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

void
writeAltDetail( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                const char * key,
                const ActionScoreDetail & d )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "exists" ); writer.Bool( d.exists );
    if ( ! d.exists )
    {
        writer.EndObject();
        return;
    }
    writer.Key( "action_type" ); writer.String( d.action_type );
    if ( d.receiver_unum > 0 )
    {
        writer.Key( "receiver" ); writer.Int( d.receiver_unum );
    }
    if ( d.target.isValid() )
    {
        writeVec2( writer, "target", d.target );
    }
    if ( d.target_lane && d.target_lane[0] != '\0' )
    {
        writer.Key( "target_lane" ); writer.String( d.target_lane );
    }
    if ( d.target_dist_to_goal >= 0.0 )
    {
        writer.Key( "target_dist_to_goal" ); writer.Double( d.target_dist_to_goal );
        writer.Key( "target_abs_y" ); writer.Double( d.target_abs_y );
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
    if ( d.pass_direction && d.pass_direction[0] != '\0' )
    {
        writer.Key( "pass_direction" ); writer.String( d.pass_direction );
    }
    writer.Key( "score_gap_vs_selected_pass9" ); writer.Double( d.score_gap_vs_selected_pass9 );
    writer.EndObject();
}

bool
wouldAvoidPass9( const PendingPassTo9 & p, const double penalty )
{
    const double best = bestSafeScore( p );
    if ( ! hasAnySafeAlternative( p ) )
    {
        return false;
    }
    return best > p.selected_score - penalty + 1e-6;
}

bool
wouldChooseAlt( const ActionScoreDetail & alt, const double selected, const double bonus )
{
    return alt.exists && alt.score + bonus > selected + 1e-6;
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
fillHorizon( const rcsc::WorldModel & wm, PendingPassTo9 & pending, FollowHorizon & snap )
{
    snap.recorded = true;
    snap.cycle = wm.time().cycle();
    const int holder = ourKickableHolderUnum( wm );
    snap.possession_kept = ( holder > 0 );
    snap.lost_possession = ! snap.possession_kept;

    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    snap.p9_kickable = ( holder == 9 );

    const rcsc::Vector2D ball = wm.ball().pos();
    rcsc::Vector2D p9_pos = snap.p9_kickable ? p9->pos()
        : ( p9 && p9->unum() == 9 && p9->pos().isValid() ? p9->pos() : ball );
    if ( p9_pos.isValid() )
    {
        snap.p9_dist_to_goal = gameAnalysisDistToGoal( wm, p9_pos );
        snap.p9_wing_trap_35_60 = isWingTrapPos( wm, p9_pos );
        snap.left_wing = std::strcmp( gameAnalysisAttackLaneFromPos( p9_pos ), "wing" ) != 0;
    }
    snap.dist_improved = ( snap.p9_dist_to_goal > 0.0
                           && snap.p9_dist_to_goal < pending.anchor_ball_dist - 0.5 );
    snap.went_backward = ( snap.p9_dist_to_goal > pending.anchor_ball_dist + 0.5 );
    snap.corridor_blocked = snap.p9_wing_trap_35_60 && ! pending.predicted_progressive_1011;
}

void
flushPending( const rcsc::WorldModel & wm, PendingPassTo9 & p )
{
    classifyPending( p );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "pre_trap_pass_to_9_decision_audit" );
    writer.Key( "anchor_cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "cycle" ); writer.Int( p.anchor_cycle );
    writer.Key( "passer_unum" ); writer.Int( p.passer_unum );
    writeVec2( writer, "passer_pos", p.passer_pos );
    writeVec2( writer, "ball_pos", p.ball_pos );
    writer.Key( "passer_lane" ); writer.String( p.passer_lane );
    writer.Key( "passer_dist_to_goal" ); writer.Double( p.passer_dist_to_goal );
    writer.Key( "selected_score" ); writer.Double( p.selected_score );
    writer.Key( "selected_pass_type" ); writer.String( p.selected_pass_type );
    writeVec2( writer, "selected_target", p.selected_target );
    writer.Key( "selected_target_lane" ); writer.String( p.selected_target_lane );
    writer.Key( "selected_target_dist_to_goal" ); writer.Double( p.selected_target_dist_to_goal );
    writer.Key( "selected_target_abs_y" ); writer.Double( p.selected_target_abs_y );
    writer.Key( "selected_receiver" ); writer.Int( 9 );
    writeVec2( writer, "p9_pos", p.p9_pos );
    writer.Key( "p9_lane" ); writer.String( p.p9_lane );
    writer.Key( "p9_dist_to_goal" ); writer.Double( p.p9_dist_to_goal );
    writer.Key( "p9_mark_dist" ); writer.Double( p.p9_mark_dist );
    writer.Key( "p9_nearest_opponent_unum" ); writer.Int( p.p9_nearest_opponent_unum );
    writer.Key( "p9_nearest_opponent_dist" ); writer.Double( p.p9_nearest_opponent_dist );

    writer.Key( "trap_risk" );
    writer.StartObject();
    writeVec2( writer, "predicted_p9_after_receive_pos", p.predicted_p9_pos );
    writer.Key( "predicted_p9_after_receive_lane" ); writer.String( p.predicted_p9_lane );
    writer.Key( "predicted_p9_after_receive_dist_to_goal" ); writer.Double( p.predicted_p9_dist );
    writer.Key( "predicted_p9_after_receive_abs_y" ); writer.Double( p.predicted_p9_abs_y );
    writer.Key( "predicted_p9_has_progressive_pass_to_10_11" );
    writer.Bool( p.predicted_progressive_1011 );
    writer.Key( "predicted_p9_corridor_blocked" ); writer.Bool( p.predicted_corridor_blocked );
    if ( p.predicted_blocker_unum > 0 )
    {
        writer.Key( "predicted_p9_dominant_blocker_unum" ); writer.Int( p.predicted_blocker_unum );
    }
    writer.Key( "trap_risk_score" ); writer.Double( p.trap_risk_score );
    writer.Key( "target_wing_35_60" ); writer.Bool( p.target_wing_35_60 );
    writer.Key( "receiver9_marked" ); writer.Bool( p.receiver9_marked );
    writer.Key( "no_forward_safe_option_for_9" ); writer.Bool( p.no_forward_safe_for_9 );
    writer.Key( "likely_blocked_corridor" ); writer.Bool( p.likely_blocked_corridor );
    writer.Key( "predicted_emit" ); writer.Bool( p.predicted_emit );
    writer.Key( "trap_confirmed" ); writer.Bool( p.trap_confirmed );
    if ( p.trap_confirm_cycle >= 0 )
    {
        writer.Key( "trap_confirm_cycle" ); writer.Int( p.trap_confirm_cycle );
    }
    writer.EndObject();

    writeAltDetail( writer, "pass_to_9", p.pass_to_9 );
    writeAltDetail( writer, "best_safe_recycle", p.best_safe_recycle );
    writeAltDetail( writer, "best_safe_switch", p.best_safe_switch );
    writeAltDetail( writer, "best_safe_pass_10", p.best_safe_pass_10 );
    writeAltDetail( writer, "best_safe_pass_11", p.best_safe_pass_11 );
    writeAltDetail( writer, "best_safe_pass_5_6_7_8", p.best_safe_pass_5678 );
    writeAltDetail( writer, "best_safe_forward_non9", p.best_safe_forward_non9 );
    writeAltDetail( writer, "best_safe_central_or_halfspace", p.best_safe_central );
    writeAltDetail( writer, "best_dribble", p.best_dribble );
    writeAltDetail( writer, "best_hold", p.best_hold );

    writer.Key( "classification" ); writer.String( p.classification );

    writer.Key( "counterfactual" );
    writer.StartObject();
    writer.Key( "would_avoid_pass9_if_trap_risk_penalty_minus_1" );
    writer.Bool( wouldAvoidPass9( p, 1.0 ) );
    writer.Key( "would_avoid_pass9_if_trap_risk_penalty_minus_2" );
    writer.Bool( wouldAvoidPass9( p, 2.0 ) );
    writer.Key( "would_avoid_pass9_if_trap_risk_penalty_minus_3" );
    writer.Bool( wouldAvoidPass9( p, 3.0 ) );
    writer.Key( "would_avoid_pass9_if_trap_risk_penalty_minus_5" );
    writer.Bool( wouldAvoidPass9( p, 5.0 ) );
    writer.Key( "would_choose_best_non9_if_bonus_plus_1" );
    writer.Bool( hasAnySafeAlternative( p )
                 && bestSafeScore( p ) + 1.0 > p.selected_score + 1e-6 );
    writer.Key( "would_choose_best_non9_if_bonus_plus_2" );
    writer.Bool( hasAnySafeAlternative( p )
                 && bestSafeScore( p ) + 2.0 > p.selected_score + 1e-6 );
    writer.Key( "would_choose_best_non9_if_bonus_plus_3" );
    writer.Bool( hasAnySafeAlternative( p )
                 && bestSafeScore( p ) + 3.0 > p.selected_score + 1e-6 );
    writer.Key( "would_choose_recycle_if_bonus_plus_1" );
    writer.Bool( wouldChooseAlt( p.best_safe_recycle, p.selected_score, 1.0 ) );
    writer.Key( "would_choose_recycle_if_bonus_plus_2" );
    writer.Bool( wouldChooseAlt( p.best_safe_recycle, p.selected_score, 2.0 ) );
    writer.Key( "would_choose_recycle_if_bonus_plus_3" );
    writer.Bool( wouldChooseAlt( p.best_safe_recycle, p.selected_score, 3.0 ) );
    writer.Key( "would_choose_switch_if_bonus_plus_1" );
    writer.Bool( wouldChooseAlt( p.best_safe_switch, p.selected_score, 1.0 ) );
    writer.Key( "would_choose_switch_if_bonus_plus_2" );
    writer.Bool( wouldChooseAlt( p.best_safe_switch, p.selected_score, 2.0 ) );
    writer.Key( "would_choose_switch_if_bonus_plus_3" );
    writer.Bool( wouldChooseAlt( p.best_safe_switch, p.selected_score, 3.0 ) );
    writer.EndObject();

    auto writeHorizon = [&]( const char * key, const FollowHorizon & h ) {
        writer.Key( key );
        writer.StartObject();
        writer.Key( "cycle" ); writer.Int( h.cycle );
        writer.Key( "p9_kickable" ); writer.Bool( h.p9_kickable );
        writer.Key( "p9_wing_trap_35_60" ); writer.Bool( h.p9_wing_trap_35_60 );
        writer.Key( "corridor_blocked" ); writer.Bool( h.corridor_blocked );
        writer.Key( "possession_kept" ); writer.Bool( h.possession_kept );
        writer.Key( "lost_possession" ); writer.Bool( h.lost_possession );
        writer.Key( "dist_improved" ); writer.Bool( h.dist_improved );
        writer.Key( "left_wing" ); writer.Bool( h.left_wing );
        writer.Key( "went_backward" ); writer.Bool( h.went_backward );
        writer.Key( "shoot_path" ); writer.Bool( h.shoot_path );
        if ( h.p9_dist_to_goal >= 0.0 )
        {
            writer.Key( "p9_dist_to_goal" ); writer.Double( h.p9_dist_to_goal );
        }
        writer.EndObject();
    };
    writeHorizon( "followup_after_1", p.horizons[0] );
    writeHorizon( "followup_after_3", p.horizons[1] );
    writeHorizon( "followup_after_5", p.horizons[2] );
    writeHorizon( "followup_after_10", p.horizons[3] );
    writeHorizon( "followup_after_20", p.horizons[4] );

    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
    flushScoreOutlierAudit( wm, p );
}

} // namespace

void
gameAnalysisRegisterPreTrapPassTo9DecisionAudit( const rcsc::WorldModel & wm,
                                                 const char * selected_action,
                                                 const ActionChainGraph & graph )
{
    if ( ! diagReady( wm )
         || wm.gameMode().type() != rcsc::GameMode::PlayOn
         || ! selected_action
         || std::strcmp( selected_action, "pass" ) != 0
         || graph.getAllChain().empty() )
    {
        return;
    }

    const CooperativeAction & first = graph.getFirstAction();
    if ( first.category() != CooperativeAction::Pass
         || first.targetPlayerUnum() != 9 )
    {
        return;
    }

    for ( std::vector< PendingPassTo9 >::const_iterator it = s_pending.begin();
          it != s_pending.end();
          ++it )
    {
        if ( it->anchor_cycle == wm.time().cycle()
             && it->passer_unum == wm.self().unum() )
        {
            return;
        }
    }

    PendingPassTo9 pending;
    pending.anchor_cycle = wm.time().cycle();
    pending.passer_unum = wm.self().unum();
    pending.passer_pos = wm.self().pos();
    pending.ball_pos = wm.ball().pos();
    pending.passer_lane = gameAnalysisAttackLaneFromPos( pending.passer_pos );
    pending.passer_dist_to_goal = gameAnalysisDistToGoal( wm, pending.passer_pos );
    pending.selected_score = graph.bestEvaluation();
    pending.selected_target = first.targetPoint();
    pending.selected_target_dist_to_goal
        = gameAnalysisDistToGoal( wm, pending.selected_target );
    pending.selected_target_abs_y = pending.selected_target.absY();
    pending.selected_target_lane = gameAnalysisAttackLaneFromPos( pending.selected_target );
    pending.anchor_ball_dist = pending.selected_target_dist_to_goal;

    GameAnalysisKickDecisionRecord p9_recv;
    gameAnalysisFillPassReceiver( wm, 9, pending.selected_target, p9_recv );
    const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
    pending.p9_pos = ( p9 && p9->unum() == 9 && p9->pos().isValid() )
        ? p9->pos() : pending.selected_target;
    pending.p9_lane = p9_recv.receiver_lane ? p9_recv.receiver_lane : "unknown";
    pending.p9_dist_to_goal = p9_recv.receiver_dist_to_goal;
    pending.p9_mark_dist = p9_recv.receiver_nearest_opp_dist;
    pending.p9_nearest_opponent_dist
        = nearestOpponent( wm, pending.p9_pos, &pending.p9_nearest_opponent_unum );

    pending.predicted_p9_pos = pending.selected_target.isValid()
        ? pending.selected_target : pending.p9_pos;
    pending.predicted_p9_dist
        = gameAnalysisDistToGoal( wm, pending.predicted_p9_pos );
    pending.predicted_p9_abs_y = pending.predicted_p9_pos.absY();
    pending.predicted_p9_lane = gameAnalysisAttackLaneFromPos( pending.predicted_p9_pos );
    pending.target_wing_35_60 = isWingTrapPos( wm, pending.predicted_p9_pos );
    pending.receiver9_marked = ( pending.p9_mark_dist >= 0.0
                                 && pending.p9_mark_dist < MARK_SAFE );
    pending.predicted_progressive_1011
        = predictProgressive1011( wm, pending.predicted_p9_pos,
                                  &pending.predicted_blocker_unum );
    pending.predicted_corridor_blocked
        = pending.target_wing_35_60 && ! pending.predicted_progressive_1011;
    pending.likely_blocked_corridor = pending.predicted_corridor_blocked;
    pending.no_forward_safe_for_9 = ! pending.predicted_progressive_1011;
    pending.trap_risk_score = 0.0;
    if ( pending.target_wing_35_60 ) pending.trap_risk_score += 2.0;
    if ( pending.receiver9_marked ) pending.trap_risk_score += 1.0;
    if ( pending.likely_blocked_corridor ) pending.trap_risk_score += 2.0;
    pending.predicted_emit = pending.target_wing_35_60;

    scanCategoryAlternatives( wm, graph, pending.selected_score, pending );

    pending.pass_to_9.valid = true;
    pending.pass_to_9.exists = true;
    pending.pass_to_9.action_type = "pass";
    pending.pass_to_9.receiver_unum = 9;
    pending.pass_to_9.target = pending.selected_target;
    pending.pass_to_9.score = pending.selected_score;
    pending.pass_to_9.target_lane = pending.selected_target_lane;
    pending.pass_to_9.target_dist_to_goal = pending.selected_target_dist_to_goal;
    pending.pass_to_9.target_abs_y = pending.selected_target_abs_y;
    pending.pass_to_9.safe_with_noise = isSafePass( first );
    pending.pass_to_9.normalized_intercept_margin = first.M_generator_opp_minus_ball_step;
    pending.pass_to_9.pass_direction = passDirection( wm, pending.passer_pos, first );

    for ( int i = 0; i < NUM_HORIZONS; ++i )
    {
        pending.horizons[i].horizon = HORIZONS[i];
    }

    s_pending.push_back( pending );
    if ( s_pending.size() > 48 )
    {
        s_pending.erase( s_pending.begin() );
    }
}

void
gameAnalysisProcessPreTrapPassTo9DecisionAuditFollowup( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }

    const int self_unum = wm.self().unum();
    const int cycle = wm.time().cycle();
    std::vector< PendingPassTo9 >::iterator it = s_pending.begin();
    while ( it != s_pending.end() )
    {
        if ( it->passer_unum != self_unum || cycle <= it->anchor_cycle )
        {
            ++it;
            continue;
        }

        const rcsc::AbstractPlayerObject * p9 = wm.ourPlayer( 9 );
        if ( ! it->trap_confirmed
             && cycle >= it->anchor_cycle + 3
             && cycle <= it->anchor_cycle + 20
             && ourKickableHolderUnum( wm ) == 9
             && p9 && p9->unum() == 9 && p9->pos().isValid()
             && isWingTrapPos( wm, p9->pos() ) )
        {
            it->trap_confirmed = true;
            it->trap_confirm_cycle = cycle;
        }

        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! it->horizons[i].recorded
                 && cycle >= it->anchor_cycle + HORIZONS[i] )
            {
                fillHorizon( wm, *it, it->horizons[i] );
            }
        }

        const bool emit = it->predicted_emit || it->trap_confirmed;
        bool all_done = true;
        for ( int i = 0; i < NUM_HORIZONS; ++i )
        {
            if ( ! it->horizons[i].recorded )
            {
                all_done = false;
                break;
            }
        }
        const bool timeout = ( cycle > it->anchor_cycle + 25 );
        const bool early_loss = ( it->horizons[0].recorded
                                  && it->horizons[0].lost_possession );

        if ( emit && ( all_done || timeout || early_loss ) )
        {
            if ( diagReady( wm ) )
            {
                flushPending( wm, *it );
            }
            it = s_pending.erase( it );
        }
        else if ( ! emit && cycle > it->anchor_cycle + 20 )
        {
            it = s_pending.erase( it );
        }
        else
        {
            ++it;
        }
    }
}
