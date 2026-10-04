#ifndef GAME_ANALYSIS_P9_U10_PASS_EXECUTION_AUDIT_H
#define GAME_ANALYSIS_P9_U10_PASS_EXECUTION_AUDIT_H

class ActionChainGraph;
class CooperativeAction;

namespace rcsc {
class PlayerAgent;
}

struct P9U10PassExecutionAuditKickResult {
    const char * executor_path = "";
    const char * smart_kick_path = "";
    int smart_kick_max_steps = 0;
    bool smart_kick_success = false;
    bool smart_kick_hold_fallback = false;
    bool used_setplay_retry = false;
};

void
gameAnalysisLogP9U10PassExecutionAudit( rcsc::PlayerAgent * agent,
                                          const CooperativeAction & pass,
                                          const ActionChainGraph & graph,
                                          const P9U10PassExecutionAuditKickResult & kick_result );

void
gameAnalysisLogP9U10PassExecutionAuditDeferred( rcsc::PlayerAgent * agent,
                                                const CooperativeAction & pass,
                                                const ActionChainGraph & graph,
                                                const char * defer_reason );

#endif
