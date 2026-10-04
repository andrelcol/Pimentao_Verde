#ifndef GAME_ANALYSIS_P9_PASS_VS_DRIBBLE_PARETO_SHADOW_H
#define GAME_ANALYSIS_P9_PASS_VS_DRIBBLE_PARETO_SHADOW_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

// Shadow-only. When LogP9PassVsDribbleParetoShadow=false: no events, no eval, no mutation.
// Never replaces action. PARETO_APPLIED always 0.
void
gameAnalysisLogP9PassVsDribbleParetoShadow(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph );

#endif
