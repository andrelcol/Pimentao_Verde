#ifndef GAME_ANALYSIS_PRE_TRAP_PASS_TO_9_DECISION_AUDIT_H
#define GAME_ANALYSIS_PRE_TRAP_PASS_TO_9_DECISION_AUDIT_H

#include "../chain_action/action_chain_graph.h"

#include <rcsc/player/world_model.h>

void
gameAnalysisRegisterPreTrapPassTo9DecisionAudit( const rcsc::WorldModel & wm,
                                                 const char * selected_action,
                                                 const ActionChainGraph & graph );

void
gameAnalysisProcessPreTrapPassTo9DecisionAuditFollowup( const rcsc::WorldModel & wm );

#endif
