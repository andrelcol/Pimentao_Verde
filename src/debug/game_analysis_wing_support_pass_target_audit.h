#ifndef GAME_ANALYSIS_WING_SUPPORT_PASS_TARGET_AUDIT_H
#define GAME_ANALYSIS_WING_SUPPORT_PASS_TARGET_AUDIT_H

namespace rcsc {
class WorldModel;
}

class ActionChainGraph;

void
gameAnalysisLogWingSupportPassTargetAudit( const rcsc::WorldModel & wm,
                                         const ActionChainGraph & graph );

#endif
