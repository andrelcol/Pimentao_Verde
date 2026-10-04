#include "p9_u10_wing_escape_preference.h"

#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_decision_log.h"
#include "../debug/game_analysis_logger.h"
#include "../debug/game_analysis_p9_u10_wing_escape_preference_audit.h"
#include "../sample_field_evaluator_diagnostic.h"
#include "../setting.h"
#include "../basic_actions/kick_table.h"
#include "cooperative_action.h"
#include "predict_state.h"

#include <rcsc/common/server_param.h>
#include <rcsc/game_mode.h>
#include <rcsc/player/world_model.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <vector>

namespace {

constexpr double WING_ABS_Y_MIN = 15.0;
constexpr double INSIDE_PASS_MARGIN = 2.0;

const char *
categoryString( const CooperativeAction::ActionCategory category )
{
    switch ( category )
    {
    case CooperativeAction::Dribble: return "dribble";
    case CooperativeAction::Pass: return "pass";
    case CooperativeAction::Hold: return "hold";
    case CooperativeAction::Shoot: return "shoot";
    default: return "other";
    }
}

bool
isCentralOrHalfLane( const char * lane )
{
    return lane
           && ( std::strcmp( lane, "center" ) == 0
                || std::strcmp( lane, "half_space" ) == 0 );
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
    return std::strcmp( gameAnalysisAttackLaneFromPos( wm.self().pos() ), "wing" ) == 0
           || wm.self().pos().absY() >= WING_ABS_Y_MIN;
}

bool
isWingDribbleSelected( const CooperativeAction & action,
                       const rcsc::Vector2D & result_ball )
{
    if ( action.category() != CooperativeAction::Dribble )
    {
        return false;
    }
    if ( ! result_ball.isValid() )
    {
        return false;
    }
    return std::strcmp( gameAnalysisAttackLaneFromPos( result_ball ), "wing" ) == 0;
}

bool
computeIsolationContext( const rcsc::WorldModel & wm,
                         const std::vector< ActionChainFirstStepCandidate > & candidates,
                         const rcsc::Vector2D & carrier )
{
    int safe_inside = 0;
    int central_ahead = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafePass( action ) || action.targetPlayerUnum() == 10 )
        {
            continue;
        }
        const rcsc::Vector2D ball = it->pair.state().ball().pos();
        const char * lane = gameAnalysisAttackLaneFromPos( ball );
        if ( isCentralOrHalfLane( lane ) && ball.x > carrier.x + 0.5 )
        {
            ++safe_inside;
        }
    }
    for ( int u = 2; u <= 11; ++u )
    {
        if ( u == 9 )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( u );
        if ( ! tm || tm->unum() != u || ! tm->pos().isValid() )
        {
            continue;
        }
        if ( tm->pos().x <= carrier.x + 2.0 )
        {
            continue;
        }
        if ( isCentralOrHalfLane( gameAnalysisAttackLaneFromPos( tm->pos() ) ) )
        {
            ++central_ahead;
        }
    }
    if ( safe_inside <= 1 && central_ahead <= 1 )
    {
        return true;
    }
    int nearby = 0;
    for ( int u = 2; u <= 11; ++u )
    {
        if ( u == 9 )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( u );
        if ( ! tm || tm->unum() != u || ! tm->pos().isValid() )
        {
            continue;
        }
        if ( tm->pos().dist( carrier ) <= 15.0 )
        {
            ++nearby;
        }
    }
    return nearby <= 1;
}

bool
hasBetterInsidePass( const std::vector< ActionChainFirstStepCandidate > & candidates,
                     const double u10_score,
                     const double margin )
{
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( ! isSafePass( action ) || action.targetPlayerUnum() == 10 )
        {
            continue;
        }
        const rcsc::Vector2D ball = it->pair.state().ball().pos();
        if ( ! isCentralOrHalfLane( gameAnalysisAttackLaneFromPos( ball ) ) )
        {
            continue;
        }
        if ( it->evaluation > u10_score + margin )
        {
            return true;
        }
    }
    return false;
}

