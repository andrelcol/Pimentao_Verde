#ifndef GAME_ANALYSIS_WING_SUPPORT_PASS_RESCORE_DRYRUN_H
#define GAME_ANALYSIS_WING_SUPPORT_PASS_RESCORE_DRYRUN_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogWingSupportPassRescoreDryRun( const rcsc::WorldModel & wm,
                                             const char * selected_action,
                                             const ActionChainGraph & graph );

#endif
