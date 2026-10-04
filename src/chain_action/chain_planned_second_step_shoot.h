#ifndef CHAIN_PLANNED_SECOND_STEP_SHOOT_H
#define CHAIN_PLANNED_SECOND_STEP_SHOOT_H

#include <rcsc/player/player_agent.h>

class ActionChainGraph;

class ChainPlannedSecondStepShoot {
public:
    static void
    onChainFinalized( const rcsc::WorldModel & wm,
                      const ActionChainGraph & graph,
                      const char * selected_chain_sequence,
                      bool best_chain_contains_shoot,
                      double best_chain_with_shoot_score );

    static void
    onNonKickableCycle( const rcsc::WorldModel & wm );

    static bool
    tryExecuteBeforeChain( rcsc::PlayerAgent * agent );
};

#endif