bool
hasTerminalShoot( const std::vector< ActionChainFirstStepCandidate > & candidates,
                  const CooperativeAction & selected,
                  const double u10_score )
{
    if ( selected.category() == CooperativeAction::Shoot )
    {
        return true;
    }
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        if ( it->pair.action().category() != CooperativeAction::Shoot )
        {
            continue;
        }
        if ( it->evaluation > u10_score + 1.0 )
        {
            return true;
        }
    }
    return false;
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
findSelectedRow( const std::vector< ActionChainFirstStepCandidate > & candidates,
                 const CooperativeAction & selected )
{
    const ActionChainFirstStepCandidate * best = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        const CooperativeAction & candidate = it->pair.action();
        if ( candidate.category() != selected.category() )
        {
            continue;
        }
        if ( candidate.targetPlayerUnum() != selected.targetPlayerUnum() )
        {
            continue;
        }
        if ( candidate.targetPoint().isValid() != selected.targetPoint().isValid() )
        {
            continue;
        }
        if ( candidate.targetPoint().isValid()
             && candidate.targetPoint().dist( selected.targetPoint() ) > 0.2 )
        {
            continue;
        }
        if ( ! best || it->evaluation > best->evaluation )
        {
            best = &( *it );
        }
    }
    return best;
}

double
computeBallXGap( const rcsc::WorldModel & wm,
                 const ActionChainFirstStepCandidate & selected_row,
                 const ActionChainFirstStepCandidate & u10_row )
{
    SampleFieldEvaluatorComponents selected_ev;
    SampleFieldEvaluatorComponents u10_ev;
    sampleFieldEvaluatorDecompose( selected_row.pair.state(), wm, selected_ev );
    sampleFieldEvaluatorDecompose( u10_row.pair.state(), wm, u10_ev );
    return selected_ev.ball_x_term - u10_ev.ball_x_term;
}

void
fillAuditCommon( const rcsc::WorldModel & wm,
                 P9U10WingEscapePreferenceAuditInput & log )
{
    log.p9_pos = wm.self().pos();
    log.p9_lane = gameAnalysisAttackLaneFromPos( log.p9_pos );
    const rcsc::AbstractPlayerObject * u10 = wm.ourPlayer( 10 );
    if ( u10 && u10->unum() == 10 && u10->pos().isValid() )
    {
        log.u10_pos = u10->pos();
        log.u10_lane = gameAnalysisAttackLaneFromPos( log.u10_pos );
        GameAnalysisKickDecisionRecord recv;
        gameAnalysisFillPassReceiver( wm, 10, u10->pos(), recv );
        log.u10_mark_dist = recv.receiver_nearest_opp_dist;
    }
}

const char *
classifyPassDirection( const double dx,
                       const double dy,
                       const double min_forward_dx )
{
    if ( dx < min_forward_dx - 1.0e-6 )
    {
        return "backward";
    }
    if ( dx >= std::max( 3.0, min_forward_dx + 0.5 ) )
    {
        return "forward";
    }
    if ( std::fabs( dy ) > std::fabs( dx ) + 1.0 )
    {
        return "lateral";
    }
    return "aligned";
}

