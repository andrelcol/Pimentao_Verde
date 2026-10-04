#ifndef GAME_ANALYSIS_WING_SUPPORT_PASS_TARGET_REJECT_AUDIT_H
#define GAME_ANALYSIS_WING_SUPPORT_PASS_TARGET_REJECT_AUDIT_H

#include "../chain_action/action_chain_graph.h"

#include <rcsc/player/world_model.h>

void
gameAnalysisLogWingSupportPassTargetRejectAudit( const rcsc::WorldModel & wm,
                                                 const ActionChainGraph & graph );

#endif
