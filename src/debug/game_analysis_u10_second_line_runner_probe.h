#ifndef GAME_ANALYSIS_U10_SECOND_LINE_RUNNER_PROBE_H
#define GAME_ANALYSIS_U10_SECOND_LINE_RUNNER_PROBE_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogU10SecondLineRunnerProbe(
    const rcsc::WorldModel & wm,
    const char * selected_action,
    const ActionChainGraph & graph );

#endif
