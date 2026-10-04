#include "game_analysis_decision_log.h"

#include "game_analysis_logger.h"
#include "game_analysis_progression_log.h"
#include "game_analysis_context.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>
#include <rcsc/player/world_model.h>
#include <rcsc/player/player_object.h>

#include <cmath>
#include <cstring>

namespace {

void
writeVec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
           const char * key,
           const rcsc::Vector2D & v )
{
    writer.Key( key );
    writer.StartObject();
    writer.Key( "x" );
    writer.Double( v.x );
    writer.Key( "y" );
    writer.Double( v.y );
    writer.EndObject();
}

void
writeCommonFields( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                   const rcsc::WorldModel & wm )
{
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "play_mode" );
    writer.String( gameAnalysisPlayModeString( wm.gameMode() ).c_str() );
}

double
nearestOpponentDist( const rcsc::WorldModel & wm )
{
    const rcsc::PlayerObject::Cont & opps = wm.opponentsFromSelf();
    if ( opps.empty() || ! opps.front() )
    {
        return -1.0;
    }
    return opps.front()->distFromSelf();
}

double
nearestTeammateDist( const rcsc::WorldModel & wm )
{
    const rcsc::PlayerObject::Cont & tms = wm.teammatesFromSelf();
    if ( tms.empty() || ! tms.front() )
    {
        return -1.0;
    }
    return tms.front()->distFromSelf();
}

const rcsc::AbstractPlayerObject *
findTeammateAtPoint( const rcsc::WorldModel & wm,
                      const rcsc::Vector2D & point )
{
    const rcsc::AbstractPlayerObject * best = 0;
    double best_dist = 1000.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        if ( unum == wm.self().unum() )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 )
        {
            continue;
        }
        const double d = tm->pos().dist( point );
        if ( d < best_dist )
        {
            best_dist = d;
            best = tm;
        }
    }
    if ( best && best_dist > 8.0 )
    {
        return 0;
    }
    return best;
}

double
nearestOpponentToPoint( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & point )
{
    double best = -1.0;
    for ( int unum = 1; unum <= 11; ++unum )
    {
        const rcsc::AbstractPlayerObject * opp = wm.theirPlayer( unum );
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

void
writeScoreIfValid( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                   const char * key,
                   const double score )
{
    if ( score > -1.0e8 )
    {
        writer.Key( key );
        writer.Double( score );
    }
}

const char *
classifyPassDirection( const rcsc::Vector2D & self_pos,
                       const rcsc::Vector2D & target )
{
    if ( ! target.isValid() )
    {
        return "unknown";
    }
    const double dx = target.x - self_pos.x;
    if ( dx > 1.0 )
    {
        return "forward";
    }
    if ( dx < -1.0 )
    {
        return "backward";
    }
    return "lateral";
}

double
passAngleDeg( const rcsc::Vector2D & from,
              const rcsc::Vector2D & to )
{
    if ( ! from.isValid() || ! to.isValid() )
    {
        return -1.0;
    }
    return std::atan2( to.y - from.y, to.x - from.x ) * 180.0 / M_PI;
}

int
countForwardCentralOptions( const rcsc::WorldModel & wm,
                            const int selected_receiver_unum,
                            bool * selected_is_forward_central )
{
    const rcsc::Vector2D self_pos = wm.self().pos();
    int count = 0;
    bool selected_ok = false;
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == wm.self().unum() )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        const double dx = tm->pos().x - self_pos.x;
        const bool central = std::strcmp( gameAnalysisAttackLaneFromPos( tm->pos() ), "wing" ) != 0;
        const double pass_dist = tm->pos().dist( self_pos );
        const double opp_dist = nearestOpponentToPoint( wm, tm->pos() );
        const bool qualifies = dx > 1.0 && central && pass_dist <= 25.0 && opp_dist >= 3.5;
        if ( ! qualifies )
        {
            continue;
        }
        ++count;
        if ( unum == selected_receiver_unum )
        {
            selected_ok = true;
        }
    }
    if ( selected_is_forward_central )
    {
        *selected_is_forward_central = selected_ok;
    }
    return count;
}

int
countBackwardSafetyOptions( const rcsc::WorldModel & wm,
                            const int selected_receiver_unum,
                            bool * selected_is_backward )
{
    const rcsc::Vector2D self_pos = wm.self().pos();
    int count = 0;
    bool selected_ok = false;
    for ( int unum = 2; unum <= 11; ++unum )
    {
        if ( unum == wm.self().unum() )
        {
            continue;
        }
        const rcsc::AbstractPlayerObject * tm = wm.ourPlayer( unum );
        if ( ! tm || tm->unum() < 1 || ! tm->pos().isValid() )
        {
            continue;
        }
        const double dx = tm->pos().x - self_pos.x;
        const double pass_dist = tm->pos().dist( self_pos );
        const double opp_dist = nearestOpponentToPoint( wm, tm->pos() );
        const bool qualifies = dx < -1.0 && pass_dist <= 25.0 && opp_dist >= 3.0;
        if ( ! qualifies )
        {
            continue;
        }
        ++count;
        if ( unum == selected_receiver_unum )
        {
            selected_ok = true;
        }
    }
    if ( selected_is_backward )
    {
        *selected_is_backward = selected_ok;
    }
    return count;
}

}

/*-------------------------------------------------------------------*/

