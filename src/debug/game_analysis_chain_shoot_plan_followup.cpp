#include "game_analysis_chain_shoot_plan_followup.h"

#include "game_analysis_context.h"
#include "game_analysis_logger.h"
#include "game_analysis_trainer_context.h"
#include "../chain_action/action_chain_graph.h"
#include "../chain_action/action_state_pair.h"
#include "../chain_action/cooperative_action.h"
#include "../chain_action/shoot_generator.h"
#include "../setting.h"

#include <rapidjson/stringbuffer.h>
#include <rapidjson/writer.h>

#include <rcsc/common/server_param.h>

#include <cmath>
#include <cstring>

namespace {

struct ChainShootPlanPending {
    int plan_cycle = -1;
    int unum = -1;
    char sequence[48];
    char first_action_type[24];
    char second_action_type[24];
    rcsc::Vector2D first_action_target;
    rcsc::Vector2D second_action_target;
    int expected_shoot_cycle = -1;
    double self_dist_to_goal = -1.0;
    double best_chain_with_shoot_score = -1.0e10;
    double best_overall_chain_score = -1.0e10;
    int goal_terminal_rescore_applied = 0;
    int shoot_generator_courses = 0;
    rcsc::Vector2D plan_self_pos;
    rcsc::Vector2D plan_ball_pos;
    char executed_first_action[24];
    bool do_shoot_invoked = false;
    bool do_shoot_success = false;
    bool smart_shoot_valid = false;
    int smart_shoot_courses = 0;
    bool execution_recorded = false;
};

ChainShootPlanPending s_pending;
ChainShootPlanPending s_plan_event_logged;
bool s_has_pending = false;
bool s_plan_event_logged_flag = false;

int s_cycle_flags = -1;
int s_cycle_flags_unum = -1;
bool s_cycle_do_shoot_invoked = false;
bool s_cycle_do_shoot_success = false;
bool s_cycle_smart_shoot_valid = false;
int s_cycle_smart_shoot_courses = 0;

bool
analysis_ready( const rcsc::WorldModel & wm )
{
    if ( ! wm.self().isKickable() )
    {
        return false;
    }
    const Setting * setting = Setting::i();
    return setting && setting->mGameAnalysis
           && setting->mGameAnalysis->mEnableGameAnalysisLog;
}

void
reset_cycle_flags( const rcsc::WorldModel & wm )
{
    if ( s_cycle_flags != wm.time().cycle()
         || s_cycle_flags_unum != wm.self().unum() )
    {
        s_cycle_flags = wm.time().cycle();
        s_cycle_flags_unum = wm.self().unum();
        s_cycle_do_shoot_invoked = false;
        s_cycle_do_shoot_success = false;
        s_cycle_smart_shoot_valid = false;
        s_cycle_smart_shoot_courses = 0;
    }
}

void
copy_str( char * dest, std::size_t n, const char * src )
{
    if ( ! dest || n == 0 )
    {
        return;
    }
    if ( ! src )
    {
        dest[0] = '\0';
        return;
    }
    std::strncpy( dest, src, n - 1 );
    dest[n - 1] = '\0';
}

const char *
category_string( CooperativeAction::ActionCategory cat )
{
    switch ( cat )
    {
    case CooperativeAction::Hold:
        return "hold";
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Pass:
        return "pass";
    case CooperativeAction::Shoot:
        return "shoot";
    default:
        return "unknown";
    }
}

bool
sequence_contains_shoot( const char * sequence )
{
    return sequence && std::strstr( sequence, "shoot" ) != 0;
}

bool
sequence_is_dribble_shoot( const char * sequence )
{
    return sequence
           && std::strstr( sequence, "dribble" ) != 0
           && std::strstr( sequence, "shoot" ) != 0;
}

void
write_vec2( rapidjson::Writer< rapidjson::StringBuffer > & writer,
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
log_plan_event( const rcsc::WorldModel & wm,
                 const ChainShootPlanPending & plan )
{
    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "chain_shoot_plan_followup" );
    writer.Key( "event_phase" );
    writer.String( "plan" );
    writer.Key( "cycle" );
    writer.Int( wm.time().cycle() );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    gameAnalysisWriteTrainerContext( writer );
    writer.Key( "selected_chain_sequence" );
    writer.String( plan.sequence );
    writer.Key( "first_action_type" );
    writer.String( plan.first_action_type );
    if ( plan.first_action_target.isValid() )
    {
        write_vec2( writer, "first_action_target", plan.first_action_target );
    }
    writer.Key( "second_action_type" );
    writer.String( plan.second_action_type );
    if ( plan.second_action_target.isValid() )
    {
        write_vec2( writer, "second_action_target", plan.second_action_target );
    }
    writer.Key( "expected_shoot_cycle" );
    writer.Int( plan.expected_shoot_cycle );
    write_vec2( writer, "self_pos", plan.plan_self_pos );
    write_vec2( writer, "ball_pos", plan.plan_ball_pos );
    writer.Key( "self_dist_to_goal" );
    writer.Double( plan.self_dist_to_goal );
    writer.Key( "courses_pushed" );
    writer.Int( plan.shoot_generator_courses );
    writer.Key( "best_chain_with_shoot_score" );
    writer.Double( plan.best_chain_with_shoot_score );
    writer.Key( "best_overall_chain_score" );
    writer.Double( plan.best_overall_chain_score );
    writer.Key( "goal_terminal_rescore_applied" );
    writer.Int( plan.goal_terminal_rescore_applied );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
    s_plan_event_logged = plan;
    s_plan_event_logged_flag = true;
}

const char *
classify_followup( const rcsc::WorldModel & wm,
                   const ChainShootPlanPending & plan,
                   const char * current_chain_sequence,
                   const char * current_selected_action )
{
    if ( ! wm.self().isKickable() )
    {
        return "lost_kickable";
    }
    if ( current_chain_sequence && sequence_is_dribble_shoot( current_chain_sequence ) )
    {
        return "replanned_dribble_to_shoot";
    }
    if ( s_cycle_do_shoot_success
         || ( current_selected_action
              && std::strcmp( current_selected_action, "shoot" ) == 0 ) )
    {
        return "executed_shoot";
    }
    if ( std::strcmp( plan.executed_first_action, "dribble" ) == 0
         && current_selected_action
         && std::strcmp( current_selected_action, "dribble" ) == 0
         && ! sequence_contains_shoot( current_chain_sequence ) )
    {
        return "replanned_non_shoot";
    }
    if ( current_selected_action )
    {
        if ( std::strcmp( current_selected_action, "pass" ) == 0
             || std::strcmp( current_selected_action, "hold" ) == 0 )
        {
            return "selected_pass_or_hold";
        }
        if ( std::strcmp( current_selected_action, "dribble" ) == 0 )
        {
            return "replanned_non_shoot";
        }
    }
    if ( current_chain_sequence && ! sequence_contains_shoot( current_chain_sequence ) )
    {
        return "replanned_non_shoot";
    }
    return "unknown";
}

void
log_followup_event( const rcsc::WorldModel & wm,
                    const ChainShootPlanPending & plan,
                    const char * current_chain_sequence,
                    const char * current_selected_action,
                    bool current_has_shoot_chain )
{
    const int current_cycle = wm.time().cycle();
    const double current_dist
        = gameAnalysisDistToGoal( wm, wm.self().pos() );
    const double dist_delta = current_dist - plan.self_dist_to_goal;

    rapidjson::StringBuffer buffer;
    rapidjson::Writer< rapidjson::StringBuffer > writer( buffer );
    writer.StartObject();
    writer.Key( "type" );
    writer.String( "chain_shoot_plan_followup" );
    writer.Key( "event_phase" );
    writer.String( "followup" );
    writer.Key( "previous_plan_cycle" );
    writer.Int( plan.plan_cycle );
    writer.Key( "previous_first_action" );
    writer.String( plan.first_action_type );
    writer.Key( "previous_second_action" );
    writer.String( plan.second_action_type );
    writer.Key( "current_cycle" );
    writer.Int( current_cycle );
    writer.Key( "unum" );
    writer.Int( wm.self().unum() );
    gameAnalysisWriteTrainerContext( writer );
    write_vec2( writer, "current_self_pos", wm.self().pos() );
    write_vec2( writer, "current_ball_pos", wm.ball().pos() );
    writer.Key( "current_kickable" );
    writer.Bool( wm.self().isKickable() );
    writer.Key( "current_self_dist_to_goal" );
    writer.Double( current_dist );
    writer.Key( "dist_to_goal_delta_from_plan" );
    writer.Double( dist_delta );
    if ( current_chain_sequence )
    {
        writer.Key( "current_chain_sequence" );
        writer.String( current_chain_sequence );
    }
    if ( current_selected_action )
    {
        writer.Key( "current_selected_action_type" );
        writer.String( current_selected_action );
    }
    writer.Key( "current_has_shoot_chain" );
    writer.Bool( current_has_shoot_chain );
    writer.Key( "plan_cycle_do_shoot_invoked" );
    writer.Bool( plan.do_shoot_invoked );
    writer.Key( "plan_cycle_do_shoot_success" );
    writer.Bool( plan.do_shoot_success );
    writer.Key( "plan_cycle_executed_first_action" );
    writer.String( plan.executed_first_action[0] != '\0'
                       ? plan.executed_first_action
                       : "unknown" );
    writer.Key( "current_do_shoot_invoked" );
    writer.Bool( s_cycle_do_shoot_invoked );
    writer.Key( "current_do_shoot_success" );
    writer.Bool( s_cycle_do_shoot_success );
    writer.Key( "current_smart_shoot_valid" );
    writer.Bool( s_cycle_smart_shoot_valid );
    writer.Key( "current_courses_pushed" );
    writer.Int( ShootGenerator::instance().diagCoursesPushed() );
    const char * result
        = classify_followup( wm, plan, current_chain_sequence, current_selected_action );
    writer.Key( "followup_result" );
    writer.String( result );
    writer.Key( "cycles_after_plan" );
    writer.Int( current_cycle - plan.plan_cycle );
    writer.EndObject();
    GameAnalysisLogger::i().appendPlayerDecisionLine( wm, buffer.GetString() );
}

} // namespace

