#ifndef P9_WING_TRAP_DRIBBLE_PENALTY_H
#define P9_WING_TRAP_DRIBBLE_PENALTY_H

#include "action_chain_graph.h"

#include <rcsc/player/world_model.h>

class ChainActionSetting;

bool
applyP9WingTrapDribblePenalty( const rcsc::WorldModel & wm,
                               std::vector< ActionStatePair > & chain,
                               std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
                               const ChainActionSetting * setting,
                               double * selected_score,
                               const char ** final_choice_reason );

#endif
