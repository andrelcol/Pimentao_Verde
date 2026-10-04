#ifndef GAME_ANALYSIS_BLOCKED_WING_INSIDE_DRIBBLE_SELECTION_TRACE_H
#define GAME_ANALYSIS_BLOCKED_WING_INSIDE_DRIBBLE_SELECTION_TRACE_H

#include "../chain_action/action_chain_graph.h"

#include <rcsc/player/world_model.h>

#include <vector>

class ActionStatePair;

void
gameAnalysisResetBlockedWingInsideDribbleSelectionTrace( const rcsc::WorldModel & wm );

void
gameAnalysisUpdateBlockedWingInsideDribbleSelectionTrace(
    const rcsc::WorldModel & wm,
    const std::vector< ActionStatePair > & candidate_series,
    double final_chain_score,
    bool entered_queue,
    const char * prune_reason );

void
gameAnalysisLogBlockedWingInsideDribbleSelectionTrace( const rcsc::WorldModel & wm,
                                                       const char * selected_action,
                                                       const ActionChainGraph & graph );

bool
gameAnalysisBlockedWingInsideBestChainScore( double * out_score );

#endif
