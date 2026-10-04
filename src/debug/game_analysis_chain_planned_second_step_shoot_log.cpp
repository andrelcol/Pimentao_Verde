#include "game_analysis_chain_planned_second_step_shoot_log.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

void
ChainPlannedSecondStepShootLog::logEvent(
    const rcsc::WorldModel & wm,
    const char * phase,
    const char * release_reason,
    const int plan_cycle,
    const int wait_cycles,
    const char * previous_chain_sequence,
    const char * first_action_type,
    const char * planned_second_action_type,
    const bool current_kickable,
    const double current_self_dist_to_goal,
    const int courses_pushed,
    const bool smart_shoot_valid,
    const char * smart_shoot_invalid_reason,
    const char * strict_shoot_result,
    const char * shoot_attempt_result,
    const bool do_shoot_invoked,
    const bool do_shoot_success,
    const char * selected_action_without_override,
    const int courses_zero_count,
    const bool kept_alive_on_courses_zero,
    const bool released_after_courses_zero_limit,
    const int max_courses_zero_cycles,
    const int max_wait_cycles,
    const int plan_age,
    const double distance_delta_since_plan,
    const bool carrier_still_same,
    const bool normal_behavior_allowed_this_cycle )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! GameAnalysisLogger::i().ensureMatchDirForPlayer( wm ) )
    {
        return;
    }

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "chain_planned_second_step_shoot" );
    writer.Key( "phase" );
    writer.String( phase ? phase : "unknown" );
    if ( release_reason && release_reason[0] != '\0' )
    {
        writer.Key( "release_reason" );
        writer.String( release_reason );
    }
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    writer.Key( "plan_cycle" );
    writer.Int( plan_cycle );
    writer.Key( "wait_cycles" );
    writer.Int( wait_cycles );
    if ( previous_chain_sequence && previous_chain_sequence[0] != '\0' )
    {
        writer.Key( "previous_chain_sequence" );
        writer.String( previous_chain_sequence );
    }
    if ( first_action_type && first_action_type[0] != '\0' )
    {
        writer.Key( "first_action_type" );
        writer.String( first_action_type );
    }
    if ( planned_second_action_type && planned_second_action_type[0] != '\0' )
    {
        writer.Key( "planned_second_action_type" );
        writer.String( planned_second_action_type );
    }
    writer.Key( "current_kickable" );
    writer.Bool( current_kickable );
    writer.Key( "current_self_dist_to_goal" );
    writer.Double( current_self_dist_to_goal );
    writer.Key( "courses_pushed" );
    writer.Int( courses_pushed );
    writer.Key( "smart_shoot_valid" );
    writer.Bool( smart_shoot_valid );
    if ( smart_shoot_invalid_reason && smart_shoot_invalid_reason[0] != '\0' )
    {
        writer.Key( "smart_shoot_invalid_reason" );
        writer.String( smart_shoot_invalid_reason );
    }
    if ( strict_shoot_result && strict_shoot_result[0] != '\0' )
    {
        writer.Key( "strict_shoot_result" );
        writer.String( strict_shoot_result );
    }
    if ( shoot_attempt_result && shoot_attempt_result[0] != '\0' )
    {
        writer.Key( "shoot_attempt_result" );
        writer.String( shoot_attempt_result );
    }
    writer.Key( "do_shoot_invoked" );
    writer.Bool( do_shoot_invoked );
    writer.Key( "do_shoot_success" );
    writer.Bool( do_shoot_success );
    if ( selected_action_without_override
         && selected_action_without_override[0] != '\0' )
    {
        writer.Key( "selected_action_without_override" );
        writer.String( selected_action_without_override );
    }
    writer.Key( "courses_zero_count" );
    writer.Int( courses_zero_count );
    writer.Key( "kept_alive_on_courses_zero" );
    writer.Bool( kept_alive_on_courses_zero );
    writer.Key( "released_after_courses_zero_limit" );
    writer.Bool( released_after_courses_zero_limit );
    writer.Key( "max_courses_zero_cycles" );
    writer.Int( max_courses_zero_cycles );
    writer.Key( "max_wait_cycles" );
    writer.Int( max_wait_cycles );
    writer.Key( "plan_age" );
    writer.Int( plan_age );
    writer.Key( "distance_delta_since_plan" );
    writer.Double( distance_delta_since_plan );
    writer.Key( "carrier_still_same" );
    writer.Bool( carrier_still_same );
    writer.Key( "normal_behavior_allowed_this_cycle" );
    writer.Bool( normal_behavior_allowed_this_cycle );
    gameAnalysisWriteTrainerContext( writer );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}
