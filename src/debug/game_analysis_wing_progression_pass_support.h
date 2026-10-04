#ifndef GAME_ANALYSIS_WING_PROGRESSION_PASS_SUPPORT_H
#define GAME_ANALYSIS_WING_PROGRESSION_PASS_SUPPORT_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogWingProgressionPassSupport( const rcsc::WorldModel & wm,
                                           const char * selected_action,
                                           const ActionChainGraph & graph );

#endif
