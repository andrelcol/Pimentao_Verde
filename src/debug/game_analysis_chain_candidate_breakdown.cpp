#include "game_analysis_chain_candidate_breakdown.h"

#include "game_analysis_context.h"
#include "../chain_action/field_analyzer.h"
#include "../chain_action/predict_state.h"
#include <rcsc/player/player_predicate.h>
#include "../setting.h"

#include <rcsc/common/server_param.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/world_model.h>

#include <algorithm>
#include <cmath>
#include <cstring>

namespace {

constexpr double DIAG_INVALID_SCORE = -1.0e10;

double
diagNearestOpponentToPoint( const PredictState & state,
                            const rcsc::Vector2D & point )
{
    double best = DIAG_INVALID_SCORE;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = state.theirPlayer( unum );
        if ( ! opp || opp->unum() < 1 || opp->goalie() )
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

double
diagDangerEvalForTarget( const rcsc::WorldModel & wm,
                         const rcsc::Vector2D & target )
{
    double value[16] = { 0.0 };
    for ( int i = 0; i < 15; ++i )
    {
        if ( wm.ball().pos().x < -20.0 )
        {
            value[i] = Setting::i()->mChainAction->mDangerEvalBack[i];
        }
        else if ( wm.ball().pos().x < 20.0 )
        {
            value[i] = Setting::i()->mChainAction->mDangerEvalMid[i];
        }
        else if ( target.x > 35.0 && target.absY() < 15.0 )
        {
            value[i] = Setting::i()->mChainAction->mDangerEvalPenalty[i];
        }
        else
        {
            value[i] = Setting::i()->mChainAction->mDangerEvalForward[i];
        }
    }

    double dist_opp_target = diagNearestOpponentToPoint( PredictState( wm ), target );
    if ( dist_opp_target > 10.0 )
    {
        dist_opp_target = 10.0;
    }
    if ( dist_opp_target < 0.0 )
    {
        dist_opp_target = 0.0;
    }

    double danger_eval = value[ static_cast< int >( dist_opp_target ) ];
    if ( target.x > 45.0 && target.absY() < 10.0 )
    {
        danger_eval /= 5.0;
    }
    return danger_eval;
}

double
diagShootPotential( const PredictState & state,
                    const rcsc::WorldModel & wm )
{
    const rcsc::AbstractPlayerObject * holder = state.ballHolder();
    if ( ! holder )
    {
        return DIAG_INVALID_SCORE;
    }

    const rcsc::AbstractPlayerObject::Cont opponents
        = state.getPlayers( new rcsc::OpponentOrUnknownPlayerPredicate( state.ourSide() ) );
    const bool is_self = holder->unum() == state.self().unum();
    if ( wm.gameMode().type() == rcsc::GameMode::PenaltyTaken_
         && wm.ball().pos().x < 0.0 )
    {
        return FieldAnalyzer::penalty_can_shoot_from( is_self,
                                                      holder->pos(),
                                                      opponents,
                                                      PredictState::VALID_PLAYER_THRESHOLD );
    }
    return FieldAnalyzer::can_shoot_from( is_self,
                                          holder->pos(),
                                          opponents,
                                          PredictState::VALID_PLAYER_THRESHOLD );
}

GameAnalysisFieldScoreBreakdown
buildFieldScoreBreakdown( const PredictState & state,
                          const rcsc::WorldModel & wm )
{
    GameAnalysisFieldScoreBreakdown breakdown;
    const rcsc::ServerParam & sp = rcsc::ServerParam::i();
    const rcsc::AbstractPlayerObject * holder = state.ballHolder();
    if ( ! holder )
    {
        return breakdown;
    }

    const rcsc::Vector2D ball_pos = state.ball().pos();
    if ( ball_pos.absX() > sp.pitchHalfLength()
         || ball_pos.absY() > sp.pitchHalfWidth() )
    {
        return breakdown;
    }

    const bool use_penalty_eval
        = ( wm.gameMode().type() == rcsc::GameMode::PenaltyTaken_
            && wm.ball().pos().x < 0.0 );
    const bool use_wide_attacking_eval
        = ( ! use_penalty_eval
            && wm.ball().pos().absY() > 17.0
            && wm.ball().pos().x > 35.0 );

    breakdown.mode = ( use_penalty_eval
                       ? "evaluate_state_penalty"
                       : ( use_wide_attacking_eval
                           ? "evaluate_state2"
                           : "evaluate_state" ) );

    rcsc::Vector2D eval_pos = ball_pos;
    if ( use_penalty_eval )
    {
        eval_pos.x *= ( wm.ball().pos().x < 0.0 ? -1.0 : 1.0 );
    }

    if ( eval_pos.x > ( sp.pitchHalfLength() - 0.1 )
         && eval_pos.absY() < sp.goalHalfWidth() + 2.0 )
    {
        breakdown.ball_x = eval_pos.x;
        breakdown.goal_distance_bonus = 0.0;
        breakdown.out_channel_bonus = 0.0;
        breakdown.goal_line_bonus = 0.0;
        breakdown.shoot_bonus = 1000.0 * state.M_shoot_open_angle;
        breakdown.self_shoot_bonus = 0.0;
        breakdown.total = breakdown.shoot_bonus;
        return breakdown;
    }

    breakdown.ball_x = eval_pos.x;
    breakdown.goal_distance_bonus
        = std::max( 0.0,
                    40.0 - rcsc::ServerParam::i().theirTeamGoalPos().dist( eval_pos ) );
    breakdown.out_channel_bonus = 0.0;
    breakdown.goal_line_bonus = 0.0;
    breakdown.shoot_bonus = 0.0;
    breakdown.self_shoot_bonus = 0.0;

    if ( use_penalty_eval || use_wide_attacking_eval )
    {
        breakdown.out_channel_bonus
            = std::max( std::max( std::max( 0.0, 25.0 - eval_pos.dist( rcsc::Vector2D( 27.0, 15.0 ) ) ),
                                  std::max( 0.0, 25.0 - eval_pos.dist( rcsc::Vector2D( 27.0, -15.0 ) ) ) ),
                        std::max( 0.0, 25.0 - eval_pos.dist( rcsc::Vector2D( 27.0, 0.0 ) ) ) );
        breakdown.goal_line_bonus
            = std::max( std::max( std::max( 0.0, 10.0 - eval_pos.dist( rcsc::Vector2D( 48.0, 7.0 ) ) ),
                                  std::max( 0.0, 10.0 - eval_pos.dist( rcsc::Vector2D( 48.0, -7.0 ) ) ) ),
                        std::max( 0.0, 10.0 - eval_pos.dist( rcsc::Vector2D( 52.0, 0.0 ) ) ) ) * 2.5;
    }

    breakdown.total = breakdown.ball_x
        + breakdown.goal_distance_bonus
        + breakdown.out_channel_bonus
        + breakdown.goal_line_bonus;

    const double shoot_potential = diagShootPotential( state, wm );
    if ( shoot_potential > 0.0 )
    {
        breakdown.shoot_bonus = 1.0e6;
        breakdown.total += breakdown.shoot_bonus;
        if ( holder->unum() == state.self().unum() )
        {
            breakdown.self_shoot_bonus = 5.0e5;
            breakdown.total += breakdown.self_shoot_bonus;
        }
    }

    return breakdown;
}

} // namespace

double
gameAnalysisNearestOpponentDist( const rcsc::WorldModel & wm,
                               const rcsc::Vector2D & point )
{
    return diagNearestOpponentToPoint( PredictState( wm ), point );
}

double
gameAnalysisNearestOpponentDistToSegment( const rcsc::WorldModel & wm,
                                          const rcsc::Vector2D & from,
                                          const rcsc::Vector2D & to )
{
    double best = -1.0;
    const int samples = 5;
    for ( int i = 0; i <= samples; ++i )
    {
        const double t = static_cast< double >( i ) / static_cast< double >( samples );
        const rcsc::Vector2D p = from + ( to - from ) * t;
        const double d = gameAnalysisNearestOpponentDist( wm, p );
        if ( d >= 0.0 && ( best < 0.0 || d < best ) )
        {
            best = d;
        }
    }
    return best;
}

double
gameAnalysisDangerEvalForTarget( const rcsc::WorldModel & wm,
                               const rcsc::Vector2D & target )
{
    return diagDangerEvalForTarget( wm, target );
}

const ActionChainFirstStepCandidate *
gameAnalysisFindFirstStepCandidateForAction(
    const std::vector< ActionChainFirstStepCandidate > & candidates,
    const CooperativeAction & action )
{
    const ActionChainFirstStepCandidate * best_match = 0;

    for ( std::vector< ActionChainFirstStepCandidate >::const_iterator
              it = candidates.begin();
          it != candidates.end();
          ++it )
    {
        const CooperativeAction & candidate = it->pair.action();
        if ( candidate.category() != action.category() )
        {
            continue;
        }
        if ( candidate.kickCount() != action.kickCount() )
        {
            continue;
        }
        if ( candidate.targetPlayerUnum() != action.targetPlayerUnum() )
        {
            continue;
        }
        if ( candidate.targetPoint().isValid() != action.targetPoint().isValid() )
        {
            continue;
        }
        if ( candidate.targetPoint().isValid()
             && candidate.targetPoint().dist( action.targetPoint() ) > 0.2 )
        {
            continue;
        }
        if ( best_match == 0 || it->evaluation > best_match->evaluation )
        {
            best_match = &(*it);
        }
    }

    return best_match;
}

GameAnalysisCandidateScoreBreakdown
gameAnalysisBuildCandidateScoreBreakdown(
    const rcsc::WorldModel & wm,
    const ActionStatePair & pair,
    const bool danger_evaluation_enabled )
{
    GameAnalysisCandidateScoreBreakdown breakdown;
    const CooperativeAction & action = pair.action();
    const PredictState & state = pair.state();
    const rcsc::Vector2D target = action.targetPoint();

    breakdown.field = buildFieldScoreBreakdown( state, wm );
    breakdown.danger_evaluation_enabled = danger_evaluation_enabled;
    breakdown.safe_with_noise = action.safeWithNoise();
    breakdown.action_danger = action.danger();
    breakdown.safe_candidate = action.safeWithNoise() && action.danger() <= 0;
    breakdown.teammate_min_dif_cycle = action.M_tm_min_dif_cycle;
    breakdown.opponent_min_dif_cycle = action.M_opp_min_dif_cycle;

    if ( target.isValid() )
    {
        breakdown.target_abs_y = std::fabs( target.y );
        breakdown.progress_x = target.x - wm.ball().pos().x;
        breakdown.goal_distance_delta
            = gameAnalysisDistToGoal( wm, wm.ball().pos() )
              - gameAnalysisDistToGoal( wm, target );
        breakdown.centerline_distance = std::fabs( target.y );
        breakdown.nearest_opp_to_target = diagNearestOpponentToPoint( state, target );
    }

    breakdown.resulting_shoot_potential = diagShootPotential( state, wm );
    breakdown.resulting_state_can_shoot = breakdown.resulting_shoot_potential > 0.0;

    double score = breakdown.field.total;

    if ( wm.self().unum() == 8 || wm.self().unum() == 4 || wm.self().unum() == 10 )
    {
        if ( wm.ball().pos().x > 0.0 && wm.ball().pos().y > 15.0
             && target.isValid() && target.y < 15.0 )
        {
            breakdown.special_lane_bonus = 20.0;
            score += breakdown.special_lane_bonus;
        }
    }

    if ( ! wm.opponentsFromBall().empty()
         && wm.opponentsFromBall().front()
         && wm.opponentsFromBall().front()->distFromBall() < 2.5
         && action.kickCount() > 1
         && std::strcmp( action.description(), "strictThrough" ) != 0 )
    {
        breakdown.close_opp_multi_kick_penalty = -15.0;
        score += breakdown.close_opp_multi_kick_penalty;
    }

    const double raw_danger_eval
        = ( target.isValid() ? diagDangerEvalForTarget( wm, target ) : 0.0 );
    breakdown.raw_danger_eval = raw_danger_eval;
    breakdown.danger_eval_penalty
        = ( danger_evaluation_enabled ? -raw_danger_eval : 0.0 );
    score += breakdown.danger_eval_penalty;

    breakdown.spend_penalty = -static_cast< double >( state.spendTime() ) / 10.0;
    score += breakdown.spend_penalty;
    breakdown.pre_scale_score = score;

    if ( breakdown.safe_candidate )
    {
        const int opp_min = wm.interceptTable().opponentStep();
        const int kick_step = action.kickCount();
        if ( opp_min < kick_step )
        {
            breakdown.opp_can_intercept_before_kick = true;
            breakdown.intercept_scale *= 0.7;
        }
        else if ( opp_min <= kick_step )
        {
            breakdown.opp_can_intercept_before_kick_maybe = true;
            breakdown.intercept_scale *= 0.85;
        }
        score *= breakdown.intercept_scale;
    }

    return breakdown;
}
