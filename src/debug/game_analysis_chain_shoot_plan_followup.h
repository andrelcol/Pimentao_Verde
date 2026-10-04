#ifndef GAME_ANALYSIS_CHAIN_SHOOT_PLAN_FOLLOWUP_H
#define GAME_ANALYSIS_CHAIN_SHOOT_PLAN_FOLLOWUP_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

class ActionChainGraph;

void
gameAnalysisProcessChainShootPlanFollowup(
    const rcsc::WorldModel & wm,
    const char * current_chain_sequence,
    const char * current_selected_action,
    bool current_has_shoot_chain );

void
gameAnalysisMaybeFlushChainShootPlanFollowupLostKickable(
    const rcsc::WorldModel & wm );

void
gameAnalysisRecordChainShootPlan(
    const rcsc::WorldModel & wm,
    const ActionChainGraph & graph,
    const char * selected_chain_sequence,
    double best_chain_with_shoot_score,
    double best_overall_chain_score,
    int goal_terminal_rescore_applied,
    int shoot_generator_courses );

void
gameAnalysisMarkChainPlanCycleExecution( const rcsc::WorldModel & wm,
                                         const char * executed_action_type );

void
gameAnalysisMarkChainPlanDoShootInvoked( const rcsc::WorldModel & wm );

void
gameAnalysisMarkChainPlanDoShootSuccess( const rcsc::WorldModel & wm );

void
gameAnalysisMarkChainPlanSmartShoot( const rcsc::WorldModel & wm,
                                     bool valid,
                                     int courses_pushed );

#endif
