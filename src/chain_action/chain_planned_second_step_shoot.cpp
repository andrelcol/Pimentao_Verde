#include "chain_planned_second_step_shoot.h"

#include "../debug/game_analysis_chain_planned_second_step_shoot_log.h"
#include "../debug/game_analysis_context.h"
#include "../debug/game_analysis_shoot_log.h"
#include "../setting.h"
#include "action_chain_graph.h"
#include "action_state_pair.h"
#include "bhv_smart_shoot.h"
#include "cooperative_action.h"
#include "shoot_generator.h"
#include "smart_shoot_evaluator.h"

#include <rcsc/common/server_param.h>
#include <rcsc/game_mode.h>
#include <rcsc/player/player_agent.h>
#include <rcsc/player/world_model.h>

#include <cmath>
#include <cstring>

namespace {

struct PendingPlan {
    int plan_cycle = -1;
    int unum = -1;
    char sequence[64];
    char first_action_type[24];
    char second_action_type[24];
    rcsc::Vector2D first_action_target;
    rcsc::Vector2D shoot_target;
    double best_chain_with_shoot_score = -1.0e10;
    double plan_self_dist_to_goal = -1.0;
    int courses_zero_count = 0;
    rcsc::Vector2D plan_self_pos;
    rcsc::Vector2D plan_ball_pos;
};

PendingPlan s_pending;
bool s_has_pending = false;

const ChainActionSetting *
chain_setting()
{
    const Setting * setting = Setting::i();
    if ( ! setting )
    {
        return 0;
    }
    return setting->mChainAction;
}

bool
feature_enabled()
{
    const ChainActionSetting * cs = chain_setting();
    return cs && cs->mUseChainPlannedSecondStepShoot;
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
sequence_ends_with_shoot( const char * sequence )
{
    if ( ! sequence || sequence[0] == '\0' )
    {
        return false;
    }
    const char * pos = std::strstr( sequence, "shoot" );
    if ( ! pos )
    {
        return false;
    }
    pos += 5;
    while ( *pos == '-' || *pos == '>' )
    {
        ++pos;
    }
    return *pos == '\0';
}

void
release_plan( const rcsc::WorldModel & wm,
              const char * reason,
              const char * phase = "plan_released" )
{
    if ( ! s_has_pending )
    {
        return;
    }

    const int wait_cycles = wm.time().cycle() - s_pending.plan_cycle;
    const ChainActionSetting * cs = chain_setting();
    const double current_dist = gameAnalysisDistToGoal( wm, wm.self().pos() );
    const double dist_delta = current_dist - s_pending.plan_self_dist_to_goal;
    ChainPlannedSecondStepShootLog::logEvent(
        wm,
        phase,
        reason,
        s_pending.plan_cycle,
        wait_cycles,
        s_pending.sequence,
        s_pending.first_action_type,
        s_pending.second_action_type,
        wm.self().isKickable(),
        current_dist,
        ShootGenerator::instance().diagCoursesPushed(),
        false,
        "",
        "",
        "",
        false,
        false,
        "",
        s_pending.courses_zero_count,
        false,
        ( reason && std::strcmp( reason, "courses_zero_limit" ) == 0 ),
        ( cs ? cs->mChainPlannedShootMaxCoursesZeroCycles : 0 ),
        ( cs ? cs->mChainPlannedShootMaxWaitCycles : 0 ),
        wait_cycles,
        dist_delta,
        true,
        false );

    s_has_pending = false;
}

bool
is_play_on( const rcsc::WorldModel & wm )
{
    return wm.gameMode().type() == rcsc::GameMode::PlayOn;
}

bool
evaluate_shoot_readiness( const rcsc::WorldModel & wm,
                          SmartShootSelection & selection,
                          const char ** invalid_reason )
{
    selection = SmartShootEvaluator::selectBest( wm, 0.0 );
    if ( selection.valid )
    {
        *invalid_reason = "";
        return true;
    }
    if ( ShootGenerator::instance().courses( wm, 0.0 ).empty() )
    {
        *invalid_reason = "empty_container";
    }
    else
    {
        *invalid_reason = "invalid_selection";
    }
    return false;
}

bool
try_shoot_thresholds( rcsc::PlayerAgent * agent,
                       const rcsc::WorldModel & wm,
                       bool & do_shoot_success )
{
    static const double thresholds[] = { 0.7, 0.4, 0.2, 0.0 };
    GameAnalysisShootLog::logDoShootInvoked( wm );
    for ( std::size_t i = 0; i < sizeof( thresholds ) / sizeof( thresholds[0] ); ++i )
    {
        const double threshold = thresholds[i];
        const bool executed = Bhv_SmartShoot( threshold ).execute( agent );
        GameAnalysisShootLog::logDoShootThresholdTry( wm, threshold, executed );
        if ( executed )
        {
            GameAnalysisShootLog::logDoShootSuccess( wm, threshold );
            do_shoot_success = true;
            return true;
        }
    }
    GameAnalysisShootLog::logDoShootAllFailed( wm );
    do_shoot_success = false;
    return false;
}

} // namespace

void
ChainPlannedSecondStepShoot::onChainFinalized(
    const rcsc::WorldModel & wm,
    const ActionChainGraph & graph,
    const char * selected_chain_sequence,
    const bool best_chain_contains_shoot,
    const double best_chain_with_shoot_score )
{
    if ( ! feature_enabled() || ! wm.self().isKickable() )
    {
        return;
    }

    const ChainActionSetting * cs = chain_setting();
    if ( s_has_pending
         && s_pending.unum == wm.self().unum()
         && wm.time().cycle() > s_pending.plan_cycle
         && cs
         && ( wm.time().cycle() - s_pending.plan_cycle )
                <= cs->mChainPlannedShootMaxWaitCycles )
    {
        return;
    }

    const std::vector< ActionStatePair > & chain = graph.getAllChain();
    if ( chain.size() < 2
         || chain[1].action().category() != CooperativeAction::Shoot
         || ! best_chain_contains_shoot
         || ! selected_chain_sequence
         || ! sequence_ends_with_shoot( selected_chain_sequence ) )
    {
        return;
    }

    if ( chain.front().action().category() == CooperativeAction::Shoot )
    {
        return;
    }

    if ( s_has_pending && s_pending.unum == wm.self().unum() )
    {
        release_plan( wm, "superseded_by_new_plan" );
    }

    s_pending = PendingPlan();
    s_pending.plan_cycle = wm.time().cycle();
    s_pending.unum = wm.self().unum();
    copy_str( s_pending.sequence, sizeof( s_pending.sequence ), selected_chain_sequence );
    copy_str( s_pending.first_action_type, sizeof( s_pending.first_action_type ),
              category_string( chain.front().action().category() ) );
    copy_str( s_pending.second_action_type, sizeof( s_pending.second_action_type ),
              category_string( chain[1].action().category() ) );
    s_pending.first_action_target = chain.front().action().targetPoint();
    s_pending.shoot_target = chain[1].action().targetPoint();
    s_pending.best_chain_with_shoot_score = best_chain_with_shoot_score;
    s_pending.plan_self_dist_to_goal
        = gameAnalysisDistToGoal( wm, wm.self().pos() );
    s_pending.plan_self_pos = wm.self().pos();
    s_pending.plan_ball_pos = wm.ball().pos();
    s_pending.courses_zero_count = 0;
    s_has_pending = true;

    ChainPlannedSecondStepShootLog::logEvent(
        wm,
        "plan_created",
        "",
        s_pending.plan_cycle,
        0,
        s_pending.sequence,
        s_pending.first_action_type,
        s_pending.second_action_type,
        wm.self().isKickable(),
        s_pending.plan_self_dist_to_goal,
        ShootGenerator::instance().diagCoursesPushed(),
        false,
        "",
        "",
        "",
        false,
        false,
        "",
        0,
        false,
        false,
        cs->mChainPlannedShootMaxCoursesZeroCycles,
        cs->mChainPlannedShootMaxWaitCycles,
        0,
        0.0,
        true,
        false );
}

void
ChainPlannedSecondStepShoot::onNonKickableCycle( const rcsc::WorldModel & wm )
{
    if ( ! feature_enabled() || ! s_has_pending || s_pending.unum != wm.self().unum() )
    {
        return;
    }
    if ( wm.time().cycle() <= s_pending.plan_cycle )
    {
        return;
    }

    const ChainActionSetting * cs = chain_setting();
    if ( cs && cs->mChainPlannedShootReleaseIfLostKickable
         && ! wm.self().isKickable() )
    {
        release_plan( wm, "lost_kickable" );
    }
}

bool
ChainPlannedSecondStepShoot::tryExecuteBeforeChain( rcsc::PlayerAgent * agent )
{
    if ( ! agent || ! feature_enabled() || ! s_has_pending )
    {
        return false;
    }

    const rcsc::WorldModel & wm = agent->world();
    const ChainActionSetting * cs = chain_setting();
    if ( ! cs || s_pending.unum != wm.self().unum() )
    {
        return false;
    }

    const int wait_cycles = wm.time().cycle() - s_pending.plan_cycle;
    if ( wait_cycles <= 0 )
    {
        return false;
    }

    const double current_dist
        = gameAnalysisDistToGoal( wm, wm.self().pos() );
    const double dist_delta = current_dist - s_pending.plan_self_dist_to_goal;

    SmartShootSelection selection;
    const char * smart_invalid = "";
    const bool smart_valid = evaluate_shoot_readiness( wm, selection, &smart_invalid );
    const ShootGenerator::Container & shoot_courses
        = ShootGenerator::instance().courses( wm, 0.0 );
    const int courses_pushed = static_cast< int >( shoot_courses.size() );
    auto log_active = [&]( const char * release_reason,
                           bool smart_valid,
                           const char * smart_invalid ) {
        ChainPlannedSecondStepShootLog::logEvent(
            wm,
            release_reason ? "plan_released" : "plan_active",
            release_reason ? release_reason : "",
            s_pending.plan_cycle,
            wait_cycles,
            s_pending.sequence,
            s_pending.first_action_type,
            s_pending.second_action_type,
            wm.self().isKickable(),
            current_dist,
            courses_pushed,
            smart_valid,
            smart_invalid ? smart_invalid : "",
            "",
            "",
            false,
            false,
            "",
            s_pending.courses_zero_count,
            false,
            ( release_reason && std::strcmp( release_reason, "courses_zero_limit" ) == 0 ),
            cs->mChainPlannedShootMaxCoursesZeroCycles,
            cs->mChainPlannedShootMaxWaitCycles,
            wait_cycles,
            dist_delta,
            true,
            release_reason == 0 );
    };

    if ( cs->mChainPlannedShootReleaseIfPlayModeNotPlayOn && ! is_play_on( wm ) )
    {
        release_plan( wm, "play_mode_not_play_on" );
        return false;
    }

    if ( wait_cycles > cs->mChainPlannedShootMaxWaitCycles )
    {
        release_plan( wm, "max_wait_cycles" );
        return false;
    }

    if ( cs->mChainPlannedShootReleaseIfLostKickable
         && cs->mChainPlannedShootRequireKickable
         && ! wm.self().isKickable() )
    {
        release_plan( wm, "lost_kickable" );
        return false;
    }

    if ( current_dist > s_pending.plan_self_dist_to_goal + cs->mChainPlannedShootReleaseIfDistIncreasesBy )
    {
        release_plan( wm, "dist_to_goal_increased" );
        return false;
    }

    if ( cs->mChainPlannedShootRequireCoursesPushed && courses_pushed <= 0 )
    {
        ++s_pending.courses_zero_count;
        const bool keep_alive
            = cs->mChainPlannedShootKeepAliveOnCoursesZero
              && ! cs->mChainPlannedShootReleaseOnCoursesZero
              && s_pending.courses_zero_count <= cs->mChainPlannedShootMaxCoursesZeroCycles;
        if ( keep_alive )
        {
            ChainPlannedSecondStepShootLog::logEvent(
                wm,
                "plan_active",
                "",
                s_pending.plan_cycle,
                wait_cycles,
                s_pending.sequence,
                s_pending.first_action_type,
                s_pending.second_action_type,
                wm.self().isKickable(),
                current_dist,
                courses_pushed,
                smart_valid,
                smart_invalid,
                "",
                "deferred_courses_zero",
                false,
                false,
                "",
                s_pending.courses_zero_count,
                true,
                false,
                cs->mChainPlannedShootMaxCoursesZeroCycles,
                cs->mChainPlannedShootMaxWaitCycles,
                wait_cycles,
                dist_delta,
                true,
                true );
            return false;
        }

        if ( s_pending.courses_zero_count > cs->mChainPlannedShootMaxCoursesZeroCycles )
        {
            log_active( "courses_zero_limit", smart_valid, smart_invalid );
            release_plan( wm, "courses_zero_limit" );
            return false;
        }
        log_active( "courses_pushed_zero", smart_valid, smart_invalid );
        release_plan( wm, "courses_pushed_zero" );
        return false;
    }
    else
    {
        s_pending.courses_zero_count = 0;
    }

    if ( cs->mChainPlannedShootRequireSmartShootValid && ! smart_valid )
    {
        log_active( "smart_shoot_invalid", false, smart_invalid );
        release_plan( wm, "smart_shoot_invalid" );
        return false;
    }

    if ( cs->mChainPlannedShootRequireKickable && ! wm.self().isKickable() )
    {
        release_plan( wm, "not_kickable" );
        return false;
    }

    ChainPlannedSecondStepShootLog::logEvent(
        wm,
        "plan_active",
        "",
        s_pending.plan_cycle,
        wait_cycles,
        s_pending.sequence,
        s_pending.first_action_type,
        s_pending.second_action_type,
        wm.self().isKickable(),
        current_dist,
        courses_pushed,
        smart_valid,
        smart_invalid,
        "",
        "attempting",
        false,
        false,
        "",
        s_pending.courses_zero_count,
        false,
        false,
        cs->mChainPlannedShootMaxCoursesZeroCycles,
        cs->mChainPlannedShootMaxWaitCycles,
        wait_cycles,
        dist_delta,
        true,
        false );

    bool do_shoot_success = false;
    const bool shot = try_shoot_thresholds( agent, wm, do_shoot_success );

    ChainPlannedSecondStepShootLog::logEvent(
        wm,
        shot ? "shoot_success" : "shoot_attempted",
        "",
        s_pending.plan_cycle,
        wait_cycles,
        s_pending.sequence,
        s_pending.first_action_type,
        s_pending.second_action_type,
        wm.self().isKickable(),
        current_dist,
        courses_pushed,
        smart_valid,
        smart_invalid,
        shot ? "strict_or_smart_success" : "all_thresholds_failed",
        shot ? "success" : "failed",
        true,
        do_shoot_success,
        "",
        s_pending.courses_zero_count,
        false,
        false,
        cs->mChainPlannedShootMaxCoursesZeroCycles,
        cs->mChainPlannedShootMaxWaitCycles,
        wait_cycles,
        dist_delta,
        true,
        false );

    release_plan( wm, shot ? "shoot_executed" : "shoot_attempt_failed" );
    return shot;
}