void
gameAnalysisProcessChainShootPlanFollowup(
    const rcsc::WorldModel & wm,
    const char * current_chain_sequence,
    const char * current_selected_action,
    bool current_has_shoot_chain )
{
    if ( ! analysis_ready( wm ) )
    {
        return;
    }
    reset_cycle_flags( wm );

    if ( ! s_has_pending )
    {
        return;
    }
    if ( s_pending.unum != wm.self().unum() )
    {
        return;
    }
    if ( wm.time().cycle() <= s_pending.plan_cycle )
    {
        return;
    }

    log_followup_event( wm,
                        s_pending,
                        current_chain_sequence,
                        current_selected_action,
                        current_has_shoot_chain );
    s_has_pending = false;
}

void
gameAnalysisMaybeFlushChainShootPlanFollowupLostKickable(
    const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return;
    }
    if ( ! s_has_pending || s_pending.unum != wm.self().unum() )
    {
        return;
    }
    if ( wm.time().cycle() <= s_pending.plan_cycle )
    {
        return;
    }
    if ( wm.self().isKickable() )
    {
        return;
    }

    log_followup_event( wm, s_pending, "", "", false );
    s_has_pending = false;
}

void
gameAnalysisRecordChainShootPlan(
    const rcsc::WorldModel & wm,
    const ActionChainGraph & graph,
    const char * selected_chain_sequence,
    double best_chain_with_shoot_score,
    double best_overall_chain_score,
    int goal_terminal_rescore_applied,
    int shoot_generator_courses )
{
    if ( ! analysis_ready( wm ) )
    {
        return;
    }
    if ( ! selected_chain_sequence
         || ! sequence_contains_shoot( selected_chain_sequence ) )
    {
        return;
    }

    reset_cycle_flags( wm );

    ChainShootPlanPending plan;
    plan.plan_cycle = wm.time().cycle();
    plan.unum = wm.self().unum();
    copy_str( plan.sequence, sizeof( plan.sequence ), selected_chain_sequence );
    plan.self_dist_to_goal = gameAnalysisDistToGoal( wm, wm.self().pos() );
    plan.best_chain_with_shoot_score = best_chain_with_shoot_score;
    plan.best_overall_chain_score = best_overall_chain_score;
    plan.goal_terminal_rescore_applied = goal_terminal_rescore_applied;
    plan.shoot_generator_courses = shoot_generator_courses;
    plan.plan_self_pos = wm.self().pos();
    plan.plan_ball_pos = wm.ball().pos();

    const std::vector< ActionStatePair > & chain = graph.getAllChain();
    if ( ! chain.empty() )
    {
        copy_str( plan.first_action_type, sizeof( plan.first_action_type ),
                  category_string( chain.front().action().category() ) );
        plan.first_action_target = chain.front().action().targetPoint();
    }
    if ( chain.size() >= 2 )
    {
        copy_str( plan.second_action_type, sizeof( plan.second_action_type ),
                  category_string( chain[1].action().category() ) );
        plan.second_action_target = chain[1].action().targetPoint();
    }
    else
    {
        copy_str( plan.second_action_type, sizeof( plan.second_action_type ), "shoot" );
    }

    int spend_steps = 1;
    if ( ! chain.empty() )
    {
        spend_steps = static_cast< int >( chain.back().state().spendTime() / 10 );
        if ( spend_steps < 1 )
        {
            spend_steps = 1;
        }
    }
    plan.expected_shoot_cycle = plan.plan_cycle + spend_steps;

    plan.do_shoot_invoked = s_cycle_do_shoot_invoked;
    plan.do_shoot_success = s_cycle_do_shoot_success;
    plan.smart_shoot_valid = s_cycle_smart_shoot_valid;
    plan.smart_shoot_courses = s_cycle_smart_shoot_courses;

    s_pending = plan;
    s_has_pending = true;
    log_plan_event( wm, plan );
}

