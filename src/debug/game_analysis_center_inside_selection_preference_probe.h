#ifndef GAME_ANALYSIS_CENTER_INSIDE_SELECTION_PREFERENCE_PROBE_H
#define GAME_ANALYSIS_CENTER_INSIDE_SELECTION_PREFERENCE_PROBE_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogCenterInsideSelectionPreferenceProbe(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph );

#endif
