#ifndef GAME_ANALYSIS_WING_DRIBBLE_VS_SUPPORT_PASS_SCORE_H
#define GAME_ANALYSIS_WING_DRIBBLE_VS_SUPPORT_PASS_SCORE_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogWingDribbleVsSupportPassScore( const rcsc::WorldModel & wm,
                                              const char * selected_action,
                                              const ActionChainGraph & graph );

#endif
