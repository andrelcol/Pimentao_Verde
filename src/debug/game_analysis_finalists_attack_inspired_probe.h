#ifndef GAME_ANALYSIS_FINALISTS_ATTACK_INSPIRED_PROBE_H
#define GAME_ANALYSIS_FINALISTS_ATTACK_INSPIRED_PROBE_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

// Log-only. When LogFinalistsAttackInspiredProbe=false: no events, no side effects.
void
gameAnalysisLogFinalistsAttackInspiredProbe(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph );

#endif