bool
evaluatePhysicalGates( const rcsc::WorldModel & wm,
                       const OffensiveMoveSetting * setting,
                       const CooperativeAction & pass_action,
                       const rcsc::Vector2D & ball_pos,
                       const rcsc::Vector2D & carrier_pos,
                       P9U10WingEscapePreferenceAuditInput & log )
{
    const rcsc::Vector2D target = pass_action.targetPoint();
    if ( ! target.isValid() || ! ball_pos.isValid() || ! carrier_pos.isValid() )
    {
        log.smart_kick_check_unavailable = true;
        log.receiver_cycle_unavailable = true;
        return false;
    }

    log.pass_dx = target.x - ball_pos.x;
    log.pass_dy = target.y - ball_pos.y;
    log.pass_direction_class
        = classifyPassDirection( log.pass_dx,
                                 log.pass_dy,
                                 setting->mP9U10WingEscapePreferenceMinForwardDx );

    log.nearest_opponent_to_carrier = wm.getDistOpponentNearestToSelf( 10, true );
    log.nearest_opponent_to_ball
        = wm.opponentsFromBall().empty()
          ? -1.0
          : wm.opponentsFromBall().front()->distFromBall();

    const int recv_step = pass_action.M_generator_receiver_step;
    if ( recv_step >= 0 )
    {
        log.expected_receiver_cycle = recv_step;
    }
    else
    {
        log.receiver_cycle_unavailable = true;
    }

    const double first_speed
        = rcsc::bound( 0.001,
                       pass_action.firstBallSpeed(),
                       rcsc::ServerParam::i().ballSpeedMax() );
    const double speed_thr = std::max( 0.0, first_speed * 0.96 );
    const int max_step = std::max( 1, pass_action.kickCount() );

    KickTable::Sequence sequence;
    log.smart_kick_simulate_ok
        = KickTable::instance().simulate( wm,
                                          target,
                                          first_speed,
                                          speed_thr,
                                          max_step,
                                          sequence );

    const double d0 = ball_pos.dist( target );
    if ( ! sequence.pos_list_.empty() )
    {
        log.predicted_ball_toward_target_1
            = sequence.pos_list_[0].dist( target ) < d0 - 0.05;
        if ( sequence.pos_list_.size() > 1 )
        {
            log.predicted_ball_toward_target_2
                = sequence.pos_list_[1].dist( target ) < d0 - 0.05;
        }
        if ( sequence.pos_list_.size() > 2 )
        {
            log.predicted_ball_toward_target_3
                = sequence.pos_list_[2].dist( target ) < d0 - 0.05;
        }
    }

    const double min_fwd = setting->mP9U10WingEscapePreferenceMinForwardDx;
    const double pass_angle_abs = std::fabs( ( target - ball_pos ).th().degree() );

    if ( setting->mP9U10WingEscapePreferenceBlockBackwardPass )
    {
        if ( target.x < ball_pos.x - 1.0e-6
             || target.x < carrier_pos.x - 1.0e-6
             || log.pass_dx < min_fwd - 1.0e-6 )
        {
            log.blocked_backward_pass = true;
        }
    }

    if ( setting->mP9U10WingEscapePreferenceRequireBallTowardTarget )
    {
        if ( ! log.predicted_ball_toward_target_1
             && ! log.predicted_ball_toward_target_2 )
        {
            log.blocked_ball_not_toward_target = true;
        }
    }

    if ( setting->mP9U10WingEscapePreferenceRequireSmartKickSuccess )
    {
        if ( ! log.smart_kick_simulate_ok )
        {
            log.blocked_smart_kick_failed = true;
        }
    }

    if ( setting->mP9U10WingEscapePreferenceMaxReceiverCycle > 0
         && log.expected_receiver_cycle >= 0 )
    {
        if ( log.expected_receiver_cycle
             > setting->mP9U10WingEscapePreferenceMaxReceiverCycle )
        {
            log.blocked_receiver_cycle = true;
        }
    }

    if ( setting->mP9U10WingEscapePreferenceMinCarrierOpponentDist > 0.0 )
    {
        if ( log.nearest_opponent_to_carrier >= 0.0
             && log.nearest_opponent_to_carrier
                < setting->mP9U10WingEscapePreferenceMinCarrierOpponentDist )
        {
            log.blocked_carrier_pressure = true;
        }
    }

    if ( setting->mP9U10WingEscapePreferenceMaxPassAngleAbs > 0.0
         && pass_angle_abs > setting->mP9U10WingEscapePreferenceMaxPassAngleAbs + 1.0e-6 )
    {
        log.blocked_ball_not_toward_target = true;
    }

    log.physical_gate_passed
        = ! log.blocked_backward_pass
          && ! log.blocked_ball_not_toward_target
          && ! log.blocked_smart_kick_failed
          && ! log.blocked_receiver_cycle
          && ! log.blocked_carrier_pressure;

    return log.physical_gate_passed;
}

bool
physicalGatesEnabled( const OffensiveMoveSetting * setting )
{
    return setting
           && ( setting->mP9U10WingEscapePreferenceBlockBackwardPass
                || setting->mP9U10WingEscapePreferenceRequireBallTowardTarget
                || setting->mP9U10WingEscapePreferenceRequireSmartKickSuccess
                || setting->mP9U10WingEscapePreferenceMaxReceiverCycle > 0
                || setting->mP9U10WingEscapePreferenceMinCarrierOpponentDist > 0.0
                || setting->mP9U10WingEscapePreferenceMaxPassAngleAbs > 0.0 );
}

} // namespace

