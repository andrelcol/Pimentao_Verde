#ifndef GAME_ANALYSIS_BLOCKED_WING_INSIDE_DRIBBLE_SAFETY_AUDIT_H
#define GAME_ANALYSIS_BLOCKED_WING_INSIDE_DRIBBLE_SAFETY_AUDIT_H

#include "../chain_action/action_chain_graph.h"

#include <rcsc/player/world_model.h>

void
gameAnalysisRegisterBlockedWingInsideDribbleSafetyAudit( const rcsc::WorldModel & wm,
                                                         const char * selected_action,
                                                         const ActionChainGraph & graph );

void
gameAnalysisProcessBlockedWingInsideDribbleSafetyAuditFollowup( const rcsc::WorldModel & wm );

#endif
