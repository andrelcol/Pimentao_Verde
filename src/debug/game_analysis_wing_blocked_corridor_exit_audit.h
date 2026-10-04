#ifndef GAME_ANALYSIS_WING_BLOCKED_CORRIDOR_EXIT_AUDIT_H
#define GAME_ANALYSIS_WING_BLOCKED_CORRIDOR_EXIT_AUDIT_H

#include "../chain_action/action_chain_graph.h"

#include <rcsc/player/world_model.h>

void
gameAnalysisRegisterWingBlockedCorridorExitAudit( const rcsc::WorldModel & wm,
                                                  const char * selected_action,
                                                  const ActionChainGraph & graph );

void
gameAnalysisProcessWingBlockedCorridorExitFollowup( const rcsc::WorldModel & wm );

#endif
