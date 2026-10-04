#ifndef GAME_ANALYSIS_P9_TO_U10_ESCAPE_CHAIN_SCORE_AUDIT_H
#define GAME_ANALYSIS_P9_TO_U10_ESCAPE_CHAIN_SCORE_AUDIT_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogP9ToU10EscapeChainScoreAudit( const rcsc::WorldModel & wm,
                                             const char * selected_action,
                                             const ActionChainGraph & graph );

#endif