bool
applyP9U10WingEscapePreference( const rcsc::WorldModel & wm,
                                 std::vector< ActionStatePair > & chain,
                                 std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
                                 const OffensiveMoveSetting * setting,
                                 double * selected_score,
                                 const char ** final_choice_reason )
{
    P9U10WingEscapePreferenceAuditInput log;
    log.enabled = ( setting && setting->mUseP9U10WingEscapePreference );
    log.rejected_reason = "disabled";
    log.first_step_candidate_count = static_cast< int >( first_step_candidates.size() );

    if ( ! log.enabled || chain.empty() || first_step_candidates.empty() )
    {
        if ( log.enabled && chain.empty() )
        {
            log.rejected_reason = "empty_chain";
        }
        else if ( log.enabled && first_step_candidates.empty() )
        {
            log.rejected_reason = "empty_first_step_candidates";
        }
        return false;
    }

    if ( ! eligibleP9WingCarrier( wm ) )
    {
        return false;
    }

    const CooperativeAction & selected = chain.front().action();
    const ActionChainFirstStepCandidate * selected_row
        = findSelectedRow( first_step_candidates, selected );
    if ( ! selected_row )
    {
        log.context_eligible = true;
        log.rejected_reason = "selected_not_in_first_step_candidates";
        gameAnalysisLogP9U10WingEscapePreferenceAudit( wm, log );
        return false;
    }

    ActionChainFirstStepCandidate * u10_it = 0;
    for ( std::vector< ActionChainFirstStepCandidate >::iterator it = first_step_candidates.begin();
          it != first_step_candidates.end();
          ++it )
    {
        const CooperativeAction & action = it->pair.action();
        if ( action.category() == CooperativeAction::Pass
             && action.targetPlayerUnum() == 10 )
        {
            u10_it = &( *it );
            break;
        }
    }
    if ( ! u10_it )
    {
        return false;
    }

    fillAuditCommon( wm, log );
    log.context_eligible = true;
    log.safe = isSafePass( u10_it->pair.action() );
    log.target_pos = u10_it->pair.action().targetPoint();
    log.target_lane = gameAnalysisAttackLaneFromPos( u10_it->pair.state().ball().pos() );
    GameAnalysisKickDecisionRecord target_recv;
    gameAnalysisFillPassReceiver( wm, 10, log.target_pos, target_recv );
    log.target_mark_dist = target_recv.receiver_nearest_opp_dist;

    log.selected_before_type = categoryString( selected.category() );
    log.selected_before_target = selected.targetPoint();
    log.selected_before_score = selected_row->evaluation;
    log.p9_u10_score_before = u10_it->evaluation;
    log.p9_u10_score_after = log.p9_u10_score_before;
    log.score_gap_before = log.selected_before_score - log.p9_u10_score_before;
    log.rank_before = rankAmongCandidates( first_step_candidates, u10_it );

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
    log.presupport_active = presupport_active;
    log.isolation_context = computeIsolationContext( wm, first_step_candidates, wm.self().pos() );

    log.selected_after_type = log.selected_before_type;
    log.selected_after_target = log.selected_before_target;
    log.selected_after_score = log.selected_before_score;
    log.rank_after = log.rank_before;

    auto finish = [&]( const char * reason ) -> bool {
        log.rejected_reason = reason;
        gameAnalysisLogP9U10WingEscapePreferenceAudit( wm, log );
        if ( log.bonus_applied || log.context_eligible )
        {
            gameAnalysisRegisterP9U10WingEscapePreferenceFollowup( wm, log );
        }
        return log.flipped_to_p9_u10;
    };

    if ( setting->mP9U10WingEscapePreferenceRequireSafe && ! log.safe )
    {
        return finish( "unsafe_pass" );
    }

    if ( setting->mP9U10WingEscapePreferenceRequirePresupportOrIsolation
         && ! log.presupport_active
         && ! log.isolation_context )
    {
        return finish( "no_presupport_or_isolation" );
    }

    if ( setting->mP9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter )
    {
        if ( ! isCentralOrHalfLane( log.u10_lane ) )
        {
            return finish( "u10_not_half_space_or_center" );
        }
        if ( ! isCentralOrHalfLane( log.target_lane ) )
        {
            return finish( "target_not_half_space_or_center" );
        }
    }

    const rcsc::Vector2D pass_ball = u10_it->pair.state().ball().pos();
    const rcsc::Vector2D carrier = wm.self().pos();
    const bool pass_leaves_wing
        = std::strcmp( log.target_lane, "wing" ) != 0
          || pass_ball.absY() < carrier.absY() - 0.5;
    if ( ! pass_leaves_wing )
    {
        return finish( "pass_keeps_wing" );
    }

    const rcsc::Vector2D selected_ball = selected_row->pair.state().ball().pos();
    const char * selected_lane = gameAnalysisAttackLaneFromPos( selected_ball );
    if ( isCentralOrHalfLane( selected_lane ) )
    {
        return finish( "selected_already_center_or_half_space" );
    }

    if ( setting->mP9U10WingEscapePreferenceRequireSelectedWingDribble
         && ! isWingDribbleSelected( selected, selected_ball ) )
    {
        return finish( "selected_not_wing_dribble" );
    }

    if ( log.u10_mark_dist >= 0.0
         && log.u10_mark_dist < setting->mP9U10WingEscapePreferenceMinU10MarkDist )
    {
        return finish( "u10_mark_dist" );
    }

    if ( log.target_mark_dist >= 0.0
         && log.target_mark_dist < setting->mP9U10WingEscapePreferenceMinU10MarkDist )
    {
        return finish( "target_marked" );
    }

    if ( log.score_gap_before > setting->mP9U10WingEscapePreferenceMaxGap + 1.0e-6 )
    {
        return finish( "score_gap_gt_max" );
    }

    if ( hasTerminalShoot( first_step_candidates, selected, log.p9_u10_score_before ) )
    {
        return finish( "terminal_shoot" );
    }

    if ( hasBetterInsidePass( first_step_candidates,
                              log.p9_u10_score_before,
                              INSIDE_PASS_MARGIN ) )
    {
        return finish( "better_inside_pass" );
    }

    const CooperativeAction & pass_action = u10_it->pair.action();
    if ( physicalGatesEnabled( setting ) )
    {
        evaluatePhysicalGates( wm,
                               setting,
                               pass_action,
                               pass_ball,
                               carrier,
                               log );
        if ( log.blocked_backward_pass )
        {
            return finish( "blocked_backward_pass" );
        }
        if ( log.blocked_ball_not_toward_target )
        {
            return finish( "blocked_ball_not_toward_target" );
        }
        if ( log.blocked_smart_kick_failed )
        {
            return finish( "blocked_smart_kick_failed" );
        }
        if ( log.blocked_receiver_cycle )
        {
            return finish( "blocked_receiver_cycle" );
        }
        if ( log.blocked_carrier_pressure )
        {
            return finish( "blocked_carrier_pressure" );
        }
    }

    log.ball_x_gap = computeBallXGap( wm, *selected_row, *u10_it );
    double bonus = 0.0;
    if ( log.ball_x_gap > -1.0e8 )
    {
        bonus = std::min( setting->mP9U10WingEscapePreferenceMaxBonus,
                          std::max( 0.0, log.ball_x_gap ) );
    }
    else if ( log.score_gap_before <= setting->mP9U10WingEscapePreferenceMaxGap + 1.0e-6 )
    {
        bonus = setting->mP9U10WingEscapePreferenceMaxBonus;
    }

    if ( bonus <= 1.0e-6 )
    {
        return finish( "zero_bonus" );
    }

    log.bonus_applied = true;
    log.bonus_value = bonus;
    u10_it->evaluation += bonus;
    log.p9_u10_score_after = u10_it->evaluation;
    log.score_gap_after = log.selected_before_score - log.p9_u10_score_after;
    log.rank_after = rankAmongCandidates( first_step_candidates, u10_it );

    if ( u10_it->evaluation <= log.selected_before_score + 1.0e-6 )
    {
        return finish( "bonus_insufficient_to_flip" );
    }

    chain.front() = u10_it->pair;
    if ( selected_score )
    {
        *selected_score = u10_it->evaluation;
    }
    if ( final_choice_reason )
    {
        *final_choice_reason = "p9_u10_wing_escape_preference";
    }
    log.flipped_to_p9_u10 = true;
    log.physical_gate_passed = true;
    log.selected_after_type = "pass";
    log.selected_after_target = u10_it->pair.action().targetPoint();
    log.selected_after_score = u10_it->evaluation;
    log.rejected_reason = "flipped";
    gameAnalysisRegisterP9U10WingEscapePreferenceFollowup( wm, log );
    gameAnalysisLogP9U10WingEscapePreferenceAudit( wm, log );
    return true;
}
