#ifndef GAME_ANALYSIS_P9_HALF_SPACE_RECEIVE_POCKET_LOG_H
#define GAME_ANALYSIS_P9_HALF_SPACE_RECEIVE_POCKET_LOG_H

class ActionChainGraph;
namespace rcsc {
class WorldModel;
}

void
gameAnalysisLogP9HalfSpaceReceivePocketFollowup( const rcsc::WorldModel & wm,
                                                 const ActionChainGraph & graph );

#endif
