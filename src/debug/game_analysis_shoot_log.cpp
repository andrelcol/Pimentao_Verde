#include "game_analysis_shoot_log.h"

#include "game_analysis_chain_shoot_plan_followup.h"
#include "game_analysis_logger.h"
#include "game_analysis_context.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"
#include "../data_extractor/offensive_data_extractor.h"
#include "../chain_action/bhv_strict_check_shoot.h"
#include "../chain_action/shoot_generator.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/game_mode.h>
#include <rcsc/player/world_model.h>

#include <cstring>
#include <cstdio>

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

void
writeInternalFrameFields( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                          const rcsc::WorldModel & wm,
                          const bool ball_in_final_third )
{
    const GameAnalysisFieldZone zone = gameAnalysisFieldZone( wm );

    writer.Key( "world_model_frame" );
    writer.String( gameAnalysisWorldModelFrame() );
    writer.Key( "internal_ball_in_final_third" );
    writer.Bool( ball_in_final_third );
    writer.Key( "internal_field_zone" );
    writer.String( gameAnalysisFieldZoneString( zone ).c_str() );
}

void
writeCourseFields( rapidjson::Writer< rapidjson::StringBuffer > & writer,
                   const ShootGenerator::Course & course )
{
    writer.Key( "best_course_index" );
    writer.Int( course.index_ );
    writer.Key( "best_score" );
    writer.Double( course.score_ );
    writeVec2( writer, "target", course.target_point_ );
    writer.Key( "first_ball_speed" );
    writer.Double( course.first_ball_speed_ );
    writer.Key( "kick_step" );
    writer.Int( course.kick_step_ );
}

}

/*-------------------------------------------------------------------*/