void
gameAnalysisMarkChainPlanCycleExecution( const rcsc::WorldModel & wm,
                                         const char * executed_action_type )
{
    if ( ! s_has_pending || s_pending.unum != wm.self().unum() )
    {
        return;
    }
    if ( wm.time().cycle() != s_pending.plan_cycle )
    {
        return;
    }
    if ( executed_action_type )
    {
        copy_str( s_pending.executed_first_action,
                  sizeof( s_pending.executed_first_action ),
                  executed_action_type );
    }
    s_pending.execution_recorded = true;
    s_pending.do_shoot_invoked = s_cycle_do_shoot_invoked;
    s_pending.do_shoot_success = s_cycle_do_shoot_success;
}

void
gameAnalysisMarkChainPlanDoShootInvoked( const rcsc::WorldModel & wm )
{
    if ( ! analysis_ready( wm ) )
    {
        return;
    }
    reset_cycle_flags( wm );
    s_cycle_do_shoot_invoked = true;
    if ( s_has_pending && s_pending.unum == wm.self().unum()
         && wm.time().cycle() == s_pending.plan_cycle )
    {
        s_pending.do_shoot_invoked = true;
    }
}

void
gameAnalysisMarkChainPlanDoShootSuccess( const rcsc::WorldModel & wm )
{
    if ( ! analysis_ready( wm ) )
    {
        return;
    }
    reset_cycle_flags( wm );
    s_cycle_do_shoot_success = true;
    if ( s_has_pending && s_pending.unum == wm.self().unum()
         && wm.time().cycle() == s_pending.plan_cycle )
    {
        s_pending.do_shoot_success = true;
    }
}

void
gameAnalysisMarkChainPlanSmartShoot( const rcsc::WorldModel & wm,
                                     bool valid,
                                     int courses_pushed )
{
    if ( ! analysis_ready( wm ) )
    {
        return;
    }
    reset_cycle_flags( wm );
    s_cycle_smart_shoot_valid = valid;
    s_cycle_smart_shoot_courses = courses_pushed;
    if ( s_has_pending && s_pending.unum == wm.self().unum()
         && wm.time().cycle() == s_pending.plan_cycle )
    {
        s_pending.smart_shoot_valid = valid;
        s_pending.smart_shoot_courses = courses_pushed;
    }
}
