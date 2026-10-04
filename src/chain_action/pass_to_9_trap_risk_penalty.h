#ifndef PASS_TO_9_TRAP_RISK_PENALTY_H
#define PASS_TO_9_TRAP_RISK_PENALTY_H

#include "action_chain_graph.h"

#include <rcsc/player/world_model.h>

class ChainActionSetting;

bool
applyPassTo9TrapRiskPenalty( const rcsc::WorldModel & wm,
                             std::vector< ActionStatePair > & chain,
                             const std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
                             const ChainActionSetting * setting,
                             double * selected_score );

#endif