bool
GameAnalysisShootLog::ready( const rcsc::WorldModel & wm )
{
    return GameAnalysisLogger::i().ensureMatchDirForPlayer( wm );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logDoShootInvoked( const rcsc::WorldModel & wm )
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
    writer.String( "do_shoot_invoked" );
    writeCommonFields( writer, wm );
    writer.Key( "kickable" );
    writer.Bool( wm.self().isKickable() );
    writeVec2( writer, "ball_pos", wm.ball().pos() );
    if ( gameAnalysisPositionValid( wm.self().pos() ) )
    {
        writeVec2( writer, "self_pos", wm.self().pos() );
    }
    else
    {
        writer.Key( "self_pos_valid" );
        writer.Bool( false );
    }
    const bool final_third = gameAnalysisIsFinalThird( wm );
    writer.Key( "final_third" );
    writer.Bool( final_third );
    writeInternalFrameFields( writer, wm, final_third );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
    gameAnalysisMarkChainPlanDoShootInvoked( wm );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logDoShootThresholdTry( const rcsc::WorldModel & wm,
                                              const double threshold,
                                              const bool success )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "do_shoot_threshold_try" );
    writeCommonFields( writer, wm );
    writer.Key( "threshold" );
    writer.Double( threshold );
    writer.Key( "result" );
    writer.String( success ? "success" : "fail" );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logDoShootSuccess( const rcsc::WorldModel & wm,
                                         const double threshold )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    const Setting * setting = Setting::i();
    const bool use_smart_shoot = setting->mChainAction->mUseSmartShoot;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "do_shoot_success" );
    writeCommonFields( writer, wm );
    writer.Key( "threshold" );
    writer.Double( threshold );
    writer.Key( "use_smart_shoot" );
    writer.Bool( use_smart_shoot );
    if ( Bhv_StrictCheckShoot::target.isValid() )
    {
        writeVec2( writer, "target", Bhv_StrictCheckShoot::target );
    }
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
    gameAnalysisMarkChainPlanDoShootSuccess( wm );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logDoShootAllFailed( const rcsc::WorldModel & wm )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "do_shoot_all_failed" );
    writeCommonFields( writer, wm );
    writer.Key( "all_thresholds_failed" );
    writer.Bool( true );
    writer.Key( "kickable" );
    writer.Bool( wm.self().isKickable() );
    const bool final_third = gameAnalysisIsFinalThird( wm );
    writer.Key( "final_third" );
    writer.Bool( final_third );
    writeInternalFrameFields( writer, wm, final_third );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logSmartShootPath( const rcsc::WorldModel & wm,
                                         const bool smart_shoot_enabled,
                                         const bool course_valid,
                                         const char * fallback_reason,
                                         const bool kick_success )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "smart_shoot_path" );
    writeCommonFields( writer, wm );
    writer.Key( "smart_shoot_enabled" );
    writer.Bool( smart_shoot_enabled );
    writer.Key( "course_valid" );
    writer.Bool( course_valid );
    if ( fallback_reason && fallback_reason[0] != '\0' )
    {
        writer.Key( "fallback_reason" );
        writer.String( fallback_reason );
    }
    writer.Key( "kick_success" );
    writer.Bool( kick_success );
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logSmartShootEval( const rcsc::WorldModel & wm,
                                         const std::size_t num_courses,
                                         const SmartShootSelection & selection,
                                         const char * invalid_reason )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "smart_shoot_eval" );
    writeCommonFields( writer, wm );
    writer.Key( "num_courses" );
    writer.Uint( static_cast< unsigned >( num_courses ) );
    writer.Key( "valid" );
    writer.Bool( selection.valid );
    if ( invalid_reason && invalid_reason[0] != '\0' )
    {
        writer.Key( "invalid_reason" );
        writer.String( invalid_reason );
    }

    if ( selection.valid )
    {
        writeCourseFields( writer, selection.course );
    }

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
    gameAnalysisMarkChainPlanSmartShoot( wm,
                                         selection.valid,
                                         ShootGenerator::instance().diagCoursesPushed() );
}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logStrictShoot( const rcsc::WorldModel & wm,
                                      const double opp_dist_thr,
                                      const std::size_t num_courses,
                                      const ShootGenerator::Course * best_course,
                                      const bool empty_container,
                                      const bool below_min_score,
                                      const bool kick_executed )
{
    if ( ! ready( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "strict_shoot" );
    writeCommonFields( writer, wm );
    writer.Key( "opp_dist_thr" );
    writer.Double( opp_dist_thr );
    writer.Key( "num_courses" );
    writer.Uint( static_cast< unsigned >( num_courses ) );
    writer.Key( "empty_container" );
    writer.Bool( empty_container );
    writer.Key( "below_min_score" );
    writer.Bool( below_min_score );
    writer.Key( "kick_executed" );
    writer.Bool( kick_executed );

    if ( best_course )
    {
        writeCourseFields( writer, *best_course );
    }

    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
}

/*-------------------------------------------------------------------*/

namespace {

const char *
deriveEmptyReason( const ShootGeneratorSummaryDiag & diag )
{
    if ( diag.early_exit )
    {
        if ( std::strcmp( diag.early_exit, "not_kickable_intercept" ) == 0 )
        {
            return "early_not_kickable";
        }
        if ( std::strcmp( diag.early_exit, "game_mode" ) == 0 )
        {
            return "early_game_mode";
        }
        if ( std::strcmp( diag.early_exit, "over_distance" ) == 0 )
        {
            return "early_over_distance";
        }
        return "unknown";
    }

    if ( diag.target_points_tested == 0 )
    {
        return "no_target_points";
    }

    if ( diag.courses_pushed > 0 )
    {
        return "";
    }

    if ( diag.rejected_opponent_reach > 0
         && diag.rejected_opponent_reach >= diag.rejected_inner_failed )
    {
        return "all_rejected_by_opponent";
    }

    if ( diag.rejected_goalie_precheck >= diag.target_points_tested
         && diag.target_points_tested > 0 )
    {
        return "all_rejected_by_goalie";
    }

    if ( diag.rejected_inner_failed > 0 )
    {
        return "all_rejected_by_geometry";
    }

    return "unknown";
}

}

/*-------------------------------------------------------------------*/

void
GameAnalysisShootLog::logShootGeneratorSummary( const rcsc::WorldModel & wm,
                                                const ShootGeneratorSummaryDiag & diag )
{
    if ( ! wm.self().isKickable() )
    {
        return;
    }

    const bool final_third = gameAnalysisIsFinalThird( wm );
    if ( ! final_third && diag.courses_pushed > 0 )
    {
        return;
    }

    if ( ! ready( wm ) )
    {
        return;
    }

    const Setting * setting = Setting::i();
    const bool use_shoot_safe = setting->mChainAction->mUseShootSafe;
    const char * world_mode
        = ( OffensiveDataExtractor::i().option.output_worldMode == FULLSTATE
            ? "fullstate"
            : "normal" );

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );

    writer.StartObject();
    writer.Key( "type" );
    writer.String( "shoot_generator_summary" );
    writeCommonFields( writer, wm );
    gameAnalysisWriteTrainerContext( writer );
    writer.Key( "kickable" );
    writer.Bool( wm.self().isKickable() );
    writer.Key( "final_third" );
    writer.Bool( final_third );
    writer.Key( "ball_in_final_third" );
    writer.Bool( diag.ball_in_final_third );
    writeInternalFrameFields( writer, wm, final_third );
    writer.Key( "self_within_shoot_range" );
    writer.Bool( diag.self_within_shoot_range );
    writeVec2( writer, "ball_pos", wm.ball().pos() );
    if ( gameAnalysisPositionValid( wm.self().pos() ) )
    {
        writeVec2( writer, "self_pos", wm.self().pos() );
    }
    else
    {
        writer.Key( "self_pos_valid" );
        writer.Bool( false );
    }
    writer.Key( "self_dist_to_goal" );
    writer.Double( diag.self_dist_to_goal );
    writer.Key( "ball_dist_to_goal" );
    writer.Double( diag.ball_dist_to_goal );
    writer.Key( "shootable_radius" );
    writer.Double( diag.shootable_radius );
    writer.Key( "gate_failed" );
    writer.String( diag.gate_failed ? diag.gate_failed : "none" );
    writer.Key( "use_side_aware_shoot_goal" );
    writer.Bool( diag.use_side_aware_shoot_goal );
    writer.Key( "attack_goal_x" );
    writer.Double( diag.attack_goal_x );
    writer.Key( "attack_goal_y" );
    writer.Double( diag.attack_goal_y );
    writer.Key( "dist_to_left_goal" );
    writer.Double( diag.dist_to_left_goal );
    writer.Key( "dist_to_right_goal" );
    writer.Double( diag.dist_to_right_goal );
    writer.Key( "opp_dist_thr" );
    writer.Double( diag.opp_dist_thr );
    writer.Key( "use_shoot_safe" );
    writer.Bool( use_shoot_safe );
    writer.Key( "world_mode" );
    writer.String( world_mode );
    writer.Key( "target_points_tested" );
    writer.Int( diag.target_points_tested );
    writer.Key( "courses_pushed" );
    writer.Int( diag.courses_pushed );
    writer.Key( "rejected_goalie_precheck" );
    writer.Int( diag.rejected_goalie_precheck );
    writer.Key( "rejected_opponent_reach" );
    writer.Int( diag.rejected_opponent_reach );
    writer.Key( "rejected_inner_failed" );
    writer.Int( diag.rejected_inner_failed );
    writer.Key( "rejected_other" );
    writer.Int( diag.rejected_other );
    writer.Key( "targets_first_fail_goalie_precheck" );
    writer.Int( diag.targets_first_fail_goalie_precheck );
    writer.Key( "targets_first_fail_opponent_reach" );
    writer.Int( diag.targets_first_fail_opponent_reach );
    writer.Key( "targets_first_fail_speed_search_failed" );
    writer.Int( diag.targets_first_fail_speed_search_failed );
    writer.Key( "targets_first_fail_pushed" );
    writer.Int( diag.targets_first_fail_pushed );
    writer.Key( "targets_first_fail_unknown" );
    writer.Int( diag.targets_first_fail_unknown );
    if ( diag.goalie_precheck_diag_valid )
    {
        writer.Key( "goalie_precheck_events" );
        writer.Int( diag.goalie_precheck_events );
        writer.Key( "goalie_pos_count_min" );
        writer.Int( diag.goalie_pos_count_min );
        writer.Key( "goalie_pos_count_max" );
        writer.Int( diag.goalie_pos_count_max );
        writer.Key( "dir_count_min" );
        writer.Int( diag.dir_count_min );
        writer.Key( "dir_count_max" );
        writer.Int( diag.dir_count_max );
        writer.Key( "goalie_out_of_goal_true_count" );
        writer.Int( diag.goalie_out_of_goal_true_count );
    }
    if ( diag.goal_range_logged )
    {
        writer.Key( "goal_l_x" );
        writer.Double( diag.goal_l_x );
        writer.Key( "goal_r_x" );
        writer.Double( diag.goal_r_x );
        writer.Key( "goal_l" );
        writer.StartObject();
        writer.Key( "x" );
        writer.Double( diag.goal_l_x );
        writer.Key( "y" );
        writer.Double( diag.goal_l_y );
        writer.EndObject();
        writer.Key( "goal_r" );
        writer.StartObject();
        writer.Key( "x" );
        writer.Double( diag.goal_r_x );
        writer.Key( "y" );
        writer.Double( diag.goal_r_y );
        writer.EndObject();
        writer.Key( "goal_width_after_safe" );
        writer.Double( diag.goal_width_after_safe );
    }
    if ( diag.opponent_reach_diag_valid )
    {
        writer.Key( "opponent_reach_block_count" );
        writer.Int( diag.opponent_reach_block_count );
        writer.Key( "first_blocking_opponent_unum" );
        writer.Int( diag.first_blocking_opponent_unum );
        writer.Key( "most_frequent_blocking_opponent_unum" );
        writer.Int( diag.most_frequent_blocking_opponent_unum );
        writer.Key( "nearest_blocking_opponent_dist_min" );
        writer.Double( diag.nearest_blocking_opponent_dist_min );
        writer.Key( "nearest_blocking_opponent_dist_avg" );
        writer.Double( diag.nearest_blocking_opponent_dist_avg );
        writer.Key( "opponent_reach_cycle_diff_min" );
        writer.Int( diag.opponent_reach_cycle_diff_min );
        writer.Key( "opponent_reach_cycle_diff_avg" );
        writer.Int( diag.opponent_reach_cycle_diff_avg );
        writer.Key( "blocked_target_y_min" );
        writer.Double( diag.blocked_target_y_min );
        writer.Key( "blocked_target_y_max" );
        writer.Double( diag.blocked_target_y_max );
        writer.Key( "blocked_target_count" );
        writer.Int( diag.blocked_target_count );
    }
    const bool emit_target_block_details
        = std::strcmp( diag.gate_failed ? diag.gate_failed : "", "none" ) == 0
          && diag.target_points_tested == 25
          && diag.courses_pushed == 0
          && ! diag.target_block_details.empty();
    if ( emit_target_block_details )
    {
        writer.Key( "target_block_details" );
        writer.StartArray();
        for ( std::vector< ShootTargetBlockDetailDiag >::const_iterator it = diag.target_block_details.begin();
              it != diag.target_block_details.end();
              ++it )
        {
            writer.StartObject();
            writer.Key( "target_index" );
            writer.Int( it->target_index );
            writer.Key( "target_point" );
            writer.StartObject();
            writer.Key( "x" );
            writer.Double( it->target_x );
            writer.Key( "y" );
            writer.Double( it->target_y );
            writer.EndObject();
            writer.Key( "target_lane" );
            writer.String( it->target_lane ? it->target_lane : "" );
            writer.Key( "target_y" );
            writer.Double( it->target_y );
            writer.Key( "first_fail_reason" );
            writer.String( it->first_fail_reason ? it->first_fail_reason : "" );
            writer.Key( "blocking_opponent_unum" );
            writer.Int( it->blocking_opponent_unum );
            if ( it->blocking_opponent_pos_valid )
            {
                writer.Key( "blocking_opponent_pos" );
                writer.StartObject();
                writer.Key( "x" );
                writer.Double( it->blocking_opponent_x );
                writer.Key( "y" );
                writer.Double( it->blocking_opponent_y );
                writer.EndObject();
            }
            writer.Key( "blocking_opponent_dist_to_shot_path" );
            writer.Double( it->blocking_opponent_dist_to_shot_path );
            writer.Key( "opponent_reach_cycle" );
            writer.Int( it->opponent_reach_cycle );
            writer.Key( "ball_travel_cycle" );
            writer.Int( it->ball_travel_cycle );
            writer.Key( "opponent_reach_margin" );
            writer.Int( it->opponent_reach_margin );
            writer.Key( "blocker_is_goalie" );
            writer.Bool( it->blocker_is_goalie );
            writer.Key( "nearest_opponent_to_ball_unum" );
            writer.Int( it->nearest_opponent_to_ball_unum );
            writer.Key( "nearest_opponent_to_ball_dist" );
            writer.Double( it->nearest_opponent_to_ball_dist );
            writer.Key( "nearest_opponent_to_self_unum" );
            writer.Int( it->nearest_opponent_to_self_unum );
            writer.Key( "nearest_opponent_to_self_dist" );
            writer.Double( it->nearest_opponent_to_self_dist );
            if ( it->goalie_pos_valid )
            {
                writer.Key( "goalie_pos" );
                writer.StartObject();
                writer.Key( "x" );
                writer.Double( it->goalie_x );
                writer.Key( "y" );
                writer.Double( it->goalie_y );
                writer.EndObject();
            }
            writer.Key( "goalie_dist_to_target_line" );
            writer.Double( it->goalie_dist_to_target_line );
            writer.EndObject();
        }
        writer.EndArray();
    }
    if ( diag.early_exit )
    {
        writer.Key( "early_exit" );
        writer.String( diag.early_exit );
    }
    const char * empty_reason = deriveEmptyReason( diag );
    if ( empty_reason && empty_reason[0] != '\0' )
    {
        writer.Key( "empty_reason" );
        writer.String( empty_reason );
    }
    writer.EndObject();

    GameAnalysisLogger::i().appendPlayerShootLine( wm, buffer.GetString() );
}
