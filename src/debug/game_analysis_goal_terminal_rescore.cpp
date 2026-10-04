#include "game_analysis_goal_terminal_rescore.h"

#include "game_analysis_context.h"
#include "../setting.h"

namespace {

int s_cycle = -1;
int s_unum = -1;
int s_applied_count = 0;
bool s_last_applied = false;
rcsc::Vector2D s_last_ball_pos;
double s_last_score_before = 0.0;
double s_last_score_after = 0.0;
double s_last_open_angle = 0.0;

bool
logging_enabled( const rcsc::WorldModel & wm )
{
    const Setting * setting = Setting::i();
    if ( ! setting || ! setting->mGameAnalysis
         || ! setting->mGameAnalysis->mEnableGameAnalysisLog )
    {
        return false;
    }
    if ( ! wm.self().isKickable() )
    {
        return false;
    }
    return true;
}

void
sync_cycle( const rcsc::WorldModel & wm )
{
    if ( s_cycle != wm.time().cycle() || s_unum != wm.self().unum() )
    {
        s_cycle = wm.time().cycle();
        s_unum = wm.self().unum();
        s_applied_count = 0;
        s_last_applied = false;
    }
}

} // namespace

void
gameAnalysisResetGoalTerminalRescoreCycle( const rcsc::WorldModel & wm )
{
    if ( ! logging_enabled( wm ) )
    {
        return;
    }
    sync_cycle( wm );
    s_applied_count = 0;
    s_last_applied = false;
}

void
gameAnalysisRecordGoalTerminalRescore( const rcsc::WorldModel & wm,
                                       const rcsc::Vector2D & ball_pos,
                                       double score_before,
                                       double score_after,
                                       double open_angle )
{
    if ( ! logging_enabled( wm ) )
    {
        return;
    }
    sync_cycle( wm );
    ++s_applied_count;
    s_last_applied = true;
    s_last_ball_pos = ball_pos;
    s_last_score_before = score_before;
    s_last_score_after = score_after;
    s_last_open_angle = open_angle;
}

int
gameAnalysisGoalTerminalRescoreAppliedCount( const rcsc::WorldModel & wm )
{
    if ( ! logging_enabled( wm ) )
    {
        return 0;
    }
    sync_cycle( wm );
    return s_applied_count;
}

bool
gameAnalysisGoalTerminalRescoreLastApplied(
    const rcsc::WorldModel & wm,
    rcsc::Vector2D * ball_pos,
    double * score_before,
    double * score_after,
    double * open_angle )
{
    if ( ! logging_enabled( wm ) || ! s_last_applied )
    {
        return false;
    }
    sync_cycle( wm );
    if ( ball_pos )
    {
        *ball_pos = s_last_ball_pos;
    }
    if ( score_before )
    {
        *score_before = s_last_score_before;
    }
    if ( score_after )
    {
        *score_after = s_last_score_after;
    }
    if ( open_angle )
    {
        *open_angle = s_last_open_angle;
    }
    return true;
}
