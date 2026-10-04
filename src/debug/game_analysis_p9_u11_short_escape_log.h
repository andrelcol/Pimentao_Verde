#ifndef GAME_ANALYSIS_P9_U11_SHORT_ESCAPE_LOG_H
#define GAME_ANALYSIS_P9_U11_SHORT_ESCAPE_LOG_H

class ActionChainGraph;
namespace rcsc {
class WorldModel;
}

void
gameAnalysisLogP9U11ShortEscapeChainFollowup( const rcsc::WorldModel & wm,
                                              const ActionChainGraph & graph );

#endif
