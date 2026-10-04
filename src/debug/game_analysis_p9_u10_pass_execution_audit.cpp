#include "game_analysis_p9_u10_pass_execution_audit.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/cooperative_action.h"
#include "../basic_actions/kick_table.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/player_agent.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>

namespace {

bool
diagReady( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    return setting
           && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog
           && setting->mGameAnalysis->mP9U10PassExecutionAudit
           && GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & w,
           const char * key,
           const rcsc::Vector2D & v )
{
    w.Key( key );
    w.StartObject();
    w.Key( "x" ); w.Double( v.x );
    w.Key( "y" ); w.Double( v.y );
    w.EndObject();
}

const char *
passDirectionLabel( const rcsc::Vector2D & from,
                    const rcsc::Vector2D & to )
{
    if ( ! from.isValid() || ! to.isValid() )
    {
        return "unknown";
    }
    const double dx = to.x - from.x;
    if ( dx > 3.0 )
    {
        return "forward";
    }
    if ( dx < -3.0 )
    {
        return "backward";
    }
    return "lateral";
}

double
nearestOpponentDist( const rcsc::WorldModel & wm,
                     const rcsc::Vector2D & point )
{
    double best = 1.0e10;
    for ( rcsc::PlayerObject::Cont::const_iterator it = wm.opponentsFromSelf().begin(),
              end = wm.opponentsFromSelf().end();
          it != end;
          ++it )
    {
        if ( ! ( *it ) || ! ( *it )->pos().isValid() )
        {
            continue;
        }
        best = std::min( best, ( *it )->pos().dist( point ) );
    }
    return best >= 1.0e9 ? -1.0 : best;
}

void
findPassCandidateRank( const ActionChainGraph & graph,
                       const int receiver_unum,
                       int * rank_out,
                       double * score_out )
{
    if ( rank_out )
    {
        *rank_out = -1;
    }
    if ( score_out )
    {
        *score_out = -1.0e10;
    }
    const std::vector< ActionChainFirstStepCandidate > & cands
        = graph.firstStepCandidates();
    int rank = 0;
    for ( std::size_t i = 0; i < cands.size(); ++i )
    {
        const CooperativeAction & act = cands[i].pair.action();
        if ( act.category() != CooperativeAction::Pass )
        {
            continue;
        }
        ++rank;
        if ( act.targetPlayerUnum() == receiver_unum )
        {
            if ( rank_out )
            {
                *rank_out = rank;
            }
            if ( score_out )
            {
                *score_out = cands[i].evaluation;
            }
            return;
        }
    }
}

void
writeKickModel( rapidjson::Writer< rapidjson::StringBuffer > & w,
                const rcsc::WorldModel & wm,
                const CooperativeAction & pass,
                const int max_step )
{
    const rcsc::Vector2D ball = wm.ball().pos();
    const rcsc::Vector2D target = pass.targetPoint();
    const double first_speed
        = rcsc::bound( 0.001, pass.firstBallSpeed(), rcsc::ServerParam::i().ballSpeedMax() );
    const double speed_thr = std::max( 0.0, first_speed * 0.96 );

    w.Key( "pass_model" );
    w.StartObject();
    writeVec2( w, "intended_target", target );
    w.Key( "intended_receiver" ); w.Int( pass.targetPlayerUnum() );
    w.Key( "intended_first_ball_speed" ); w.Double( first_speed );
    w.Key( "intended_kick_count" ); w.Int( pass.kickCount() );
    w.Key( "pass_description" );
    w.String( pass.description() ? pass.description() : "" );
    w.Key( "safe_with_noise" ); w.Bool( pass.safeWithNoise() );
    w.Key( "safe_with_noise_reason" );
    w.String( pass.safeWithNoiseReason() ? pass.safeWithNoiseReason() : "" );

    if ( ball.isValid() && target.isValid() )
    {
        const rcsc::AngleDeg global_angle = ( target - ball ).th();
        const double rel_deg = global_angle.degree() - wm.self().body().degree();
        w.Key( "pass_angle_global_deg" ); w.Double( global_angle.degree() );
        w.Key( "pass_angle_relative_body_deg" ); w.Double( rel_deg );
        w.Key( "pass_distance" ); w.Double( ball.dist( target ) );
        w.Key( "pass_direction" );
        w.String( passDirectionLabel( ball, target ) );
        w.Key( "pass_dx" ); w.Double( target.x - ball.x );
        w.Key( "pass_dy" ); w.Double( target.y - ball.y );
    }

    rcsc::Vector2D max_vel
        = KickTable::calc_max_velocity( ( target - ball ).th(),
                                        wm.self().kickRate(),
                                        wm.ball().vel() );
    w.Key( "kick_table_max_speed_one_step" ); w.Double( max_vel.r() );
    w.Key( "one_step_feasible" );
    w.Bool( max_vel.r2() >= std::pow( first_speed, 2 ) );

    KickTable::Sequence sequence;
    const bool sim_ok = KickTable::instance().simulate( wm,
                                                        target,
                                                        first_speed,
                                                        speed_thr,
                                                        max_step,
                                                        sequence );
    w.Key( "kick_table_simulate_ok" ); w.Bool( sim_ok );
    w.Key( "kick_table_sequence_steps" );
    w.Int( static_cast< int >( sequence.pos_list_.size() ) );
    w.Key( "kick_table_achieved_speed" ); w.Double( sequence.speed_ );
    w.Key( "kick_table_power" ); w.Double( sequence.power_ );

    if ( ! sequence.pos_list_.empty() )
    {
        const rcsc::Vector2D next = sequence.pos_list_.front();
        const rcsc::Vector2D vel = next - ball;
        const rcsc::Vector2D kick_accel = vel - wm.ball().vel();
        w.Key( "predicted_kick_power" );
        w.Double( kick_accel.r() / wm.self().kickRate() );
        w.Key( "predicted_kick_dir_body_deg" );
        w.Double( kick_accel.th().degree() - wm.self().body().degree() );
        w.Key( "predicted_kick_dir_global_deg" );
        w.Double( kick_accel.th().degree() );

        const char * keys[] = { "expected_ball_pos_plus1",
                                "expected_ball_pos_plus2",
                                "expected_ball_pos_plus3",
                                "expected_ball_pos_plus5" };
        const int idx[] = { 0, 1, 2, 4 };
        for ( int i = 0; i < 4; ++i )
        {
            if ( static_cast< int >( sequence.pos_list_.size() ) > idx[i] )
            {
                writeVec2( w, keys[i], sequence.pos_list_[idx[i]] );
            }
        }

        if ( target.isValid() )
        {
            const double d0 = ball.dist( target );
            const double d1 = sequence.pos_list_.front().dist( target );
            w.Key( "predicted_ball_toward_target_plus1" );
            w.Bool( d1 < d0 - 0.05 );
            w.Key( "predicted_target_dist_delta_plus1" );
            w.Double( d1 - d0 );
        }
    }

    w.Key( "expected_teammate_reach_cycle" );
    w.Int( wm.interceptTable().teammateStep() );
    w.Key( "expected_opponent_reach_cycle" );
    w.Int( wm.interceptTable().opponentStep() );
    w.Key( "strict_safety_margin_cycles" );
    w.Int( wm.interceptTable().opponentStep() - wm.interceptTable().teammateStep() );
    w.EndObject();
}

void
writePhysicalState( rapidjson::Writer< rapidjson::StringBuffer > & w,
                    const rcsc::WorldModel & wm,
                    const CooperativeAction & pass )
{
    const rcsc::Vector2D ball = wm.ball().pos();
    const rcsc::Vector2D target = pass.targetPoint();
    const rcsc::AbstractPlayerObject * receiver
        = wm.ourPlayer( pass.targetPlayerUnum() );

    w.Key( "physical_pre_kick" );
    w.StartObject();
    w.Key( "self_unum" ); w.Int( wm.self().unum() );
    writeVec2( w, "self_pos", wm.self().pos() );
    w.Key( "self_body_deg" ); w.Double( wm.self().body().degree() );
    w.Key( "self_neck_deg" ); w.Double( wm.self().neck().degree() );
    writeVec2( w, "ball_pos", ball );
    writeVec2( w, "ball_vel", wm.ball().vel() );
    writeVec2( w, "ball_relative_pos", wm.ball().rpos() );
    w.Key( "kickable_margin" );
    w.Double( wm.self().playerType().kickableMargin() );
    w.Key( "kick_rate" ); w.Double( wm.self().kickRate() );
    w.Key( "stamina" ); w.Double( wm.self().stamina() );
    w.Key( "effort" ); w.Double( wm.self().effort() );
    w.Key( "nearest_opponent_dist_self" );
    w.Double( wm.getDistOpponentNearestToSelf( 5, true ) );
    w.Key( "nearest_opponent_dist_ball" );
    w.Double( wm.opponentsFromBall().empty()
               ? -1.0
               : wm.opponentsFromBall().front()->distFromBall() );
    if ( target.isValid() )
    {
        w.Key( "nearest_opponent_dist_target" );
        w.Double( nearestOpponentDist( wm, target ) );
    }
    if ( receiver && receiver->pos().isValid() )
    {
        writeVec2( w, "receiver_pos", receiver->pos() );
        writeVec2( w, "receiver_vel", receiver->vel() );
        w.Key( "receiver_body_deg" ); w.Double( receiver->body().degree() );
        w.Key( "receiver_seen_pos_count" ); w.Int( receiver->seenPosCount() );
        if ( target.isValid() )
        {
            w.Key( "receiver_dist_to_target" );
            w.Double( receiver->pos().dist( target ) );
        }
    }
    w.EndObject();
}

void
writeChainSelection( rapidjson::Writer< rapidjson::StringBuffer > & w,
                       const rcsc::WorldModel & wm,
                       const CooperativeAction & pass,
                       const ActionChainGraph & graph )
{
    w.Key( "chain_selection" );
    w.StartObject();
    w.Key( "cycle" ); w.Int( wm.time().cycle() );
    w.Key( "action_type" ); w.String( "pass" );
    w.Key( "receiver_unum" ); w.Int( pass.targetPlayerUnum() );
    writeVec2( w, "target_point", pass.targetPoint() );
    w.Key( "chain_length" ); w.Int( static_cast< int >( graph.bestChainLength() ) );
    w.Key( "chain_evaluation" ); w.Double( graph.bestEvaluation() );
    w.Key( "final_choice_reason" );
    w.String( graph.finalChoiceReason() ? graph.finalChoiceReason() : "" );
    w.Key( "preference_applied" );
    w.Bool( graph.finalChoiceReason()
            && std::strstr( graph.finalChoiceReason(),
                            "p9_u10_wing_escape_preference" ) != 0 );

    int rank = -1;
    double score = -1.0e10;
    findPassCandidateRank( graph, pass.targetPlayerUnum(), &rank, &score );
    w.Key( "pass_candidate_rank" ); w.Int( rank );
    w.Key( "pass_candidate_score" ); w.Double( score );
    w.Key( "first_step_candidate_count" );
    w.Int( static_cast< int >( graph.firstStepCandidates().size() ) );
    w.EndObject();
}

void
writeKickCommand( rapidjson::Writer< rapidjson::StringBuffer > & w,
                  const P9U10PassExecutionAuditKickResult & kick )
{
    w.Key( "kick_command" );
    w.StartObject();
    w.Key( "executor_path" );
    w.String( kick.executor_path ? kick.executor_path : "" );
    w.Key( "smart_kick_path" );
    w.String( kick.smart_kick_path ? kick.smart_kick_path : "" );
    w.Key( "smart_kick_max_steps" ); w.Int( kick.smart_kick_max_steps );
    w.Key( "smart_kick_success" ); w.Bool( kick.smart_kick_success );
    w.Key( "smart_kick_hold_fallback" ); w.Bool( kick.smart_kick_hold_fallback );
    w.Key( "used_setplay_retry" ); w.Bool( kick.used_setplay_retry );
    w.Key( "command_type" );
    if ( kick.smart_kick_success )
    {
        w.String( "smart_kick" );
    }
    else if ( kick.smart_kick_hold_fallback )
    {
        w.String( "hold_ball_fallback" );
    }
    else
    {
        w.String( "unknown" );
    }
    w.EndObject();
}

void
emitEvent( rcsc::PlayerAgent * agent,
           const CooperativeAction & pass,
           const ActionChainGraph & graph,
           const P9U10PassExecutionAuditKickResult * kick_result,
           const char * defer_reason )
{
    const rcsc::WorldModel & wm = agent->world();
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > w( buffer );

    w.StartObject();
    w.Key( "type" ); w.String( "p9_u10_pass_execution_audit" );
    w.Key( "cycle" ); w.Int( wm.time().cycle() );
    w.Key( "unum" ); w.Int( wm.self().unum() );
    w.Key( "is_p9_u10" );
    w.Bool( wm.self().unum() == 9 && pass.targetPlayerUnum() == 10 );
    w.Key( "deferred" ); w.Bool( defer_reason != 0 );
    if ( defer_reason )
    {
        w.Key( "defer_reason" ); w.String( defer_reason );
    }

    writeChainSelection( w, wm, pass, graph );
    writePhysicalState( w, wm, pass );

    const int max_step = kick_result ? kick_result->smart_kick_max_steps : 1;
    writeKickModel( w, wm, pass, std::max( 1, max_step ) );

    if ( kick_result )
    {
        writeKickCommand( w, *kick_result );
    }

    gameAnalysisWriteTrainerContext( w );
    w.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisLogP9U10PassExecutionAudit( rcsc::PlayerAgent * agent,
                                        const CooperativeAction & pass,
                                        const ActionChainGraph & graph,
                                        const P9U10PassExecutionAuditKickResult & kick_result )
{
    if ( ! agent )
    {
        return;
    }
    const rcsc::WorldModel & wm = agent->world();
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    if ( pass.category() != CooperativeAction::Pass )
    {
        return;
    }
    emitEvent( agent, pass, graph, &kick_result, 0 );
}

void
gameAnalysisLogP9U10PassExecutionAuditDeferred( rcsc::PlayerAgent * agent,
                                                const CooperativeAction & pass,
                                                const ActionChainGraph & graph,
                                                const char * defer_reason )
{
    if ( ! agent || ! defer_reason || defer_reason[0] == '\0' )
    {
        return;
    }
    const rcsc::WorldModel & wm = agent->world();
    if ( ! diagReady( wm ) || wm.self().unum() != 9 )
    {
        return;
    }
    if ( pass.category() != CooperativeAction::Pass )
    {
        return;
    }
    emitEvent( agent, pass, graph, 0, defer_reason );
}
