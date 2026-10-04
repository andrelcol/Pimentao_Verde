#ifndef P9_U10_WING_ESCAPE_PREFERENCE_H
#define P9_U10_WING_ESCAPE_PREFERENCE_H

#include "action_chain_graph.h"

#include <rcsc/player/world_model.h>

class OffensiveMoveSetting;

bool
applyP9U10WingEscapePreference( const rcsc::WorldModel & wm,
                                std::vector< ActionStatePair > & chain,
                                std::vector< ActionChainFirstStepCandidate > & first_step_candidates,
                                const OffensiveMoveSetting * setting,
                                double * selected_score,
                                const char ** final_choice_reason );

#endif
