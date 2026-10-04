#ifndef GAME_ANALYSIS_GOAL_TERMINAL_RESCORE_H
#define GAME_ANALYSIS_GOAL_TERMINAL_RESCORE_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

void
gameAnalysisResetGoalTerminalRescoreCycle( const rcsc::WorldModel & wm );

void
gameAnalysisRecordGoalTerminalRescore( const rcsc::WorldModel & wm,
                                       const rcsc::Vector2D & ball_pos,
                                       double score_before,
                                       double score_after,
                                       double open_angle );

int
gameAnalysisGoalTerminalRescoreAppliedCount( const rcsc::WorldModel & wm );

bool
gameAnalysisGoalTerminalRescoreLastApplied(
    const rcsc::WorldModel & wm,
    rcsc::Vector2D * ball_pos,
    double * score_before,
    double * score_after,
    double * open_angle );

#endif
