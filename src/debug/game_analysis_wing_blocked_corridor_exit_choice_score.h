#ifndef GAME_ANALYSIS_WING_BLOCKED_CORRIDOR_EXIT_CHOICE_SCORE_H
#define GAME_ANALYSIS_WING_BLOCKED_CORRIDOR_EXIT_CHOICE_SCORE_H

#include "../chain_action/action_chain_graph.h"

#include <rcsc/player/world_model.h>

void
gameAnalysisRegisterWingBlockedCorridorExitChoiceScore( const rcsc::WorldModel & wm,
                                                        const char * selected_action,
                                                        const ActionChainGraph & graph );

void
gameAnalysisProcessWingBlockedCorridorExitChoiceScoreFollowup( const rcsc::WorldModel & wm );

#endif