const char *
gameAnalysisDribbleDirection( const rcsc::WorldModel & wm,
                              const rcsc::Vector2D & target )
{
    if ( ! target.isValid() )
    {
        return "unknown";
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const double self_abs_y = std::fabs( self_pos.y );
    const double target_abs_y = std::fabs( target.y );

    if ( target.x > self_pos.x + 1.0 )
    {
        return "toward_goal";
    }
    if ( target_abs_y + 2.0 < self_abs_y )
    {
        return "toward_center";
    }
    if ( target_abs_y > self_abs_y + 2.0 )
    {
        return "toward_sideline";
    }
    return "other";
}

/*-------------------------------------------------------------------*/

void
gameAnalysisFillPassReceiver( const rcsc::WorldModel & wm,
                              const int receiver_unum,
                              const rcsc::Vector2D & receive_point,
                              GameAnalysisKickDecisionRecord & rec )
{
    rec.receiver_unum = receiver_unum;

    const rcsc::AbstractPlayerObject * receiver = wm.ourPlayer( receiver_unum );
    if ( receiver && receiver->unum() > 0 )
    {
        rec.receiver_lane = gameAnalysisAttackLaneFromPos( receiver->pos() );
        rec.receiver_dist_to_goal = gameAnalysisDistToGoal( wm, receiver->pos() );
    }
    else if ( receive_point.isValid() )
    {
        rec.receiver_lane = gameAnalysisAttackLaneFromPos( receive_point );
        rec.receiver_dist_to_goal = gameAnalysisDistToGoal( wm, receive_point );
    }

    const rcsc::Vector2D check_pos
        = ( receive_point.isValid()
            ? receive_point
            : ( receiver ? receiver->pos() : rcsc::Vector2D::INVALIDATED ) );
    if ( check_pos.isValid() )
    {
        rec.receiver_nearest_opp_dist = nearestOpponentToPoint( wm, check_pos );
    }
}

/*-------------------------------------------------------------------*/

bool
GameAnalysisDecisionLog::ready( const rcsc::WorldModel & wm )
{
    if ( ! Setting::i()->mGameAnalysis
         || ! Setting::i()->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return false;
    }

    return GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logKickDecision( const rcsc::WorldModel & wm,
                                          const GameAnalysisKickDecisionRecord & rec )
{
    if ( ! wm.self().isKickable() )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const bool final_third = gameAnalysisIsFinalThird( wm );
    const GameAnalysisFieldZone zone = gameAnalysisFieldZone( wm );
    const bool is_pass = rec.selected_action
        && std::strcmp( rec.selected_action, "pass" ) == 0;
    const bool is_dribble = rec.selected_action
        && std::strcmp( rec.selected_action, "dribble" ) == 0;
    const rcsc::Vector2D action_target
        = ( rec.target_point_valid ? rec.target_point : rcsc::Vector2D::INVALIDATED );

    const char * pass_direction = "";
    double receiver_x_relative_to_carrier = -1.0e10;
    double pass_distance = -1.0;
    double pass_angle_deg = -1.0;
    bool forward_central_option_existed_but_not_selected
        = rec.forward_central_option_existed_but_not_selected;
    int forward_central_option_count = rec.forward_central_option_count;
    int backward_pass_option_count = rec.backward_pass_option_count;
    if ( is_pass )
    {
        pass_direction = classifyPassDirection( self_pos, action_target );
        if ( action_target.isValid() )
        {
            receiver_x_relative_to_carrier = action_target.x - self_pos.x;
            pass_distance = self_pos.dist( action_target );
            pass_angle_deg = passAngleDeg( self_pos, action_target );
        }
        bool selected_is_forward_central = false;
        forward_central_option_count
            = countForwardCentralOptions( wm,
                                         rec.receiver_unum,
                                         &selected_is_forward_central );
        forward_central_option_existed_but_not_selected
            = ( forward_central_option_count > 0
                && ! selected_is_forward_central );
        backward_pass_option_count
            = countBackwardSafetyOptions( wm, rec.receiver_unum, 0 );
    }

    bool dribble_moves_forward = rec.dribble_moves_forward;
    bool dribble_moves_toward_center = rec.dribble_moves_toward_center;
    bool dribble_attempts_to_pass_opponent = rec.dribble_attempts_to_pass_opponent;
    double dribble_nearest_opp_before = rec.dribble_nearest_opp_before;
    double dribble_nearest_opp_after = rec.dribble_nearest_opp_after;
    if ( is_dribble && action_target.isValid() )
    {
        dribble_moves_forward = action_target.x > self_pos.x + 1.0;
        dribble_moves_toward_center
            = std::fabs( action_target.y ) + 1.0e-6 < std::fabs( self_pos.y );
        dribble_nearest_opp_before = nearestOpponentDist( wm );
        dribble_nearest_opp_after = nearestOpponentToPoint( wm, action_target );

        const rcsc::PlayerObject::Cont & opps = wm.opponentsFromSelf();
        if ( ! opps.empty() && opps.front() && opps.front()->pos().isValid() )
        {
            const rcsc::Vector2D opp_pos = opps.front()->pos();
            dribble_attempts_to_pass_opponent
                = ( dribble_nearest_opp_before >= 0.0
                    && dribble_nearest_opp_before <= 5.0
                    && action_target.x > opp_pos.x + 0.5 );
        }
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "kick_decision" );
    writeCommonFields( writer, wm );
    writer.Key( "kickable" );
    writer.Bool( true );
    writer.Key( "final_third" );
    writer.Bool( final_third );
    writer.Key( "world_model_frame" );
    writer.String( gameAnalysisWorldModelFrame() );
    writer.Key( "internal_ball_in_final_third" );
    writer.Bool( final_third );
    writer.Key( "internal_field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );

    if ( gameAnalysisPositionValid( self_pos ) )
    {
        writeVec2( writer, "self_pos", self_pos );
        writer.Key( "self_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( self_pos ) );
    }
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "ball_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( ball_pos ) );

    writer.Key( "self_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, self_pos ) );
    writer.Key( "ball_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, ball_pos ) );

    writer.Key( "nearest_opponent_dist" );
    writer.Double( nearestOpponentDist( wm ) );
    writer.Key( "nearest_teammate_dist" );
    writer.Double( nearestTeammateDist( wm ) );

    if ( rec.decision_path && rec.decision_path[0] != '\0' )
    {
        writer.Key( "decision_path" );
        writer.String( rec.decision_path );
    }
    if ( rec.selected_action && rec.selected_action[0] != '\0' )
    {
        writer.Key( "selected_action" );
        writer.String( rec.selected_action );
    }
    if ( rec.target_point_valid )
    {
        writeVec2( writer, "target_point", rec.target_point );
        writer.Key( "target_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( rec.target_point ) );
        writer.Key( "target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, rec.target_point ) );
    }

    if ( rec.receiver_unum > 0 )
    {
        writer.Key( "receiver_unum" );
        writer.Int( rec.receiver_unum );
    }
    if ( rec.receiver_lane && rec.receiver_lane[0] != '\0' )
    {
        writer.Key( "receiver_lane" );
        writer.String( rec.receiver_lane );
    }
    if ( rec.receiver_dist_to_goal >= 0.0 )
    {
        writer.Key( "receiver_dist_to_goal" );
        writer.Double( rec.receiver_dist_to_goal );
    }
    if ( rec.receiver_nearest_opp_dist >= 0.0 )
    {
        writer.Key( "receiver_nearest_opp_dist" );
        writer.Double( rec.receiver_nearest_opp_dist );
    }
    if ( is_pass )
    {
        writer.Key( "pass_direction" );
        writer.String( pass_direction && pass_direction[0] != '\0'
                           ? pass_direction
                           : "unknown" );
        writeScoreIfValid( writer, "receiver_x_relative_to_carrier",
                           receiver_x_relative_to_carrier );
        writeScoreIfValid( writer, "pass_distance", pass_distance );
        writeScoreIfValid( writer, "pass_angle_deg", pass_angle_deg );
        if ( forward_central_option_count >= 0 )
        {
            writer.Key( "forward_central_option_count" );
            writer.Int( forward_central_option_count );
        }
        if ( backward_pass_option_count >= 0 )
        {
            writer.Key( "backward_pass_option_count" );
            writer.Int( backward_pass_option_count );
        }
        writer.Key( "forward_central_option_existed_but_not_selected" );
        writer.Bool( forward_central_option_existed_but_not_selected );
    }

    if ( rec.chain_first_action_type && rec.chain_first_action_type[0] != '\0' )
    {
        writer.Key( "chain_first_action_type" );
        writer.String( rec.chain_first_action_type );
    }
    if ( rec.chain_length >= 0 )
    {
        writer.Key( "chain_length" );
        writer.Int( rec.chain_length );
    }
    if ( rec.chain_score > -1.0e8 )
    {
        writer.Key( "chain_score" );
        writer.Double( rec.chain_score );
    }
    writer.Key( "chain_has_shoot_candidate" );
    writer.Bool( rec.chain_has_shoot_candidate );

    if ( rec.dribble_direction && rec.dribble_direction[0] != '\0' )
    {
        writer.Key( "dribble_direction" );
        writer.String( rec.dribble_direction );
    }
    if ( is_dribble )
    {
        writer.Key( "dribble_moves_forward" );
        writer.Bool( dribble_moves_forward );
        writer.Key( "dribble_moves_toward_center" );
        writer.Bool( dribble_moves_toward_center );
        writer.Key( "dribble_attempts_to_pass_opponent" );
        writer.Bool( dribble_attempts_to_pass_opponent );
        if ( dribble_nearest_opp_before >= 0.0 )
        {
            writer.Key( "dribble_nearest_opp_before" );
            writer.Double( dribble_nearest_opp_before );
        }
        if ( dribble_nearest_opp_after >= 0.0 )
        {
            writer.Key( "dribble_nearest_opp_after" );
            writer.Double( dribble_nearest_opp_after );
        }
    }
    if ( rec.offensive_kick_variant && rec.offensive_kick_variant[0] != '\0' )
    {
        writer.Key( "offensive_kick_variant" );
        writer.String( rec.offensive_kick_variant );
    }

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
    gameAnalysisProgressionOnKickDecision( wm, rec );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logCentralizingDribble( const rcsc::WorldModel & wm,
                                                 const bool centralizing_enabled,
                                                 const bool centralizing_applied,
                                                 const rcsc::Vector2D & old_target,
                                                 const rcsc::Vector2D & new_target )
{
    if ( ! centralizing_enabled )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "centralizing_dribble" );
    writeCommonFields( writer, wm );
    writer.Key( "centralizing_dribble_enabled" );
    writer.Bool( centralizing_enabled );
    writer.Key( "centralizing_dribble_applied" );
    writer.Bool( centralizing_applied );
    writeVec2( writer, "old_target", old_target );
    if ( centralizing_applied )
    {
        writeVec2( writer, "new_target", new_target );
    }
    writer.Key( "old_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( old_target ) );
    if ( centralizing_applied )
    {
        writer.Key( "new_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( new_target ) );
    }
    writer.Key( "self_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, wm.self().pos() ) );
    writer.Key( "target_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, centralizing_applied ? new_target : old_target ) );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logCentralizingChainDribble( const rcsc::WorldModel & wm,
                                                      const bool centralizing_enabled,
                                                      const bool centralizing_applied,
                                                      const rcsc::Vector2D & old_target,
                                                      const rcsc::Vector2D & new_target,
                                                      const double chain_score,
                                                      const int chain_length )
{
    if ( ! centralizing_enabled )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "centralizing_chain_dribble" );
    writeCommonFields( writer, wm );
    writer.Key( "centralizing_chain_dribble_enabled" );
    writer.Bool( centralizing_enabled );
    writer.Key( "centralizing_chain_dribble_applied" );
    writer.Bool( centralizing_applied );
    writeVec2( writer, "old_target", old_target );
    if ( centralizing_applied )
    {
        writeVec2( writer, "new_target", new_target );
    }
    writer.Key( "old_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( old_target ) );
    if ( centralizing_applied )
    {
        writer.Key( "new_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( new_target ) );
    }
    writer.Key( "self_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, wm.self().pos() ) );
    writer.Key( "target_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, centralizing_applied ? new_target : old_target ) );
    if ( chain_length >= 0 )
    {
        writer.Key( "chain_length" );
        writer.Int( chain_length );
    }
    if ( chain_score > -1.0e8 )
    {
        writer.Key( "chain_score" );
        writer.Double( chain_score );
    }
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logCentralizingChainDribbleCandidate( const rcsc::WorldModel & wm,
                                                               const bool applied,
                                                               const char * skip_reason,
                                                               const rcsc::Vector2D & old_target,
                                                               const rcsc::Vector2D & new_target,
                                                               const double chain_score,
                                                               const int chain_length,
                                                               const bool internal_final_third,
                                                               const bool approach_zone )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "centralizing_chain_dribble_candidate" );
    writeCommonFields( writer, wm );
    writer.Key( "applied" );
    writer.Bool( applied );
    if ( skip_reason && skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( skip_reason );
    }

    writer.Key( "self_x" );
    writer.Double( self_pos.x );
    writer.Key( "self_y" );
    writer.Double( self_pos.y );
    if ( old_target.isValid() )
    {
        writer.Key( "target_x" );
        writer.Double( old_target.x );
        writer.Key( "target_y" );
        writer.Double( old_target.y );
        writer.Key( "old_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( old_target ) );
    }
    writer.Key( "internal_final_third" );
    writer.Bool( internal_final_third );
    writer.Key( "approach_zone" );
    writer.Bool( approach_zone );

    if ( applied && old_target.isValid() )
    {
        writeVec2( writer, "old_target", old_target );
        writeVec2( writer, "new_target", new_target );
        writer.Key( "new_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( new_target ) );
        writer.Key( "self_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, self_pos ) );
        writer.Key( "target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, new_target ) );
        if ( chain_length >= 0 )
        {
            writer.Key( "chain_length" );
            writer.Int( chain_length );
        }
        if ( chain_score > -1.0e8 )
        {
            writer.Key( "chain_score" );
            writer.Double( chain_score );
        }
    }

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logChainActionCandidates(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const rcsc::Vector2D & selected_target,
    const bool selected_target_valid,
    const ChainCandidateSummary & summary,
    const std::vector< ChainCandidateRow > & top_candidates )
{
    if ( ! wm.self().isKickable() )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "chain_action_candidates" );
    writeCommonFields( writer, wm );
    gameAnalysisWriteTrainerContext( writer );
    writer.Key( "kickable" );
    writer.Bool( true );
    writeVec2( writer, "self_pos", self_pos );
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "self_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( self_pos ) );
    writer.Key( "ball_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( ball_pos ) );
    writer.Key( "self_dist_to_goal" );
    writer.Double( gameAnalysisDistToGoal( wm, self_pos ) );

    if ( selected_action && selected_action[0] != '\0' )
    {
        writer.Key( "selected_action" );
        writer.String( selected_action );
    }
    if ( summary.selected_candidate_action_type
         && summary.selected_candidate_action_type[0] != '\0' )
    {
        writer.Key( "selected_candidate_action_type" );
        writer.String( summary.selected_candidate_action_type );
    }
    writeScoreIfValid( writer, "selected_score", summary.selected_score );
    writeScoreIfValid( writer, "selected_chain_score", summary.selected_chain_score );
    if ( selected_target_valid )
    {
        writeVec2( writer, "selected_target", selected_target );
        writer.Key( "selected_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( selected_target ) );
        writer.Key( "selected_target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, selected_target ) );
    }
    else if ( summary.selected_lane && summary.selected_lane[0] != '\0' )
    {
        writer.Key( "selected_lane" );
        writer.String( summary.selected_lane );
    }

    writer.Key( "first_step_candidate_total" );
    writer.Int( summary.first_step_total );
    writer.Key( "logged_top_n" );
    writer.Int( summary.logged_top_n );
    writer.Key( "wing_candidate_count" );
    writer.Int( summary.wing_candidate_count );
    writer.Key( "half_space_candidate_count" );
    writer.Int( summary.half_space_candidate_count );
    writer.Key( "center_candidate_count" );
    writer.Int( summary.center_candidate_count );
    writer.Key( "pass_candidate_count" );
    writer.Int( summary.pass_candidate_count );
    writer.Key( "dribble_candidate_count" );
    writer.Int( summary.dribble_candidate_count );
    writer.Key( "shoot_candidate_count" );
    writer.Int( summary.shoot_candidate_count );
    const double self_dist_to_goal = gameAnalysisDistToGoal( wm, self_pos );
    const bool inside17 = self_dist_to_goal <= 17.0 + 1.0e-6;
    const bool inside30 = self_dist_to_goal <= 30.0 + 1.0e-6;
    writer.Key( "inside17_context" );
    writer.Bool( inside17 );
    writer.Key( "inside30_context" );
    writer.Bool( inside30 );
    const bool selected_is_shoot
        = selected_action && std::strcmp( selected_action, "shoot" ) == 0;
    const bool shoot_diag_context = inside17 || inside30;
    const char * shoot_not_selected_reason = "";
    if ( shoot_diag_context )
    {
        if ( summary.shoot_candidate_count <= 0 )
        {
            if ( summary.chain_shoot_absence_reason
                 && summary.chain_shoot_absence_reason[0] != '\0' )
            {
                shoot_not_selected_reason = summary.chain_shoot_absence_reason;
            }
            else
            {
                shoot_not_selected_reason = "not_generated";
            }
        }
        else if ( selected_is_shoot )
        {
            shoot_not_selected_reason = "generated_and_selected";
        }
        else if ( summary.best_shoot_score <= -1.0e9 )
        {
            shoot_not_selected_reason = "generated_but_unsafe";
        }
        else if ( summary.selected_score > summary.best_shoot_score + 1.0e-6 )
        {
            shoot_not_selected_reason = "generated_but_lower_score";
        }
        else
        {
            shoot_not_selected_reason = "unknown";
        }
    }
    writer.Key( "shoot_not_selected_reason" );
    writer.String( shoot_not_selected_reason );
    if ( shoot_diag_context )
    {
        writer.Key( "actgen_can_shoot_open_angle" );
        writer.Double( summary.actgen_can_shoot_open_angle );
        writeScoreIfValid( writer, "best_shoot_candidate_score", summary.best_shoot_score );
        if ( summary.selected_candidate_action_type
             && summary.selected_candidate_action_type[0] != '\0' )
        {
            writer.Key( "selected_action_type" );
            writer.String( summary.selected_candidate_action_type );
        }
        writeScoreIfValid( writer, "selected_action_score", summary.selected_score );
        if ( selected_target_valid )
        {
            writeVec2( writer, "selected_action_target", selected_target );
        }
        if ( summary.chain_shoot_absence_reason
             && summary.chain_shoot_absence_reason[0] != '\0' )
        {
            writer.Key( "chain_shoot_absence_reason" );
            writer.String( summary.chain_shoot_absence_reason );
        }
        if ( summary.best_non_shoot_action_type
             && summary.best_non_shoot_action_type[0] != '\0' )
        {
            writer.Key( "best_non_shoot_action_type" );
            writer.String( summary.best_non_shoot_action_type );
            writeScoreIfValid( writer, "best_non_shoot_score", summary.best_non_shoot_score );
        }
    }
    writer.Key( "half_space_pass_candidate_count" );
    writer.Int( summary.half_space_pass_candidate_count );
    writer.Key( "center_pass_candidate_count" );
    writer.Int( summary.center_pass_candidate_count );
    writer.Key( "half_space_dribble_candidate_count" );
    writer.Int( summary.half_space_dribble_candidate_count );
    writer.Key( "center_dribble_candidate_count" );
    writer.Int( summary.center_dribble_candidate_count );
    writer.Key( "has_wing_candidate" );
    writer.Bool( summary.has_wing_candidate );
    writer.Key( "has_half_space_candidate" );
    writer.Bool( summary.has_half_space_candidate );
    writer.Key( "has_center_candidate" );
    writer.Bool( summary.has_center_candidate );
    writer.Key( "central_candidate_existed" );
    writer.Bool( summary.central_candidate_existed );
    writer.Key( "selected_wing_over_better_central" );
    writer.Bool( summary.selected_wing_over_better_central );
    writer.Key( "any_reduces_abs_y" );
    writer.Bool( summary.any_reduces_abs_y );
    writer.Key( "any_inside_30m" );
    writer.Bool( summary.any_inside_30m );
    writer.Key( "any_approaches_30m" );
    writer.Bool( summary.any_approaches_30m );
    writeScoreIfValid( writer, "best_wing_score", summary.best_wing_score );
    writeScoreIfValid( writer, "best_half_space_score", summary.best_half_space_score );
    writeScoreIfValid( writer, "best_center_score", summary.best_center_score );
    writeScoreIfValid( writer, "best_pass_score", summary.best_pass_score );
    writeScoreIfValid( writer, "best_dribble_score", summary.best_dribble_score );
    writeScoreIfValid( writer, "best_shoot_score", summary.best_shoot_score );
    writeScoreIfValid( writer, "best_hold_score", summary.best_hold_score );
    writeScoreIfValid( writer, "best_central_or_half_score",
                       summary.best_central_or_half_score );
    if ( summary.best_central_or_half_lane
         && summary.best_central_or_half_lane[0] != '\0' )
    {
        writer.Key( "best_central_or_half_lane" );
        writer.String( summary.best_central_or_half_lane );
    }
    writer.Key( "score_gap_selected_minus_best_central" );
    writer.Double( summary.score_gap_selected_minus_best_central );

    writer.Key( "top_candidates" );
    writer.StartArray();
    int rank = 1;
    for ( std::vector< ChainCandidateRow >::const_iterator it = top_candidates.begin();
          it != top_candidates.end();
          ++it, ++rank )
    {
        writer.StartObject();
        writer.Key( "rank" );
        writer.Int( rank );
        writer.Key( "action_type" );
        writer.String( it->action_type && it->action_type[0] != '\0'
                           ? it->action_type
                           : "unknown" );
        writer.Key( "candidate_action_type" );
        writer.String( it->candidate_action_type && it->candidate_action_type[0] != '\0'
                           ? it->candidate_action_type
                           : ( it->action_type && it->action_type[0] != '\0'
                                   ? it->action_type
                                   : "unknown" ) );
        writer.Key( "evaluation" );
        writer.Double( it->evaluation );
        writeScoreIfValid( writer, "self_x", it->self_x );
        if ( it->target.isValid() )
        {
            writeVec2( writer, "target_point", it->target );
            writer.Key( "target_lane" );
            writer.String( gameAnalysisAttackLaneFromPos( it->target ) );
            writer.Key( "candidate_lane" );
            writer.String( gameAnalysisAttackLaneFromPos( it->target ) );
            writer.Key( "target_dist_to_goal" );
            writer.Double( gameAnalysisDistToGoal( wm, it->target ) );
            writer.Key( "moves_toward_center" );
            writer.Bool( std::fabs( it->target.y ) + 1.0e-6 < std::fabs( self_pos.y ) );
            writer.Key( "reduces_abs_y" );
            writer.Bool( std::fabs( it->target.y ) + 1.0e-6 < std::fabs( self_pos.y ) );
            writer.Key( "moves_inside_30m" );
            writer.Bool( gameAnalysisDistToGoal( wm, it->target ) <= 30.0 );
            writer.Key( "approaches_30m_gate" );
            writer.Bool( gameAnalysisDistToGoal( wm, self_pos ) > 30.0
                         && gameAnalysisDistToGoal( wm, it->target )
                                < gameAnalysisDistToGoal( wm, self_pos ) );
        }
        else if ( it->candidate_lane && it->candidate_lane[0] != '\0' )
        {
            writer.Key( "candidate_lane" );
            writer.String( it->candidate_lane );
        }
        writeScoreIfValid( writer, "target_abs_y", it->target_abs_y );
        writeScoreIfValid( writer, "progress_x", it->progress_x );
        writeScoreIfValid( writer, "goal_distance_delta", it->goal_distance_delta );
        writeScoreIfValid( writer, "centerline_distance", it->centerline_distance );
        writeScoreIfValid( writer, "nearest_opp_to_target", it->nearest_opp_to_target );
        if ( it->field_eval_mode && it->field_eval_mode[0] != '\0' )
        {
            writer.Key( "field_eval_mode" );
            writer.String( it->field_eval_mode );
        }
        writeScoreIfValid( writer, "base_field_score", it->base_field_score );
        writeScoreIfValid( writer, "base_ball_x", it->base_ball_x );
        writeScoreIfValid( writer, "base_goal_distance_bonus", it->base_goal_distance_bonus );
        writeScoreIfValid( writer, "base_out_channel_bonus", it->base_out_channel_bonus );
        writeScoreIfValid( writer, "base_goal_line_bonus", it->base_goal_line_bonus );
        writeScoreIfValid( writer, "base_shoot_bonus", it->base_shoot_bonus );
        writeScoreIfValid( writer, "base_self_shoot_bonus", it->base_self_shoot_bonus );
        writer.Key( "has_explicit_centrality_reward" );
        writer.Bool( it->has_explicit_centrality_reward );
        writer.Key( "has_explicit_abs_y_penalty" );
        writer.Bool( it->has_explicit_abs_y_penalty );
        writer.Key( "resulting_state_can_shoot" );
        writer.Bool( it->resulting_state_can_shoot );
        writeScoreIfValid( writer, "resulting_shoot_potential", it->resulting_shoot_potential );
        writer.Key( "danger_evaluation_enabled" );
        writer.Bool( it->danger_evaluation_enabled );
        writer.Key( "safe_candidate" );
        writer.Bool( it->safe_candidate );
        writer.Key( "safe_with_noise" );
        writer.Bool( it->safe_with_noise );
        writer.Key( "action_danger" );
        writer.Int( it->action_danger );
        if ( it->teammate_min_dif_cycle >= 0 )
        {
            writer.Key( "teammate_min_dif_cycle" );
            writer.Int( it->teammate_min_dif_cycle );
        }
        if ( it->opponent_min_dif_cycle >= 0 )
        {
            writer.Key( "opponent_min_dif_cycle" );
            writer.Int( it->opponent_min_dif_cycle );
        }
        writeScoreIfValid( writer, "special_lane_bonus", it->special_lane_bonus );
        writeScoreIfValid( writer, "close_opp_multi_kick_penalty", it->close_opp_multi_kick_penalty );
        writeScoreIfValid( writer, "danger_eval_penalty", it->danger_eval_penalty );
        writeScoreIfValid( writer, "spend_penalty", it->spend_penalty );
        writeScoreIfValid( writer, "pre_scale_score", it->pre_scale_score );
        writeScoreIfValid( writer, "intercept_scale", it->intercept_scale );
        writer.Key( "centrality_reward_enabled" );
        writer.Bool( it->centrality_reward_enabled );
        writer.Key( "centrality_reward_applied" );
        writer.Bool( it->centrality_reward_applied );
        writeScoreIfValid( writer, "centrality_reward_value", it->centrality_reward_value );
        writer.Key( "approach_central_lane_reward_enabled" );
        writer.Bool( it->approach_central_lane_reward_enabled );
        writer.Key( "approach_central_lane_reward_applied" );
        writer.Bool( it->approach_central_lane_reward_applied );
        writeScoreIfValid( writer, "approach_central_lane_reward_value",
                           it->approach_central_lane_reward_value );
        writeScoreIfValid( writer, "candidate_abs_y", it->candidate_abs_y );
        writeScoreIfValid( writer, "candidate_x", it->candidate_x );
        writeScoreIfValid( writer, "score_before_centrality", it->score_before_centrality );
        writeScoreIfValid( writer, "score_after_centrality", it->score_after_centrality );
        writeScoreIfValid( writer, "score_before_approach_central_reward",
                           it->score_before_approach_central_reward );
        writeScoreIfValid( writer, "score_after_approach_central_reward",
                           it->score_after_approach_central_reward );
        writer.Key( "opp_can_intercept_before_kick" );
        writer.Bool( it->opp_can_intercept_before_kick );
        writer.Key( "opp_can_intercept_before_kick_maybe" );
        writer.Bool( it->opp_can_intercept_before_kick_maybe );
        if ( it->receiver_unum > 0 )
        {
            writer.Key( "receiver_unum" );
            writer.Int( it->receiver_unum );
        }
        writer.Key( "receiver_exists" );
        writer.Bool( it->receiver_exists );
        if ( it->receiver_lane && it->receiver_lane[0] != '\0' )
        {
            writer.Key( "receiver_lane" );
            writer.String( it->receiver_lane );
        }
        if ( it->receiver_dist_to_goal >= 0.0 )
        {
            writer.Key( "receiver_dist_to_goal" );
            writer.Double( it->receiver_dist_to_goal );
        }
        if ( it->receiver_nearest_opp_dist >= 0.0 )
        {
            writer.Key( "receiver_nearest_opp_dist" );
            writer.Double( it->receiver_nearest_opp_dist );
        }
        writer.EndObject();
    }
    writer.EndArray();

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logChainActionFinalChoice(
    const rcsc::WorldModel & wm,
    const ChainActionFinalChoiceRecord & rec )
{
    if ( ! wm.self().isKickable() )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    const rcsc::Vector2D self_pos = wm.self().pos();
    const rcsc::Vector2D ball_pos = wm.ball().pos();
    const GameAnalysisFieldZone zone = gameAnalysisFieldZone( wm );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "chain_action_final_choice" );
    writeCommonFields( writer, wm );
    writer.Key( "kickable" );
    writer.Bool( true );
    writeVec2( writer, "self_pos", self_pos );
    writeVec2( writer, "ball_pos", ball_pos );
    writer.Key( "internal_field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );
    writer.Key( "self_lane" );
    writer.String( gameAnalysisAttackLaneFromPos( self_pos ) );

    writer.Key( "central_raw_tiebreak_enabled" );
    writer.Bool( rec.central_raw_tiebreak_enabled );
    writer.Key( "central_raw_tiebreak_applied" );
    writer.Bool( rec.central_raw_tiebreak_applied );
    writeScoreIfValid( writer, "score_margin", rec.score_margin );

    if ( rec.raw_original_action_type && rec.raw_original_action_type[0] != '\0' )
    {
        writer.Key( "raw_original_action_type" );
        writer.String( rec.raw_original_action_type );
    }
    if ( rec.raw_original_target.isValid() )
    {
        writeVec2( writer, "raw_original_target", rec.raw_original_target );
        writer.Key( "raw_original_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( rec.raw_original_target ) );
        writer.Key( "raw_original_target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, rec.raw_original_target ) );
    }
    writeScoreIfValid( writer, "raw_original_score", rec.raw_original_score );

    if ( rec.raw_best_action_type && rec.raw_best_action_type[0] != '\0' )
    {
        writer.Key( "raw_best_action_type" );
        writer.String( rec.raw_best_action_type );
    }
    if ( rec.raw_best_target.isValid() )
    {
        writeVec2( writer, "raw_best_target", rec.raw_best_target );
        writer.Key( "raw_best_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( rec.raw_best_target ) );
        writer.Key( "raw_best_target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, rec.raw_best_target ) );
    }
    writeScoreIfValid( writer, "raw_best_score", rec.raw_best_score );

    if ( rec.replacement_action_type && rec.replacement_action_type[0] != '\0' )
    {
        writer.Key( "replacement_action_type" );
        writer.String( rec.replacement_action_type );
    }
    if ( rec.replacement_target.isValid() )
    {
        writeVec2( writer, "replacement_target", rec.replacement_target );
        writer.Key( "replacement_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( rec.replacement_target ) );
        writer.Key( "replacement_target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, rec.replacement_target ) );
    }
    writeScoreIfValid( writer, "replacement_score", rec.replacement_score );

    if ( rec.final_selected_action_type && rec.final_selected_action_type[0] != '\0' )
    {
        writer.Key( "final_selected_action_type" );
        writer.String( rec.final_selected_action_type );
    }
    if ( rec.final_selected_target.isValid() )
    {
        writeVec2( writer, "final_selected_target", rec.final_selected_target );
        writer.Key( "final_selected_lane" );
        writer.String( gameAnalysisAttackLaneFromPos( rec.final_selected_target ) );
        writer.Key( "final_selected_target_dist_to_goal" );
        writer.Double( gameAnalysisDistToGoal( wm, rec.final_selected_target ) );
    }
    writeScoreIfValid( writer, "final_selected_score", rec.final_selected_score );

    writer.Key( "final_choice_differs_from_raw" );
    writer.Bool( rec.final_choice_differs_from_raw );
    writer.Key( "lane_changed" );
    writer.String( rec.lane_changed ? rec.lane_changed : "unchanged" );
    writer.Key( "action_changed" );
    writer.String( rec.action_changed ? rec.action_changed : "unchanged" );
    writer.Key( "choose_better_changed_tiebreak" );
    writer.Bool( rec.choose_better_changed_tiebreak );

    if ( rec.reason && rec.reason[0] != '\0' )
    {
        writer.Key( "reason" );
        writer.String( rec.reason );
    }
    if ( rec.executed_action && rec.executed_action[0] != '\0' )
    {
        writer.Key( "executed_action" );
        writer.String( rec.executed_action );
    }

    writer.Key( "central_candidate_existed" );
    writer.Bool( rec.central_candidate_existed );
    writeScoreIfValid( writer, "best_central_or_half_score",
                       rec.best_central_or_half_score );
    writeScoreIfValid( writer, "score_gap_final_minus_best_central",
                       rec.score_gap_final_minus_best_central );
    writeScoreIfValid( writer, "score_gap_final_minus_raw_best",
                       rec.score_gap_final_minus_raw_best );

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

namespace {

void
writeLineNearMissObject(
    rapidjson::Writer< rapidjson::StringBuffer > & writer,
    const char * key,
    const GameAnalysisDecisionLog::LineBreakPassPreferenceLineNearMiss & nm )
{
    if ( ! nm.valid )
    {
        return;
    }

    writer.Key( key );
    writer.StartObject();
    if ( nm.receiver_unum > 0 )
    {
        writer.Key( "receiver_unum" );
        writer.Int( nm.receiver_unum );
    }
    if ( nm.target.isValid() )
    {
        writeVec2( writer, "target", nm.target );
    }
    if ( nm.lane && nm.lane[0] != '\0' )
    {
        writer.Key( "lane" );
        writer.String( nm.lane );
    }
    writeScoreIfValid( writer, "score", nm.score );
    writeScoreIfValid( writer, "selected_score", nm.selected_score );
    writeScoreIfValid( writer, "score_gap_to_selected", nm.score_gap_to_selected );
    writeScoreIfValid( writer, "target_x_gain", nm.target_x_gain );
    writeScoreIfValid( writer, "reference_line_x", nm.reference_line_x );
    writeScoreIfValid( writer, "target_x_minus_line", nm.target_x_minus_line );
    writeScoreIfValid( writer, "target_x", nm.target_x );
    if ( nm.receiver_mark_dist >= 0.0 )
    {
        writer.Key( "receiver_mark_dist" );
        writer.Double( nm.receiver_mark_dist );
    }
    writer.Key( "danger_eval" );
    writer.Int( nm.danger_eval );
    writer.Key( "safe_candidate" );
    writer.Bool( nm.safe_candidate );
    writer.EndObject();
}

} // namespace

/*-------------------------------------------------------------------*/

void
GameAnalysisDecisionLog::logLineBreakPassPreference(
    const rcsc::WorldModel & wm,
    const LineBreakPassPreferenceRecord & rec )
{
    if ( ! wm.self().isKickable() )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "line_break_pass_preference" );
    writeCommonFields( writer, wm );
    writer.Key( "kickable" );
    writer.Bool( true );

    writer.Key( "line_break_pass_preference_enabled" );
    writer.Bool( rec.line_break_pass_preference_enabled );
    writer.Key( "line_break_pass_preference_dry_run" );
    writer.Bool( rec.line_break_pass_preference_dry_run );
    writer.Key( "line_break_pass_preference_applied" );
    writer.Bool( rec.line_break_pass_preference_applied );
    writer.Key( "progressive_pass_tier_bonus_enabled" );
    writer.Bool( rec.progressive_pass_tier_bonus_enabled );
    writer.Key( "progressive_pass_tier_bonus_applied" );
    writer.Bool( rec.progressive_pass_tier_bonus_applied );
    writer.Key( "original_selected_receiver" );
    writer.Int( rec.original_selected_receiver );
    writer.Key( "original_selected_tier" );
    writer.Int( rec.original_selected_tier );
    writer.Key( "original_selected_score" );
    writer.Double( rec.original_selected_score );
    writer.Key( "final_selected_receiver" );
    writer.Int( rec.final_selected_receiver );
    writer.Key( "final_selected_tier" );
    writer.Int( rec.final_selected_tier );
    writer.Key( "final_selected_score" );
    writer.Double( rec.final_selected_score );
    writer.Key( "candidate_receiver" );
    writer.Int( rec.progressive_bonus_candidate_receiver );
    writer.Key( "candidate_tier" );
    writer.Int( rec.progressive_bonus_candidate_tier );
    writeScoreIfValid( writer, "candidate_score_before", rec.progressive_bonus_candidate_score_before );
    writeScoreIfValid( writer, "candidate_score_after", rec.progressive_bonus_candidate_score_after );
    writeScoreIfValid( writer, "bonus_value", rec.progressive_bonus_value );
    if ( rec.progressive_bonus_risk_class && rec.progressive_bonus_risk_class[0] != '\0' )
    {
        writer.Key( "risk_class" );
        writer.String( rec.progressive_bonus_risk_class );
    }
    writer.Key( "normalized_intercept_margin" );
    writer.Int( rec.progressive_bonus_normalized_intercept_margin );
    writeScoreIfValid( writer, "receiver_mark_dist_bonus_candidate",
                       rec.progressive_bonus_receiver_mark_dist );
    writeScoreIfValid( writer, "target_x_gain_bonus_candidate",
                       rec.progressive_bonus_target_x_gain );
    writeScoreIfValid( writer, "target_dist_to_goal_bonus_candidate",
                       rec.progressive_bonus_target_dist_to_goal );
    writer.Key( "selected_tier_before" );
    writer.Int( rec.selected_tier_before_bonus );
    if ( rec.selected_action_before_bonus && rec.selected_action_before_bonus[0] != '\0' )
    {
        writer.Key( "selected_action_before" );
        writer.String( rec.selected_action_before_bonus );
    }
    writeScoreIfValid( writer, "selected_score_before", rec.selected_score_before_bonus );
    if ( rec.final_selected_after_bonus && rec.final_selected_after_bonus[0] != '\0' )
    {
        writer.Key( "final_selected_after_bonus" );
        writer.String( rec.final_selected_after_bonus );
    }
    writer.Key( "bonus_changed_selection" );
    writer.Bool( rec.bonus_changed_selection );
    writer.Key( "winning_bonus_changed_selection" );
    writer.Bool( rec.winning_bonus_changed_selection );
    writer.Key( "winning_bonus_receiver" );
    writer.Int( rec.winning_bonus_receiver );
    writer.Key( "winning_bonus_tier" );
    writer.Int( rec.winning_bonus_tier );
    writer.Key( "winning_bonus_score_before" );
    writer.Double( rec.winning_bonus_score_before );
    writer.Key( "winning_bonus_score_after" );
    writer.Double( rec.winning_bonus_score_after );
    writer.Key( "winning_bonus_score_gap_before" );
    writer.Double( rec.winning_bonus_score_gap_before );
    writer.Key( "winning_bonus_score_gap_after" );
    writer.Double( rec.winning_bonus_score_gap_after );
    writer.Key( "winning_bonus_risk_class" );
    writer.String( rec.winning_bonus_risk_class ? rec.winning_bonus_risk_class : "" );
    writer.Key( "winning_bonus_normalized_intercept_margin" );
    writer.Int( rec.winning_bonus_normalized_intercept_margin );
    writer.Key( "winning_bonus_target_x_gain" );
    writer.Double( rec.winning_bonus_target_x_gain );
    writer.Key( "winning_bonus_target_dist_to_goal" );
    writer.Double( rec.winning_bonus_target_dist_to_goal );
    writer.Key( "same_target_reclassified" );
    writer.Bool( rec.same_target_reclassified );
    writer.Key( "same_receiver_same_target" );
    writer.Bool( rec.same_receiver_same_target );
    writer.Key( "real_selection_change" );
    writer.Bool( rec.real_selection_change );
    writer.Key( "changed_from_tier" );
    writer.Int( rec.changed_from_tier );
    writer.Key( "changed_to_tier" );
    writer.Int( rec.changed_to_tier );
    writer.Key( "would_apply_v1" );
    writer.Bool( rec.would_apply_v1 );
    writer.Key( "would_apply_v2_raw" );
    writer.Bool( rec.would_apply_v2_raw );
    writer.Key( "would_apply_v2_filtered_margin_5" );
    writer.Bool( rec.would_apply_v2_filtered_margin_5 );
    writer.Key( "would_apply_v2_filtered_margin_8" );
    writer.Bool( rec.would_apply_v2_filtered_margin_8 );
    writer.Key( "would_apply_v2_filtered_margin_10" );
    writer.Bool( rec.would_apply_v2_filtered_margin_10 );
    writer.Key( "eligible_candidate_existed" );
    writer.Bool( rec.eligible_candidate_existed );

    if ( rec.selected_action && rec.selected_action[0] != '\0' )
    {
        writer.Key( "selected_action" );
        writer.String( rec.selected_action );
    }
    if ( rec.selected_receiver > 0 )
    {
        writer.Key( "selected_receiver" );
        writer.Int( rec.selected_receiver );
    }
    if ( rec.selected_target.isValid() )
    {
        writeVec2( writer, "selected_target", rec.selected_target );
    }
    if ( rec.selected_lane && rec.selected_lane[0] != '\0' )
    {
        writer.Key( "selected_lane" );
        writer.String( rec.selected_lane );
    }
    if ( rec.selected_direction && rec.selected_direction[0] != '\0' )
    {
        writer.Key( "selected_direction" );
        writer.String( rec.selected_direction );
    }
    writer.Key( "selected_is_backward" );
    writer.Bool( rec.selected_is_backward );
    writer.Key( "selected_is_lateral" );
    writer.Bool( rec.selected_is_lateral );
    writer.Key( "selected_is_wing" );
    writer.Bool( rec.selected_is_wing );
    writer.Key( "selected_is_progressive" );
    writer.Bool( rec.selected_is_progressive );
    writer.Key( "selected_is_already_line_break" );
    writer.Bool( rec.selected_is_already_line_break );
    if ( rec.selected_action && rec.selected_action[0] != '\0' )
    {
        writer.Key( "selected_action_type" );
        writer.String( rec.selected_action );
    }
    if ( rec.selected_pass_type && rec.selected_pass_type[0] != '\0' )
    {
        writer.Key( "selected_pass_type" );
        writer.String( rec.selected_pass_type );
    }
    writeScoreIfValid( writer, "selected_score", rec.selected_score );
    writeScoreIfValid( writer, "selected_base_field_score", rec.selected_base_field_score );
    writer.Key( "selected_danger_eval" );
    writer.Int( rec.selected_danger_eval );
    writer.Key( "selected_spend_time" );
    writer.Int( rec.selected_spend_time );
    writer.Key( "selected_safe_with_noise" );
    writer.Bool( rec.selected_safe_with_noise );
    writer.Key( "selected_normalized_intercept_margin" );
    writer.Int( rec.selected_normalized_intercept_margin );
    writer.Key( "selected_breaks_first_line" );
    writer.Bool( rec.selected_breaks_first_line );
    writeScoreIfValid( writer, "selected_receiver_mark_dist", rec.selected_receiver_mark_dist );
    writer.Key( "selected_pass_tier" );
    writer.Int( rec.selected_pass_tier );
    writeScoreIfValid( writer, "selected_target_dist_to_goal",
                       rec.selected_target_dist_to_goal );
    writeScoreIfValid( writer, "selected_receiver_dist_to_goal",
                       rec.selected_receiver_dist_to_goal );
    writeScoreIfValid( writer, "selected_pass_target_x_gain", rec.selected_pass_target_x_gain );

    if ( rec.carrier_pos.isValid() )
    {
        writeVec2( writer, "carrier_pos", rec.carrier_pos );
    }
    writeScoreIfValid( writer, "carrier_x", rec.carrier_x );
    writeScoreIfValid( writer, "ball_x", rec.ball_x );
    if ( rec.carrier_lane && rec.carrier_lane[0] != '\0' )
    {
        writer.Key( "carrier_lane" );
        writer.String( rec.carrier_lane );
    }
    writeScoreIfValid( writer, "defensive_line_x", rec.defensive_line_x );
    writeScoreIfValid( writer, "line_current_x", rec.line_current_x );
    writeScoreIfValid( writer, "line_nearest_ahead_x", rec.line_nearest_ahead_x );
    writeScoreIfValid( writer, "line_first_compact_band_x", rec.line_first_compact_band_x );
    writeScoreIfValid( writer, "line_second_compact_band_x", rec.line_second_compact_band_x );
    writeScoreIfValid( writer, "line_backline_min_x", rec.line_backline_min_x );
    writeScoreIfValid( writer, "line_backline_median_x", rec.line_backline_median_x );
    writeScoreIfValid( writer, "line_backline_max_x", rec.line_backline_max_x );
    writeScoreIfValid( writer, "line_percentile_25_x", rec.line_percentile_25_x );
    writeScoreIfValid( writer, "line_percentile_50_x", rec.line_percentile_50_x );
    writeScoreIfValid( writer, "line_percentile_75_x", rec.line_percentile_75_x );
    writer.Key( "opponents_ahead_count" );
    writer.Int( rec.opponents_ahead_count );
    writeScoreIfValid( writer, "opponents_ahead_x_min", rec.opponents_ahead_x_min );
    writeScoreIfValid( writer, "opponents_ahead_x_median", rec.opponents_ahead_x_median );
    writeScoreIfValid( writer, "opponents_ahead_x_max", rec.opponents_ahead_x_max );
    writeScoreIfValid( writer, "max_opponent_x_between_ball_and_goal",
                       rec.max_opponent_x_between_ball_and_goal );
    writer.Key( "compact_line_count" );
    writer.Int( rec.compact_line_count );
    writer.Key( "opponents_between_ball_and_goal" );
    writer.Int( rec.opponents_between_ball_and_goal );
    writeScoreIfValid( writer, "selected_target_x", rec.selected_target_x );
    writeScoreIfValid( writer, "max_pass_target_x", rec.max_pass_target_x );
    writeScoreIfValid( writer, "max_forward_pass_target_x", rec.max_forward_pass_target_x );
    writeScoreIfValid( writer, "max_center_half_pass_target_x",
                       rec.max_center_half_pass_target_x );
    writeScoreIfValid( writer, "max_safe_pass_target_x", rec.max_safe_pass_target_x );
    writeScoreIfValid( writer, "max_safe_center_half_pass_target_x",
                       rec.max_safe_center_half_pass_target_x );
    writeScoreIfValid( writer, "max_target_x_gain", rec.max_target_x_gain );
    writeScoreIfValid( writer, "max_safe_target_x_gain", rec.max_safe_target_x_gain );

    writer.Key( "pass_candidates_inspected" );
    writer.Int( rec.pass_candidates_inspected );
    writer.Key( "pass_forward_count" );
    writer.Int( rec.pass_forward_count );
    writer.Key( "pass_target_gt_carrier_count" );
    writer.Int( rec.pass_target_gt_carrier_count );
    writer.Key( "pass_target_gt_carrier_plus3_count" );
    writer.Int( rec.pass_target_gt_carrier_plus3_count );
    writer.Key( "pass_target_gt_carrier_plus5_count" );
    writer.Int( rec.pass_target_gt_carrier_plus5_count );
    writer.Key( "pass_target_gt_def_line_count" );
    writer.Int( rec.pass_target_gt_def_line_count );
    writer.Key( "pass_target_gt_def_line_plus05_count" );
    writer.Int( rec.pass_target_gt_def_line_plus05_count );
    writer.Key( "pass_target_between_carrier_and_def_line_count" );
    writer.Int( rec.pass_target_between_carrier_and_def_line_count );
    writer.Key( "pass_center_half_count" );
    writer.Int( rec.pass_center_half_count );
    writer.Key( "pass_breaks_line_v1_count" );
    writer.Int( rec.pass_breaks_line_v1_count );
    writer.Key( "pass_breaks_line_v2_count" );
    writer.Int( rec.pass_breaks_line_v2_count );
    writer.Key( "raw_breaks_line_v2_count" );
    writer.Int( rec.raw_breaks_line_v2_count );
    writer.Key( "pass_breaks_current_line_count" );
    writer.Int( rec.pass_breaks_current_line_count );
    writer.Key( "pass_breaks_first_line_count" );
    writer.Int( rec.pass_breaks_first_line_count );
    writer.Key( "pass_breaks_second_line_count" );
    writer.Int( rec.pass_breaks_second_line_count );
    writer.Key( "pass_breaks_backline_count" );
    writer.Int( rec.pass_breaks_backline_count );
    writer.Key( "total_pass_candidates" );
    writer.Int( rec.total_pass_candidates );
    writer.Key( "first_line_break_count" );
    writer.Int( rec.first_line_break_count );
    writer.Key( "first_line_forward_gain3_count" );
    writer.Int( rec.first_line_forward_gain3_count );
    writer.Key( "first_line_forward_gain5_count" );
    writer.Int( rec.first_line_forward_gain5_count );
    writer.Key( "first_line_center_half_count" );
    writer.Int( rec.first_line_center_half_count );
    writer.Key( "first_line_safe_count" );
    writer.Int( rec.first_line_safe_count );
    writer.Key( "first_line_onside_count" );
    writer.Int( rec.first_line_onside_count );
    writer.Key( "first_line_mark_ok_count" );
    writer.Int( rec.first_line_mark_ok_count );
    writer.Key( "first_line_margin5_count" );
    writer.Int( rec.first_line_margin5_count );
    writer.Key( "first_line_margin8_count" );
    writer.Int( rec.first_line_margin8_count );
    writer.Key( "first_line_margin10_count" );
    writer.Int( rec.first_line_margin10_count );
    writer.Key( "first_line_only_gain3_count" );
    writer.Int( rec.first_line_only_gain3_count );
    writer.Key( "first_line_gain3_center_half_count" );
    writer.Int( rec.first_line_gain3_center_half_count );
    writer.Key( "first_line_gain3_center_half_safe_count" );
    writer.Int( rec.first_line_gain3_center_half_safe_count );
    writer.Key( "first_line_gain3_center_half_safe_onside_count" );
    writer.Int( rec.first_line_gain3_center_half_safe_onside_count );
    writer.Key( "first_line_gain3_center_half_safe_onside_mark_ok_count" );
    writer.Int( rec.first_line_gain3_center_half_safe_onside_mark_ok_count );
    writer.Key( "first_line_gain3_center_half_safe_onside_mark_ok_margin5_count" );
    writer.Int( rec.first_line_gain3_center_half_safe_onside_mark_ok_margin5_count );
    writer.Key( "first_line_gain3_center_half_safe_onside_mark_ok_margin8_count" );
    writer.Int( rec.first_line_gain3_center_half_safe_onside_mark_ok_margin8_count );
    writer.Key( "first_line_gain3_center_half_safe_onside_mark_ok_margin10_count" );
    writer.Int( rec.first_line_gain3_center_half_safe_onside_mark_ok_margin10_count );
    writer.Key( "first_line_only_gain5_count" );
    writer.Int( rec.first_line_only_gain5_count );
    writer.Key( "first_line_gain5_center_half_count" );
    writer.Int( rec.first_line_gain5_center_half_count );
    writer.Key( "first_line_gain5_center_half_safe_count" );
    writer.Int( rec.first_line_gain5_center_half_safe_count );
    writer.Key( "first_line_gain5_center_half_safe_onside_count" );
    writer.Int( rec.first_line_gain5_center_half_safe_onside_count );
    writer.Key( "first_line_gain5_center_half_safe_onside_mark_ok_count" );
    writer.Int( rec.first_line_gain5_center_half_safe_onside_mark_ok_count );
    writer.Key( "first_line_gain5_center_half_safe_onside_mark_ok_margin5_count" );
    writer.Int( rec.first_line_gain5_center_half_safe_onside_mark_ok_margin5_count );
    writer.Key( "first_line_gain5_center_half_safe_onside_mark_ok_margin8_count" );
    writer.Int( rec.first_line_gain5_center_half_safe_onside_mark_ok_margin8_count );
    writer.Key( "first_line_gain5_center_half_safe_onside_mark_ok_margin10_count" );
    writer.Int( rec.first_line_gain5_center_half_safe_onside_mark_ok_margin10_count );
    writer.Key( "safe_pass_breaks_first_line_count" );
    writer.Int( rec.safe_pass_breaks_first_line_count );
    writer.Key( "center_half_pass_breaks_first_line_count" );
    writer.Int( rec.center_half_pass_breaks_first_line_count );
    writer.Key( "safe_center_half_pass_breaks_first_line_count" );
    writer.Int( rec.safe_center_half_pass_breaks_first_line_count );
    writer.Key( "fully_eligible_first_line_margin_5_count" );
    writer.Int( rec.fully_eligible_first_line_margin_5_count );
    writer.Key( "fully_eligible_first_line_margin_8_count" );
    writer.Int( rec.fully_eligible_first_line_margin_8_count );
    writer.Key( "fully_eligible_first_line_margin_10_count" );
    writer.Int( rec.fully_eligible_first_line_margin_10_count );
    writer.Key( "fully_eligible_backline_margin_5_count" );
    writer.Int( rec.fully_eligible_backline_margin_5_count );
    writer.Key( "fully_eligible_backline_margin_8_count" );
    writer.Int( rec.fully_eligible_backline_margin_8_count );
    writer.Key( "fully_eligible_backline_margin_10_count" );
    writer.Int( rec.fully_eligible_backline_margin_10_count );
    writer.Key( "pass_v2_breaks_and_forward_count" );
    writer.Int( rec.pass_v2_breaks_and_forward_count );
    writer.Key( "pass_v2_breaks_forward_center_half_count" );
    writer.Int( rec.pass_v2_breaks_forward_center_half_count );
    writer.Key( "pass_v2_breaks_forward_center_half_safe_count" );
    writer.Int( rec.pass_v2_breaks_forward_center_half_safe_count );
    writer.Key( "pass_v2_fully_eligible_margin_5_count" );
    writer.Int( rec.pass_v2_fully_eligible_margin_5_count );
    writer.Key( "pass_v2_fully_eligible_margin_8_count" );
    writer.Int( rec.pass_v2_fully_eligible_margin_8_count );
    writer.Key( "pass_v2_fully_eligible_margin_10_count" );
    writer.Int( rec.pass_v2_fully_eligible_margin_10_count );
    writer.Key( "pass_safe_count" );
    writer.Int( rec.pass_safe_count );
    writer.Key( "pass_safe_center_half_count" );
    writer.Int( rec.pass_safe_center_half_count );
    writer.Key( "pass_safe_forward_count" );
    writer.Int( rec.pass_safe_forward_count );
    writer.Key( "pass_within_margin_count" );
    writer.Int( rec.pass_within_margin_count );
    writer.Key( "pass_fully_eligible_count" );
    writer.Int( rec.pass_fully_eligible_count );
    writer.Key( "pass_all_but_breaks_line_count" );
    writer.Int( rec.pass_all_but_breaks_line_count );
    writer.Key( "pass_all_but_safety_count" );
    writer.Int( rec.pass_all_but_safety_count );
    writer.Key( "pass_all_but_score_margin_count" );
    writer.Int( rec.pass_all_but_score_margin_count );
    writer.Key( "pass_all_but_center_lane_count" );
    writer.Int( rec.pass_all_but_center_lane_count );
    writer.Key( "pass_all_but_forward_gain_count" );
    writer.Int( rec.pass_all_but_forward_gain_count );
    writer.Key( "first_step_pass_total" );
    writer.Int( rec.first_step_pass_total );
    writer.Key( "logged_top_n_pass_count" );
    writer.Int( rec.logged_top_n_pass_count );
    writer.Key( "selected_backward_and_candidate_margin5" );
    writer.Int( rec.selected_backward_and_candidate_margin5 );
    writer.Key( "selected_backward_and_candidate_margin8" );
    writer.Int( rec.selected_backward_and_candidate_margin8 );
    writer.Key( "selected_backward_and_candidate_margin10" );
    writer.Int( rec.selected_backward_and_candidate_margin10 );
    writer.Key( "selected_backward_lateral_wing_and_candidate_margin5" );
    writer.Int( rec.selected_backward_lateral_wing_and_candidate_margin5 );
    writer.Key( "selected_backward_lateral_wing_and_candidate_margin8" );
    writer.Int( rec.selected_backward_lateral_wing_and_candidate_margin8 );
    writer.Key( "selected_backward_lateral_wing_and_candidate_margin10" );
    writer.Int( rec.selected_backward_lateral_wing_and_candidate_margin10 );
    writer.Key( "events_with_generator_trusted_candidate_margin5" );
    writer.Int( rec.events_with_generator_trusted_candidate_margin5 );
    writer.Key( "selected_when_candidate_pass_count" );
    writer.Int( rec.selected_when_candidate_pass_count );
    writer.Key( "selected_when_candidate_dribble_count" );
    writer.Int( rec.selected_when_candidate_dribble_count );
    writer.Key( "selected_when_candidate_hold_count" );
    writer.Int( rec.selected_when_candidate_hold_count );
    writer.Key( "selected_when_candidate_shoot_count" );
    writer.Int( rec.selected_when_candidate_shoot_count );
    writer.Key( "selected_when_candidate_other_count" );
    writer.Int( rec.selected_when_candidate_other_count );
    writer.Key( "selected_when_candidate_forward_non_linebreak_pass_count" );
    writer.Int( rec.selected_when_candidate_forward_non_linebreak_pass_count );
    writer.Key( "selected_when_candidate_forward_wing_pass_count" );
    writer.Int( rec.selected_when_candidate_forward_wing_pass_count );
    writer.Key( "selected_when_candidate_already_breaks_first_line_count" );
    writer.Int( rec.selected_when_candidate_already_breaks_first_line_count );
    writer.Key( "selected_when_candidate_score_much_better_count" );
    writer.Int( rec.selected_when_candidate_score_much_better_count );
    writer.Key( "selected_when_candidate_action_not_replaceable_count" );
    writer.Int( rec.selected_when_candidate_action_not_replaceable_count );
    writer.Key( "selected_when_candidate_unknown_count" );
    writer.Int( rec.selected_when_candidate_unknown_count );
    writer.Key( "would_apply_if_replace_dribble_count" );
    writer.Int( rec.would_apply_if_replace_dribble_count );
    writer.Key( "would_apply_if_replace_hold_count" );
    writer.Int( rec.would_apply_if_replace_hold_count );
    writer.Key( "would_apply_if_replace_forward_non_linebreak_pass_count" );
    writer.Int( rec.would_apply_if_replace_forward_non_linebreak_pass_count );
    writer.Key( "would_apply_if_replace_any_non_shoot_action_count" );
    writer.Int( rec.would_apply_if_replace_any_non_shoot_action_count );
    writer.Key( "would_apply_if_selected_does_not_break_first_line_count" );
    writer.Int( rec.would_apply_if_selected_does_not_break_first_line_count );
    writer.Key( "would_apply_if_linebreak_score_gap_le_5_count" );
    writer.Int( rec.would_apply_if_linebreak_score_gap_le_5_count );
    writer.Key( "would_apply_if_linebreak_score_gap_le_8_count" );
    writer.Int( rec.would_apply_if_linebreak_score_gap_le_8_count );
    writer.Key( "would_apply_if_linebreak_score_gap_le_10_count" );
    writer.Int( rec.would_apply_if_linebreak_score_gap_le_10_count );
    writer.Key( "selected_pass_decision_count" );
    writer.Int( rec.selected_pass_decision_count );
    writer.Key( "selected_pass_forward_center_count" );
    writer.Int( rec.selected_pass_forward_center_count );
    writer.Key( "selected_pass_breaks_first_line_count" );
    writer.Int( rec.selected_pass_breaks_first_line_count );
    writer.Key( "selected_pass_forward_non_linebreak_count" );
    writer.Int( rec.selected_pass_forward_non_linebreak_count );
    writer.Key( "progressive_pass_upgrade_candidate_count" );
    writer.Int( rec.progressive_pass_upgrade_candidate_count );
    writer.Key( "would_upgrade_margin3" );
    writer.Bool( rec.would_upgrade_margin3 );
    writer.Key( "would_upgrade_margin5" );
    writer.Bool( rec.would_upgrade_margin5 );
    writer.Key( "would_upgrade_margin8" );
    writer.Bool( rec.would_upgrade_margin8 );
    if ( rec.upgrade_reason && rec.upgrade_reason[0] != '\0' )
    {
        writer.Key( "upgrade_reason" );
        writer.String( rec.upgrade_reason );
    }
    writeScoreIfValid( writer, "selected_vs_upgrade_score_gap",
                       rec.selected_vs_upgrade_score_gap );
    writeScoreIfValid( writer, "selected_vs_upgrade_x_gain_delta",
                       rec.selected_vs_upgrade_x_gain_delta );
    writeScoreIfValid( writer, "selected_vs_upgrade_goal_dist_delta",
                       rec.selected_vs_upgrade_goal_dist_delta );
    writer.Key( "progressive_pass_upgrade_reason_breaks_line_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_breaks_line_count );
    writer.Key( "progressive_pass_upgrade_reason_more_x_gain_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_more_x_gain_count );
    writer.Key( "progressive_pass_upgrade_reason_closer_to_goal_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_closer_to_goal_count );
    writer.Key( "progressive_pass_upgrade_reason_better_lane_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_better_lane_count );
    writer.Key( "progressive_pass_upgrade_reason_enters_35m_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_enters_35m_count );
    writer.Key( "progressive_pass_upgrade_reason_enters_30m_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_enters_30m_count );
    writer.Key( "progressive_pass_upgrade_reason_attacker_receiver_count" );
    writer.Int( rec.progressive_pass_upgrade_reason_attacker_receiver_count );
    writer.Key( "ladder_tier1_candidate_count" );
    writer.Int( rec.ladder_tier1_candidate_count );
    writer.Key( "ladder_tier2_candidate_count" );
    writer.Int( rec.ladder_tier2_candidate_count );
    writer.Key( "ladder_tier3_candidate_count" );
    writer.Int( rec.ladder_tier3_candidate_count );
    writer.Key( "ladder_tier4_candidate_count" );
    writer.Int( rec.ladder_tier4_candidate_count );
    writer.Key( "would_upgrade_to_tier1_margin3" );
    writer.Bool( rec.would_upgrade_to_tier1_margin3 );
    writer.Key( "would_upgrade_to_tier1_margin5" );
    writer.Bool( rec.would_upgrade_to_tier1_margin5 );
    writer.Key( "would_upgrade_to_tier1_margin8" );
    writer.Bool( rec.would_upgrade_to_tier1_margin8 );
    writer.Key( "would_upgrade_to_tier2_margin3" );
    writer.Bool( rec.would_upgrade_to_tier2_margin3 );
    writer.Key( "would_upgrade_to_tier2_margin5" );
    writer.Bool( rec.would_upgrade_to_tier2_margin5 );
    writer.Key( "would_upgrade_to_tier2_margin8" );
    writer.Bool( rec.would_upgrade_to_tier2_margin8 );
    writer.Key( "would_upgrade_to_tier3_margin3" );
    writer.Bool( rec.would_upgrade_to_tier3_margin3 );
    writer.Key( "would_upgrade_to_tier3_margin5" );
    writer.Bool( rec.would_upgrade_to_tier3_margin5 );
    writer.Key( "would_upgrade_to_tier3_margin8" );
    writer.Bool( rec.would_upgrade_to_tier3_margin8 );
    writer.Key( "would_upgrade_to_tier4_margin3" );
    writer.Bool( rec.would_upgrade_to_tier4_margin3 );
    writer.Key( "would_upgrade_to_tier4_margin5" );
    writer.Bool( rec.would_upgrade_to_tier4_margin5 );
    writer.Key( "would_upgrade_to_tier4_margin8" );
    writer.Bool( rec.would_upgrade_to_tier4_margin8 );
    writer.Key( "ladder_best_tier1_receiver" );
    writer.Int( rec.ladder_best_tier1_receiver );
    writer.Key( "ladder_best_tier2_receiver" );
    writer.Int( rec.ladder_best_tier2_receiver );
    writer.Key( "ladder_best_tier3_receiver" );
    writer.Int( rec.ladder_best_tier3_receiver );
    writer.Key( "ladder_best_tier4_receiver" );
    writer.Int( rec.ladder_best_tier4_receiver );
    if ( rec.ladder_best_tier1_lane && rec.ladder_best_tier1_lane[0] != '\0' )
    { writer.Key( "ladder_best_tier1_lane" ); writer.String( rec.ladder_best_tier1_lane ); }
    if ( rec.ladder_best_tier2_lane && rec.ladder_best_tier2_lane[0] != '\0' )
    { writer.Key( "ladder_best_tier2_lane" ); writer.String( rec.ladder_best_tier2_lane ); }
    if ( rec.ladder_best_tier3_lane && rec.ladder_best_tier3_lane[0] != '\0' )
    { writer.Key( "ladder_best_tier3_lane" ); writer.String( rec.ladder_best_tier3_lane ); }
    if ( rec.ladder_best_tier4_lane && rec.ladder_best_tier4_lane[0] != '\0' )
    { writer.Key( "ladder_best_tier4_lane" ); writer.String( rec.ladder_best_tier4_lane ); }
    if ( rec.ladder_best_tier1_pass_type && rec.ladder_best_tier1_pass_type[0] != '\0' )
    { writer.Key( "ladder_best_tier1_pass_type" ); writer.String( rec.ladder_best_tier1_pass_type ); }
    if ( rec.ladder_best_tier2_pass_type && rec.ladder_best_tier2_pass_type[0] != '\0' )
    { writer.Key( "ladder_best_tier2_pass_type" ); writer.String( rec.ladder_best_tier2_pass_type ); }
    if ( rec.ladder_best_tier3_pass_type && rec.ladder_best_tier3_pass_type[0] != '\0' )
    { writer.Key( "ladder_best_tier3_pass_type" ); writer.String( rec.ladder_best_tier3_pass_type ); }
    if ( rec.ladder_best_tier4_pass_type && rec.ladder_best_tier4_pass_type[0] != '\0' )
    { writer.Key( "ladder_best_tier4_pass_type" ); writer.String( rec.ladder_best_tier4_pass_type ); }
    if ( rec.ladder_best_tier1_target.isValid() ) { writeVec2( writer, "ladder_best_tier1_target", rec.ladder_best_tier1_target ); }
    if ( rec.ladder_best_tier2_target.isValid() ) { writeVec2( writer, "ladder_best_tier2_target", rec.ladder_best_tier2_target ); }
    if ( rec.ladder_best_tier3_target.isValid() ) { writeVec2( writer, "ladder_best_tier3_target", rec.ladder_best_tier3_target ); }
    if ( rec.ladder_best_tier4_target.isValid() ) { writeVec2( writer, "ladder_best_tier4_target", rec.ladder_best_tier4_target ); }
    writeScoreIfValid( writer, "ladder_best_tier1_score", rec.ladder_best_tier1_score );
    writeScoreIfValid( writer, "ladder_best_tier2_score", rec.ladder_best_tier2_score );
    writeScoreIfValid( writer, "ladder_best_tier3_score", rec.ladder_best_tier3_score );
    writeScoreIfValid( writer, "ladder_best_tier4_score", rec.ladder_best_tier4_score );
    writeScoreIfValid( writer, "ladder_best_tier1_score_gap", rec.ladder_best_tier1_score_gap );
    writeScoreIfValid( writer, "ladder_best_tier2_score_gap", rec.ladder_best_tier2_score_gap );
    writeScoreIfValid( writer, "ladder_best_tier3_score_gap", rec.ladder_best_tier3_score_gap );
    writeScoreIfValid( writer, "ladder_best_tier4_score_gap", rec.ladder_best_tier4_score_gap );
    writeScoreIfValid( writer, "ladder_best_tier1_x_gain", rec.ladder_best_tier1_x_gain );
    writeScoreIfValid( writer, "ladder_best_tier2_x_gain", rec.ladder_best_tier2_x_gain );
    writeScoreIfValid( writer, "ladder_best_tier3_x_gain", rec.ladder_best_tier3_x_gain );
    writeScoreIfValid( writer, "ladder_best_tier4_x_gain", rec.ladder_best_tier4_x_gain );
    writeScoreIfValid( writer, "ladder_best_tier1_dist_to_goal", rec.ladder_best_tier1_dist_to_goal );
    writeScoreIfValid( writer, "ladder_best_tier2_dist_to_goal", rec.ladder_best_tier2_dist_to_goal );
    writeScoreIfValid( writer, "ladder_best_tier3_dist_to_goal", rec.ladder_best_tier3_dist_to_goal );
    writeScoreIfValid( writer, "ladder_best_tier4_dist_to_goal", rec.ladder_best_tier4_dist_to_goal );
    writeScoreIfValid( writer, "ladder_best_tier1_base_field_score", rec.ladder_best_tier1_base_field_score );
    writeScoreIfValid( writer, "ladder_best_tier2_base_field_score", rec.ladder_best_tier2_base_field_score );
    writeScoreIfValid( writer, "ladder_best_tier3_base_field_score", rec.ladder_best_tier3_base_field_score );
    writeScoreIfValid( writer, "ladder_best_tier4_base_field_score", rec.ladder_best_tier4_base_field_score );
    writer.Key( "ladder_best_tier1_danger_eval" ); writer.Int( rec.ladder_best_tier1_danger_eval );
    writer.Key( "ladder_best_tier2_danger_eval" ); writer.Int( rec.ladder_best_tier2_danger_eval );
    writer.Key( "ladder_best_tier3_danger_eval" ); writer.Int( rec.ladder_best_tier3_danger_eval );
    writer.Key( "ladder_best_tier4_danger_eval" ); writer.Int( rec.ladder_best_tier4_danger_eval );
    writer.Key( "ladder_best_tier1_spend_time" ); writer.Int( rec.ladder_best_tier1_spend_time );
    writer.Key( "ladder_best_tier2_spend_time" ); writer.Int( rec.ladder_best_tier2_spend_time );
    writer.Key( "ladder_best_tier3_spend_time" ); writer.Int( rec.ladder_best_tier3_spend_time );
    writer.Key( "ladder_best_tier4_spend_time" ); writer.Int( rec.ladder_best_tier4_spend_time );
    writer.Key( "ladder_best_tier1_safe_with_noise" ); writer.Bool( rec.ladder_best_tier1_safe_with_noise );
    writer.Key( "ladder_best_tier2_safe_with_noise" ); writer.Bool( rec.ladder_best_tier2_safe_with_noise );
    writer.Key( "ladder_best_tier3_safe_with_noise" ); writer.Bool( rec.ladder_best_tier3_safe_with_noise );
    writer.Key( "ladder_best_tier4_safe_with_noise" ); writer.Bool( rec.ladder_best_tier4_safe_with_noise );
    writer.Key( "ladder_best_tier1_normalized_intercept_margin" ); writer.Int( rec.ladder_best_tier1_normalized_intercept_margin );
    writer.Key( "ladder_best_tier2_normalized_intercept_margin" ); writer.Int( rec.ladder_best_tier2_normalized_intercept_margin );
    writer.Key( "ladder_best_tier3_normalized_intercept_margin" ); writer.Int( rec.ladder_best_tier3_normalized_intercept_margin );
    writer.Key( "ladder_best_tier4_normalized_intercept_margin" ); writer.Int( rec.ladder_best_tier4_normalized_intercept_margin );
    writeScoreIfValid( writer, "ladder_best_tier1_receiver_mark_dist", rec.ladder_best_tier1_receiver_mark_dist );
    writeScoreIfValid( writer, "ladder_best_tier2_receiver_mark_dist", rec.ladder_best_tier2_receiver_mark_dist );
    writeScoreIfValid( writer, "ladder_best_tier3_receiver_mark_dist", rec.ladder_best_tier3_receiver_mark_dist );
    writeScoreIfValid( writer, "ladder_best_tier4_receiver_mark_dist", rec.ladder_best_tier4_receiver_mark_dist );
    writeScoreIfValid( writer, "ladder_best_tier2_x_gain_delta_vs_selected", rec.ladder_best_tier2_x_gain_delta_vs_selected );
    writeScoreIfValid( writer, "ladder_best_tier3_x_gain_delta_vs_selected", rec.ladder_best_tier3_x_gain_delta_vs_selected );
    writeScoreIfValid( writer, "ladder_best_tier4_x_gain_delta_vs_selected", rec.ladder_best_tier4_x_gain_delta_vs_selected );
    writeScoreIfValid( writer, "ladder_best_tier2_goal_dist_delta_vs_selected", rec.ladder_best_tier2_goal_dist_delta_vs_selected );
    writeScoreIfValid( writer, "ladder_best_tier3_goal_dist_delta_vs_selected", rec.ladder_best_tier3_goal_dist_delta_vs_selected );
    writeScoreIfValid( writer, "ladder_best_tier4_goal_dist_delta_vs_selected", rec.ladder_best_tier4_goal_dist_delta_vs_selected );
    writer.Key( "ladder_best_tier2_danger_delta_vs_selected" ); writer.Int( rec.ladder_best_tier2_danger_delta_vs_selected );
    writer.Key( "ladder_best_tier3_danger_delta_vs_selected" ); writer.Int( rec.ladder_best_tier3_danger_delta_vs_selected );
    writer.Key( "ladder_best_tier4_danger_delta_vs_selected" ); writer.Int( rec.ladder_best_tier4_danger_delta_vs_selected );
    writer.Key( "ladder_best_tier2_spend_time_delta_vs_selected" ); writer.Int( rec.ladder_best_tier2_spend_time_delta_vs_selected );
    writer.Key( "ladder_best_tier3_spend_time_delta_vs_selected" ); writer.Int( rec.ladder_best_tier3_spend_time_delta_vs_selected );
    writer.Key( "ladder_best_tier4_spend_time_delta_vs_selected" ); writer.Int( rec.ladder_best_tier4_spend_time_delta_vs_selected );
    writer.Key( "ladder_best_tier2_safety_margin_delta_vs_selected" ); writer.Int( rec.ladder_best_tier2_safety_margin_delta_vs_selected );
    writer.Key( "ladder_best_tier3_safety_margin_delta_vs_selected" ); writer.Int( rec.ladder_best_tier3_safety_margin_delta_vs_selected );
    writer.Key( "ladder_best_tier4_safety_margin_delta_vs_selected" ); writer.Int( rec.ladder_best_tier4_safety_margin_delta_vs_selected );
    writer.Key( "first_line_center_half_gain3_count" );
    writer.Int( rec.first_line_center_half_gain3_count );
    writer.Key( "first_line_center_half_gain5_count" );
    writer.Int( rec.first_line_center_half_gain5_count );
    writer.Key( "first_line_center_half_safe_with_noise_count" );
    writer.Int( rec.first_line_center_half_safe_with_noise_count );
    writer.Key( "first_line_center_half_safe_margin_ge_0_count" );
    writer.Int( rec.first_line_center_half_safe_margin_ge_0_count );
    writer.Key( "first_line_center_half_safe_margin_ge_1_count" );
    writer.Int( rec.first_line_center_half_safe_margin_ge_1_count );
    writer.Key( "first_line_center_half_safe_margin_ge_2_count" );
    writer.Int( rec.first_line_center_half_safe_margin_ge_2_count );
    writer.Key( "first_line_center_half_safe_pass_type_strict_lead_count" );
    writer.Int( rec.first_line_center_half_safe_pass_type_strict_lead_count );
    writer.Key( "first_line_center_half_safe_pass_type_lead_count" );
    writer.Int( rec.first_line_center_half_safe_pass_type_lead_count );
    writer.Key( "first_line_center_half_safe_pass_type_through_count" );
    writer.Int( rec.first_line_center_half_safe_pass_type_through_count );
    writer.Key( "first_line_center_half_safe_pass_type_direct_count" );
    writer.Int( rec.first_line_center_half_safe_pass_type_direct_count );
    writer.Key( "first_line_center_half_safe_pass_type_other_count" );
    writer.Int( rec.first_line_center_half_safe_pass_type_other_count );
    writer.Key( "first_line_center_half_safe_receiver_9_count" );
    writer.Int( rec.first_line_center_half_safe_receiver_9_count );
    writer.Key( "first_line_center_half_safe_receiver_10_count" );
    writer.Int( rec.first_line_center_half_safe_receiver_10_count );
    writer.Key( "first_line_center_half_safe_receiver_11_count" );
    writer.Int( rec.first_line_center_half_safe_receiver_11_count );
    writer.Key( "safety_passes_danger_eval_ok_count" );
    writer.Int( rec.safety_passes_danger_eval_ok_count );
    writer.Key( "safety_passes_receiver_mark_ok_count" );
    writer.Int( rec.safety_passes_receiver_mark_ok_count );
    writer.Key( "safety_passes_intercept_ok_count" );
    writer.Int( rec.safety_passes_intercept_ok_count );
    writer.Key( "safety_passes_congestion_ok_count" );
    writer.Int( rec.safety_passes_congestion_ok_count );
    writer.Key( "safety_passes_score_margin_ok_count" );
    writer.Int( rec.safety_passes_score_margin_ok_count );
    writer.Key( "safety_passes_all_except_danger_count" );
    writer.Int( rec.safety_passes_all_except_danger_count );
    writer.Key( "safety_passes_all_except_intercept_count" );
    writer.Int( rec.safety_passes_all_except_intercept_count );
    writer.Key( "safety_passes_all_except_marking_count" );
    writer.Int( rec.safety_passes_all_except_marking_count );
    writer.Key( "safety_passes_all_except_congestion_count" );
    writer.Int( rec.safety_passes_all_except_congestion_count );
    writer.Key( "intercept_fail_total" );
    writer.Int( rec.intercept_fail_total );
    writer.Key( "intercept_opponent_reaches_before_receiver_count" );
    writer.Int( rec.intercept_opponent_reaches_before_receiver_count );
    writer.Key( "intercept_opponent_same_cycle_count" );
    writer.Int( rec.intercept_opponent_same_cycle_count );
    writer.Key( "intercept_opponent_beats_by_1_count" );
    writer.Int( rec.intercept_opponent_beats_by_1_count );
    writer.Key( "intercept_opponent_beats_by_2plus_count" );
    writer.Int( rec.intercept_opponent_beats_by_2plus_count );
    writer.Key( "intercept_opponent_reach_diff_negative_count" );
    writer.Int( rec.intercept_opponent_reach_diff_negative_count );
    writer.Key( "intercept_opponent_reach_diff_0_count" );
    writer.Int( rec.intercept_opponent_reach_diff_0_count );
    writer.Key( "intercept_opponent_reach_diff_1_count" );
    writer.Int( rec.intercept_opponent_reach_diff_1_count );
    writer.Key( "intercept_opponent_reach_diff_2_count" );
    writer.Int( rec.intercept_opponent_reach_diff_2_count );
    writer.Key( "intercept_opponent_reach_diff_3plus_count" );
    writer.Int( rec.intercept_opponent_reach_diff_3plus_count );
    writer.Key( "safe_without_noise_true_but_safe_with_noise_false_count" );
    writer.Int( rec.safe_without_noise_true_but_safe_with_noise_false_count );
    writer.Key( "opp_can_intercept_before_kick_true_count" );
    writer.Int( rec.opp_can_intercept_before_kick_true_count );
    writer.Key( "opp_can_intercept_before_kick_maybe_true_count" );
    writer.Int( rec.opp_can_intercept_before_kick_maybe_true_count );
    writer.Key( "receiver_uncertainty_fail_count" );
    writer.Int( rec.receiver_uncertainty_fail_count );
    writer.Key( "opponent_uncertainty_fail_count" );
    writer.Int( rec.opponent_uncertainty_fail_count );
    writer.Key( "safe_with_noise_reason_opponent_reaches_before_receiver_count" );
    writer.Int( rec.safe_with_noise_reason_opponent_reaches_before_receiver_count );
    writer.Key( "safe_with_noise_reason_opponent_same_cycle_count" );
    writer.Int( rec.safe_with_noise_reason_opponent_same_cycle_count );
    writer.Key( "safe_with_noise_reason_opponent_close_to_path_count" );
    writer.Int( rec.safe_with_noise_reason_opponent_close_to_path_count );
    writer.Key( "safe_with_noise_reason_target_congested_count" );
    writer.Int( rec.safe_with_noise_reason_target_congested_count );
    writer.Key( "safe_with_noise_reason_receiver_uncertain_count" );
    writer.Int( rec.safe_with_noise_reason_receiver_uncertain_count );
    writer.Key( "safe_with_noise_reason_opponent_uncertain_count" );
    writer.Int( rec.safe_with_noise_reason_opponent_uncertain_count );
    writer.Key( "safe_with_noise_reason_speed_or_distance_limit_count" );
    writer.Int( rec.safe_with_noise_reason_speed_or_distance_limit_count );
    writer.Key( "safe_with_noise_reason_noise_blocks_count" );
    writer.Int( rec.safe_with_noise_reason_noise_blocks_count );
    writer.Key( "safe_with_noise_reason_path_congestion_count" );
    writer.Int( rec.safe_with_noise_reason_path_congestion_count );
    writer.Key( "safe_with_noise_reason_unknown_count" );
    writer.Int( rec.safe_with_noise_reason_unknown_count );
    writer.Key( "safe_with_noise_false_pass_type_direct_count" );
    writer.Int( rec.safe_with_noise_false_pass_type_direct_count );
    writer.Key( "safe_with_noise_false_pass_type_lead_count" );
    writer.Int( rec.safe_with_noise_false_pass_type_lead_count );
    writer.Key( "safe_with_noise_false_pass_type_through_count" );
    writer.Int( rec.safe_with_noise_false_pass_type_through_count );
    writer.Key( "safe_with_noise_false_pass_type_other_count" );
    writer.Int( rec.safe_with_noise_false_pass_type_other_count );
    writer.Key( "generator_downstream_comparable_count" );
    writer.Int( rec.generator_downstream_comparable_count );
    writer.Key( "generator_physical_vs_downstream_safe_count" );
    writer.Int( rec.generator_physical_vs_downstream_safe_count );
    writer.Key( "mismatch_different_cycle_reference_count" );
    writer.Int( rec.mismatch_different_cycle_reference_count );
    writer.Key( "mismatch_different_target_count" );
    writer.Int( rec.mismatch_different_target_count );
    writer.Key( "mismatch_different_opponent_count" );
    writer.Int( rec.mismatch_different_opponent_count );
    writer.Key( "mismatch_different_receiver_count" );
    writer.Int( rec.mismatch_different_receiver_count );
    writer.Key( "mismatch_different_speed_count" );
    writer.Int( rec.mismatch_different_speed_count );
    writer.Key( "mismatch_missing_generator_fields_count" );
    writer.Int( rec.mismatch_missing_generator_fields_count );
    writer.Key( "mismatch_unknown_count" );
    writer.Int( rec.mismatch_unknown_count );
    writer.Key( "speed_too_low_or_path_long_count" );
    writer.Int( rec.speed_too_low_or_path_long_count );
    writer.Key( "would_be_safe_if_allow_same_cycle_count" );
    writer.Int( rec.would_be_safe_if_allow_same_cycle_count );
    writer.Key( "would_be_safe_if_require_opp_beats_by_2_cycles_count" );
    writer.Int( rec.would_be_safe_if_require_opp_beats_by_2_cycles_count );
    writer.Key( "would_be_safe_if_safe_without_noise_count" );
    writer.Int( rec.would_be_safe_if_safe_without_noise_count );
    writer.Key( "would_be_safe_if_ignore_maybe_flag_count" );
    writer.Int( rec.would_be_safe_if_ignore_maybe_flag_count );
    writer.Key( "would_be_safe_if_receiver_mark_dist_gt_5_count" );
    writer.Int( rec.would_be_safe_if_receiver_mark_dist_gt_5_count );
    writer.Key( "would_be_safe_if_first_speed_max_count" );
    writer.Int( rec.would_be_safe_if_first_speed_max_count );
    writer.Key( "would_apply_first_line_m5_gain5_a" );
    writer.Bool( rec.would_apply_first_line_m5_gain5_a );
    writer.Key( "would_apply_first_line_m8_gain5_a" );
    writer.Bool( rec.would_apply_first_line_m8_gain5_a );
    writer.Key( "would_apply_first_line_m10_gain5_a" );
    writer.Bool( rec.would_apply_first_line_m10_gain5_a );
    writer.Key( "would_apply_first_line_m5_gain3_a" );
    writer.Bool( rec.would_apply_first_line_m5_gain3_a );
    writer.Key( "would_apply_first_line_m8_gain3_a" );
    writer.Bool( rec.would_apply_first_line_m8_gain3_a );
    writer.Key( "would_apply_first_line_m10_gain3_a" );
    writer.Bool( rec.would_apply_first_line_m10_gain3_a );
    writer.Key( "would_apply_first_line_m5_gain5_b" );
    writer.Bool( rec.would_apply_first_line_m5_gain5_b );
    writer.Key( "would_apply_first_line_m8_gain5_b" );
    writer.Bool( rec.would_apply_first_line_m8_gain5_b );
    writer.Key( "would_apply_first_line_m10_gain5_b" );
    writer.Bool( rec.would_apply_first_line_m10_gain5_b );
    writer.Key( "would_apply_first_line_m5_gain3_b" );
    writer.Bool( rec.would_apply_first_line_m5_gain3_b );
    writer.Key( "would_apply_first_line_m8_gain3_b" );
    writer.Bool( rec.would_apply_first_line_m8_gain3_b );
    writer.Key( "would_apply_first_line_m10_gain3_b" );
    writer.Bool( rec.would_apply_first_line_m10_gain3_b );

    writeLineNearMissObject( writer, "near_miss_current_line", rec.near_miss_current_line );
    writeLineNearMissObject( writer, "near_miss_first_line", rec.near_miss_first_line );
    writeLineNearMissObject( writer, "near_miss_backline", rec.near_miss_backline );

    if ( rec.best_first_line_candidate_valid )
    {
        writer.Key( "best_first_line_candidate" );
        writer.StartObject();
        writer.Key( "receiver_unum" );
        writer.Int( rec.best_first_line_candidate_receiver_unum );
        if ( rec.best_first_line_candidate_pass_type
             && rec.best_first_line_candidate_pass_type[0] != '\0' )
        {
            writer.Key( "pass_type" );
            writer.String( rec.best_first_line_candidate_pass_type );
        }
        if ( rec.best_first_line_candidate_receiver_lane
             && rec.best_first_line_candidate_receiver_lane[0] != '\0' )
        {
            writer.Key( "receiver_lane" );
            writer.String( rec.best_first_line_candidate_receiver_lane );
        }
        if ( rec.best_first_line_candidate_target.isValid() )
        {
            writeVec2( writer, "target", rec.best_first_line_candidate_target );
        }
        if ( rec.best_first_line_candidate_passer_pos.isValid() )
        {
            writeVec2( writer, "passer_pos", rec.best_first_line_candidate_passer_pos );
        }
        if ( rec.best_first_line_candidate_receiver_pos.isValid() )
        {
            writeVec2( writer, "receiver_pos", rec.best_first_line_candidate_receiver_pos );
        }
        if ( rec.best_first_line_candidate_ball_start_pos.isValid() )
        {
            writeVec2( writer, "ball_start_pos",
                       rec.best_first_line_candidate_ball_start_pos );
        }
        writeScoreIfValid( writer, "replacement_score", rec.best_first_line_candidate_score );
        writeScoreIfValid( writer, "score_gap", rec.best_first_line_candidate_score_gap );
        writeScoreIfValid( writer, "receiver_mark_dist",
                           rec.best_first_line_candidate_receiver_mark_dist );
        writeScoreIfValid( writer, "target_x_gain",
                           rec.best_first_line_candidate_target_x_gain );
        writer.Key( "danger_eval" );
        writer.Int( rec.best_first_line_candidate_danger_eval );
        writer.Key( "safe_candidate" );
        writer.Bool( rec.best_first_line_candidate_safe_candidate );
        writer.Key( "safe_with_noise" );
        writer.Bool( rec.best_first_line_candidate_safe_with_noise );
        if ( rec.best_first_line_candidate_safe_with_noise_reason
             && rec.best_first_line_candidate_safe_with_noise_reason[0] != '\0' )
        {
            writer.Key( "safe_with_noise_reason" );
            writer.String( rec.best_first_line_candidate_safe_with_noise_reason );
        }
        writer.Key( "safe_without_noise" );
        writer.Bool( rec.best_first_line_candidate_safe_without_noise );
        writer.Key( "intercept_ok" );
        writer.Bool( rec.best_first_line_candidate_intercept_ok );
        writer.Key( "congestion_ok" );
        writer.Bool( rec.best_first_line_candidate_congestion_ok );
        writer.Key( "receiver_reach_cycle" );
        writer.Int( rec.best_first_line_candidate_receiver_reach_cycle );
        writer.Key( "ball_travel_cycle" );
        writer.Int( rec.best_first_line_candidate_ball_travel_cycle );
        writer.Key( "generator_ball_move_step" );
        writer.Int( rec.best_first_line_candidate_generator_ball_move_step );
        writer.Key( "generator_receiver_step" );
        writer.Int( rec.best_first_line_candidate_generator_receiver_step );
        writer.Key( "generator_opponent_step" );
        writer.Int( rec.best_first_line_candidate_generator_opponent_step );
        writer.Key( "generator_kick_count" );
        writer.Int( rec.best_first_line_candidate_generator_kick_count );
        writer.Key( "generator_o_step" );
        writer.Int( rec.best_first_line_candidate_generator_o_step );
        writer.Key( "generator_self_step" );
        writer.Int( rec.best_first_line_candidate_generator_self_step );
        writer.Key( "generator_tm_step" );
        writer.Int( rec.best_first_line_candidate_generator_tm_step );
        writer.Key( "generator_opp_step" );
        writer.Int( rec.best_first_line_candidate_generator_opp_step );
        writer.Key( "generator_opp_minus_receiver_step" );
        writer.Int( rec.best_first_line_candidate_generator_opp_minus_receiver_step );
        writer.Key( "generator_opp_minus_ball_step" );
        writer.Int( rec.best_first_line_candidate_generator_opp_minus_ball_step );
        writer.Key( "generator_opp_minus_kick_count" );
        writer.Int( rec.best_first_line_candidate_generator_opp_minus_kick_count );
        writer.Key( "opponent_reach_cycle" );
        writer.Int( rec.best_first_line_candidate_opponent_reach_cycle );
        writer.Key( "opponent_reach_cycle_diff" );
        writer.Int( rec.best_first_line_candidate_opponent_reach_cycle_diff );
        writer.Key( "opp_can_intercept_before_kick" );
        writer.Bool( rec.best_first_line_candidate_opp_can_intercept_before_kick );
        writer.Key( "opp_can_intercept_before_kick_maybe" );
        writer.Bool( rec.best_first_line_candidate_opp_can_intercept_before_kick_maybe );
        writer.Key( "nearest_opponent_unum_to_path" );
        writer.Int( rec.best_first_line_candidate_nearest_opponent_unum_to_path );
        writer.Key( "generator_blocking_opponent_unum" );
        writer.Int( rec.best_first_line_candidate_generator_blocking_opponent_unum );
        if ( rec.best_first_line_candidate_nearest_opponent_pos.isValid() )
        {
            writeVec2( writer, "nearest_opponent_pos",
                       rec.best_first_line_candidate_nearest_opponent_pos );
        }
        if ( rec.best_first_line_candidate_generator_blocking_opponent_pos.isValid() )
        {
            writeVec2( writer, "generator_blocking_opponent_pos",
                       rec.best_first_line_candidate_generator_blocking_opponent_pos );
        }
        if ( rec.best_first_line_candidate_generator_receiver_pos.isValid() )
        {
            writeVec2( writer, "generator_receiver_pos",
                       rec.best_first_line_candidate_generator_receiver_pos );
        }
        if ( rec.best_first_line_candidate_generator_ball_pos.isValid() )
        {
            writeVec2( writer, "generator_ball_pos",
                       rec.best_first_line_candidate_generator_ball_pos );
        }
        writeScoreIfValid( writer, "opponent_to_path_min_dist",
                           rec.best_first_line_candidate_opponent_to_path_min_dist );
        writeScoreIfValid( writer, "opponent_to_target_dist",
                           rec.best_first_line_candidate_opponent_to_target_dist );
        writeScoreIfValid( writer, "opponent_to_receiver_dist",
                           rec.best_first_line_candidate_opponent_to_receiver_dist );
        if ( rec.best_first_line_candidate_intercept_reason
             && rec.best_first_line_candidate_intercept_reason[0] != '\0' )
        {
            writer.Key( "intercept_reason" );
            writer.String( rec.best_first_line_candidate_intercept_reason );
        }
        writeScoreIfValid( writer, "first_speed",
                           rec.best_first_line_candidate_first_speed );
        writeScoreIfValid( writer, "ball_speed_max",
                           rec.best_first_line_candidate_ball_speed_max );
        writeScoreIfValid( writer, "pass_angle",
                           rec.best_first_line_candidate_pass_angle );
        writer.Key( "receiver_pos_count" );
        writer.Int( rec.best_first_line_candidate_receiver_pos_count );
        writer.Key( "opponent_pos_count" );
        writer.Int( rec.best_first_line_candidate_opponent_pos_count );
        writeScoreIfValid( writer, "pass_distance",
                           rec.best_first_line_candidate_pass_distance );
        writeScoreIfValid( writer, "target_nearest_opp_dist",
                           rec.best_first_line_candidate_target_nearest_opp_dist );
        writer.Key( "opponent_count_near_path" );
        writer.Int( rec.best_first_line_candidate_opponent_count_near_path );
        writer.Key( "opponent_count_near_receiver" );
        writer.Int( rec.best_first_line_candidate_opponent_count_near_receiver );
        writer.Key( "intercept_cycle_diff" );
        writer.Int( rec.best_first_line_candidate_intercept_cycle_diff );
        writer.Key( "delta_generator_vs_downstream_receiver" );
        writer.Int( rec.best_first_line_candidate_delta_generator_vs_downstream_receiver );
        writer.Key( "delta_generator_vs_downstream_opponent" );
        writer.Int( rec.best_first_line_candidate_delta_generator_vs_downstream_opponent );
        writer.Key( "delta_generator_vs_downstream_ball" );
        writer.Int( rec.best_first_line_candidate_delta_generator_vs_downstream_ball );
        if ( rec.best_first_line_candidate_generator_safety_reference
             && rec.best_first_line_candidate_generator_safety_reference[0] != '\0' )
        {
            writer.Key( "generator_safety_reference" );
            writer.String( rec.best_first_line_candidate_generator_safety_reference );
        }
        if ( rec.best_first_line_candidate_downstream_safety_reference
             && rec.best_first_line_candidate_downstream_safety_reference[0] != '\0' )
        {
            writer.Key( "downstream_safety_reference" );
            writer.String( rec.best_first_line_candidate_downstream_safety_reference );
        }
        writer.Key( "cycles_directly_comparable" );
        writer.Bool( rec.best_first_line_candidate_cycles_directly_comparable );
        writer.Key( "normalized_intercept_margin" );
        writer.Int( rec.best_first_line_candidate_normalized_intercept_margin );
        if ( rec.best_first_line_candidate_normalized_intercept_reason
             && rec.best_first_line_candidate_normalized_intercept_reason[0] != '\0' )
        {
            writer.Key( "normalized_intercept_reason" );
            writer.String( rec.best_first_line_candidate_normalized_intercept_reason );
        }
        if ( rec.best_first_line_candidate_mismatch_reason
             && rec.best_first_line_candidate_mismatch_reason[0] != '\0' )
        {
            writer.Key( "mismatch_reason" );
            writer.String( rec.best_first_line_candidate_mismatch_reason );
        }
        writer.Key( "breaks_first_line" );
        writer.Bool( rec.best_first_line_candidate_breaks_first_line );
        writer.Key( "gain3_ok" );
        writer.Bool( rec.best_first_line_candidate_gain3_ok );
        writer.Key( "gain5_ok" );
        writer.Bool( rec.best_first_line_candidate_gain5_ok );
        writer.Key( "center_half_ok" );
        writer.Bool( rec.best_first_line_candidate_center_half_ok );
        writer.Key( "safe_ok" );
        writer.Bool( rec.best_first_line_candidate_safe_ok );
        writer.Key( "onside_ok" );
        writer.Bool( rec.best_first_line_candidate_onside_ok );
        writer.Key( "mark_ok" );
        writer.Bool( rec.best_first_line_candidate_mark_ok );
        writer.Key( "margin5_ok" );
        writer.Bool( rec.best_first_line_candidate_margin5_ok );
        writer.Key( "margin8_ok" );
        writer.Bool( rec.best_first_line_candidate_margin8_ok );
        writer.Key( "margin10_ok" );
        writer.Bool( rec.best_first_line_candidate_margin10_ok );
        writer.Key( "selected_gate_a_ok" );
        writer.Bool( rec.best_first_line_candidate_selected_gate_a_ok );
        writer.Key( "selected_gate_b_ok" );
        writer.Bool( rec.best_first_line_candidate_selected_gate_b_ok );
        if ( ! rec.best_first_line_candidate_failed_gates.empty() )
        {
            writer.Key( "failed_gates" );
            writer.StartArray();
            for ( std::vector< std::string >::const_iterator
                      it = rec.best_first_line_candidate_failed_gates.begin();
                  it != rec.best_first_line_candidate_failed_gates.end();
                  ++it )
            {
                writer.String( it->c_str() );
            }
            writer.EndArray();
        }
        if ( ! rec.best_first_line_candidate_failed_safety_reasons.empty() )
        {
            writer.Key( "failed_safety_reasons" );
            writer.StartArray();
            for ( std::vector< std::string >::const_iterator
                      it = rec.best_first_line_candidate_failed_safety_reasons.begin();
                  it != rec.best_first_line_candidate_failed_safety_reasons.end();
                  ++it )
            {
                writer.String( it->c_str() );
            }
            writer.EndArray();
        }
        writer.EndObject();
    }
    if ( rec.best_safe_first_line_candidate_valid )
    {
        writer.Key( "best_safe_first_line_candidate" );
        writer.StartObject();
        writer.Key( "receiver_unum" );
        writer.Int( rec.best_safe_first_line_candidate_receiver_unum );
        if ( rec.best_safe_first_line_candidate_pass_type
             && rec.best_safe_first_line_candidate_pass_type[0] != '\0' )
        {
            writer.Key( "pass_type" );
            writer.String( rec.best_safe_first_line_candidate_pass_type );
        }
        if ( rec.best_safe_first_line_candidate_receiver_lane
             && rec.best_safe_first_line_candidate_receiver_lane[0] != '\0' )
        {
            writer.Key( "receiver_lane" );
            writer.String( rec.best_safe_first_line_candidate_receiver_lane );
        }
        if ( rec.best_safe_first_line_candidate_target.isValid() )
        {
            writeVec2( writer, "target", rec.best_safe_first_line_candidate_target );
        }
        writeScoreIfValid( writer, "score", rec.best_safe_first_line_candidate_score );
        writeScoreIfValid( writer, "score_gap", rec.best_safe_first_line_candidate_score_gap );
        writeScoreIfValid( writer, "target_x_gain",
                           rec.best_safe_first_line_candidate_target_x_gain );
        writer.Key( "normalized_intercept_margin" );
        writer.Int( rec.best_safe_first_line_candidate_normalized_intercept_margin );
        if ( rec.best_safe_first_line_candidate_normalized_intercept_reason
             && rec.best_safe_first_line_candidate_normalized_intercept_reason[0] != '\0' )
        {
            writer.Key( "normalized_intercept_reason" );
            writer.String( rec.best_safe_first_line_candidate_normalized_intercept_reason );
        }
        writer.EndObject();
    }
    if ( rec.best_upgrade_candidate_valid )
    {
        writer.Key( "best_upgrade_candidate" );
        writer.StartObject();
        writer.Key( "receiver_unum" );
        writer.Int( rec.best_upgrade_candidate_receiver_unum );
        if ( rec.best_upgrade_candidate_pass_type
             && rec.best_upgrade_candidate_pass_type[0] != '\0' )
        {
            writer.Key( "pass_type" );
            writer.String( rec.best_upgrade_candidate_pass_type );
        }
        if ( rec.best_upgrade_candidate_receiver_lane
             && rec.best_upgrade_candidate_receiver_lane[0] != '\0' )
        {
            writer.Key( "receiver_lane" );
            writer.String( rec.best_upgrade_candidate_receiver_lane );
        }
        if ( rec.best_upgrade_candidate_target.isValid() )
        {
            writeVec2( writer, "target", rec.best_upgrade_candidate_target );
        }
        writeScoreIfValid( writer, "score", rec.best_upgrade_candidate_score );
        writeScoreIfValid( writer, "score_gap", rec.best_upgrade_candidate_score_gap );
        writeScoreIfValid( writer, "target_x_gain",
                           rec.best_upgrade_candidate_target_x_gain );
        writeScoreIfValid( writer, "target_dist_to_goal",
                           rec.best_upgrade_candidate_target_dist_to_goal );
        writer.Key( "normalized_intercept_margin" );
        writer.Int( rec.best_upgrade_candidate_normalized_intercept_margin );
        writer.EndObject();
    }

    if ( rec.near_miss.valid )
    {
        writer.Key( "near_miss" );
        writer.StartObject();
        if ( rec.near_miss.receiver_unum > 0 )
        {
            writer.Key( "receiver_unum" );
            writer.Int( rec.near_miss.receiver_unum );
        }
        if ( rec.near_miss.target.isValid() )
        {
            writeVec2( writer, "target", rec.near_miss.target );
        }
        if ( rec.near_miss.lane && rec.near_miss.lane[0] != '\0' )
        {
            writer.Key( "lane" );
            writer.String( rec.near_miss.lane );
        }
        writeScoreIfValid( writer, "score", rec.near_miss.score );
        writeScoreIfValid( writer, "score_gap_to_selected",
                           rec.near_miss.score_gap_to_selected );
        writeScoreIfValid( writer, "target_x_gain", rec.near_miss.target_x_gain );
        writer.Key( "breaks_line_v1" );
        writer.Bool( rec.near_miss.breaks_line_v1 );
        writer.Key( "breaks_line_v2" );
        writer.Bool( rec.near_miss.breaks_line_v2 );
        writeScoreIfValid( writer, "defensive_line_x", rec.near_miss.defensive_line_x );
        writeScoreIfValid( writer, "target_x", rec.near_miss.target_x );
        writeScoreIfValid( writer, "carrier_x", rec.near_miss.carrier_x );
        writer.Key( "opponents_between_ball_and_goal" );
        writer.Int( rec.near_miss.opponents_between_ball_and_goal );
        writer.Key( "compact_line_count" );
        writer.Int( rec.near_miss.compact_line_count );
        if ( rec.near_miss.receiver_lane && rec.near_miss.receiver_lane[0] != '\0' )
        {
            writer.Key( "receiver_lane" );
            writer.String( rec.near_miss.receiver_lane );
        }
        if ( rec.near_miss.receiver_mark_dist >= 0.0 )
        {
            writer.Key( "receiver_mark_dist" );
            writer.Double( rec.near_miss.receiver_mark_dist );
        }
        writer.Key( "danger_eval" );
        writer.Int( rec.near_miss.danger_eval );
        writer.Key( "safe_candidate" );
        writer.Bool( rec.near_miss.safe_candidate );
        writer.Key( "offside" );
        writer.Bool( rec.near_miss.offside );
        if ( ! rec.near_miss.rejection_reasons_v1.empty() )
        {
            writer.Key( "rejection_reasons_v1" );
            writer.StartArray();
            for ( std::vector< std::string >::const_iterator
                      it = rec.near_miss.rejection_reasons_v1.begin();
                  it != rec.near_miss.rejection_reasons_v1.end();
                  ++it )
            {
                writer.String( it->c_str() );
            }
            writer.EndArray();
        }
        if ( ! rec.near_miss.rejection_reasons_v2.empty() )
        {
            writer.Key( "rejection_reasons_v2" );
            writer.StartArray();
            for ( std::vector< std::string >::const_iterator
                      it = rec.near_miss.rejection_reasons_v2.begin();
                  it != rec.near_miss.rejection_reasons_v2.end();
                  ++it )
            {
                writer.String( it->c_str() );
            }
            writer.EndArray();
        }
        writer.EndObject();
    }

    if ( rec.original_action && rec.original_action[0] != '\0' )
    {
        writer.Key( "original_action" );
        writer.String( rec.original_action );
    }
    if ( rec.original_receiver > 0 )
    {
        writer.Key( "original_receiver" );
        writer.Int( rec.original_receiver );
    }
    if ( rec.original_target.isValid() )
    {
        writeVec2( writer, "original_target", rec.original_target );
    }
    if ( rec.original_lane && rec.original_lane[0] != '\0' )
    {
        writer.Key( "original_lane" );
        writer.String( rec.original_lane );
    }
    writeScoreIfValid( writer, "original_score", rec.original_score );

    if ( rec.replacement_receiver > 0 )
    {
        writer.Key( "replacement_receiver" );
        writer.Int( rec.replacement_receiver );
    }
    if ( rec.replacement_target.isValid() )
    {
        writeVec2( writer, "replacement_target", rec.replacement_target );
    }
    if ( rec.replacement_lane && rec.replacement_lane[0] != '\0' )
    {
        writer.Key( "replacement_lane" );
        writer.String( rec.replacement_lane );
    }
    writeScoreIfValid( writer, "replacement_score", rec.replacement_score );
    writeScoreIfValid( writer, "score_gap", rec.score_gap );
    writeScoreIfValid( writer, "target_x_gain", rec.target_x_gain );
    writer.Key( "breaks_line" );
    writer.Bool( rec.breaks_line );
    if ( rec.receiver_mark_dist >= 0.0 )
    {
        writer.Key( "receiver_mark_dist" );
        writer.Double( rec.receiver_mark_dist );
    }
    writer.Key( "danger_eval" );
    writer.Int( rec.danger_eval );
    if ( rec.skip_reason && rec.skip_reason[0] != '\0' )
    {
        writer.Key( "skip_reason" );
        writer.String( rec.skip_reason );
    }

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
