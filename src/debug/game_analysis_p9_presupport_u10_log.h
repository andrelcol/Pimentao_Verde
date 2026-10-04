#ifndef GAME_ANALYSIS_P9_PRESUPPORT_U10_LOG_H
#define GAME_ANALYSIS_P9_PRESUPPORT_U10_LOG_H

#include "../chain_action/action_chain_graph.h"
#include <rcsc/player/world_model.h>

class ActionChainGraph;

void
gameAnalysisLogP9PreSupportU10ChainFollowup( const rcsc::WorldModel & wm,
                                             const ActionChainGraph & graph );

#endif
