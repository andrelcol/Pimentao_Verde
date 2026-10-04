#include "sample_field_evaluator_diagnostic.h"

#include "field_analyzer.h"
#include "predict_state.h"
#include "predict_player_object.h"

#include <rcsc/player/player_predicate.h>
#include <rcsc/common/server_param.h>
#include <rcsc/player/player_object.h>

#include <algorithm>
#include <cmath>
#include <cfloat>

using namespace rcsc;

static const int VALID_PLAYER_THRESHOLD = 8;

void
sampleFieldEvaluatorDecompose( const PredictState & state,
                             const WorldModel & wm,
                             SampleFieldEvaluatorComponents & out )
{
    out = SampleFieldEvaluatorComponents();
    const ServerParam & SP = ServerParam::i();
    const AbstractPlayerObject * holder = state.ballHolder();

    if ( ! holder )
    {
        out.invalid_holder = true;
        out.raw_total = - DBL_MAX / 2.0;
        return;
    }

    out.possession_owner_unum = holder->unum();
    out.holder_is_self = ( holder->unum() == state.self().unum() );

    const bool use_penalty_eval
        = ( wm.gameMode().type() == GameMode::PenaltyTaken_
            && wm.ball().pos().x < 0.0 );
    const bool use_wide_attacking_eval
        = ( ! use_penalty_eval
            && wm.ball().pos().absY() > 17.0
            && wm.ball().pos().x > 35.0 );

    out.eval_mode = ( use_penalty_eval
                      ? "evaluate_state_penalty"
                      : ( use_wide_attacking_eval
                          ? "evaluate_state2"
                          : "evaluate_state" ) );

    if ( state.ball().pos().x > + ( SP.pitchHalfLength() - 0.1 )
         && state.ball().pos().absY() < SP.goalHalfWidth() + 2.0 )
    {
        out.in_opponent_goal = true;
        out.shoot_open_angle = state.M_shoot_open_angle;
        out.in_goal_score = 1000.0 * state.M_shoot_open_angle;
        out.raw_total = out.in_goal_score;
        return;
    }

    if ( state.ball().pos().x < - ( SP.pitchHalfLength() - 0.1 )
         && state.ball().pos().absY() < SP.goalHalfWidth() )
    {
        out.raw_total = -1.0e+7;
        return;
    }

    if ( state.ball().pos().absX() > SP.pitchHalfLength()
         || state.ball().pos().absY() > SP.pitchHalfWidth() )
    {
        out.raw_total = - DBL_MAX / 2.0;
        return;
    }

    Vector2D eval_pos = state.ball().pos();
    if ( use_penalty_eval )
    {
        eval_pos.x *= ( wm.ball().pos().x < 0.0 ? -1.0 : 1.0 );
    }

    out.ball_x_term = eval_pos.x;
    out.dist_goal_term = std::max(
        0.0,
        40.0 - SP.theirTeamGoalPos().dist( eval_pos ) );

    if ( use_penalty_eval || use_wide_attacking_eval )
    {
        out.out_channel_bonus
            = std::max( std::max( std::max( 0.0, 25.0 - eval_pos.dist( Vector2D( 27.0, 15.0 ) ) ),
                                  std::max( 0.0, 25.0 - eval_pos.dist( Vector2D( 27.0, -15.0 ) ) ) ),
                        std::max( 0.0, 25.0 - eval_pos.dist( Vector2D( 27.0, 0.0 ) ) ) );
        out.goal_line_bonus
            = std::max( std::max( std::max( 0.0, 10.0 - eval_pos.dist( Vector2D( 48.0, 7.0 ) ) ),
                                  std::max( 0.0, 10.0 - eval_pos.dist( Vector2D( 48.0, -7.0 ) ) ) ),
                        std::max( 0.0, 10.0 - eval_pos.dist( Vector2D( 52.0, 0.0 ) ) ) ) * 2.5;
    }

    out.shoot_open_angle
        = FieldAnalyzer::can_shoot_from(
            out.holder_is_self,
            holder->pos(),
            state.getPlayers( new OpponentOrUnknownPlayerPredicate( state.ourSide() ) ),
            VALID_PLAYER_THRESHOLD );
    out.can_shoot_from = out.shoot_open_angle > 1.0e-6;

    if ( out.can_shoot_from )
    {
        out.shoot_bonus = 1.0e+6;
        if ( out.holder_is_self )
        {
            out.shoot_self_bonus = 5.0e+5;
        }
    }

    out.raw_total = out.ball_x_term + out.dist_goal_term
                    + out.out_channel_bonus + out.goal_line_bonus
                    + out.shoot_bonus + out.shoot_self_bonus;
}
