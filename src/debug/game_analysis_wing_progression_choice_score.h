#ifndef GAME_ANALYSIS_WING_PROGRESSION_CHOICE_SCORE_H
#define GAME_ANALYSIS_WING_PROGRESSION_CHOICE_SCORE_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogWingProgressionChoiceScore( const rcsc::WorldModel & wm,
                                           const char * selected_action,
                                           const ActionChainGraph & graph );

#endif
