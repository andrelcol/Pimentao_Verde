#ifndef P9_EXPLICIT_WING_CUT_IN_CANDIDATES_H
#define P9_EXPLICIT_WING_CUT_IN_CANDIDATES_H

#include "action_state_pair.h"
#include "predict_state.h"

#include <rcsc/player/world_model.h>

#include <vector>

class ChainActionSetting;
class ActionChainGraph;

extern const char P9_EXPLICIT_WING_CUT_IN_DESC[];

void
appendP9ExplicitWingCutInCandidates( const rcsc::WorldModel & wm,
                                     const PredictState & state,
                                     std::vector< ActionStatePair > & candidates,
                                     const std::vector< ActionStatePair > & path,
                                     const ChainActionSetting * setting );

void
gameAnalysisLogP9ExplicitWingCutInFromGraph( const rcsc::WorldModel & wm,
                                             const ActionChainGraph & graph );

void
gameAnalysisProcessP9ExplicitWingCutInFollowup( const rcsc::WorldModel & wm );

#endif
