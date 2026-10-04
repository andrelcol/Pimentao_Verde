#ifndef BLOCKED_WING_INSIDE_DRIBBLE_PREFERENCE_H
#define BLOCKED_WING_INSIDE_DRIBBLE_PREFERENCE_H

#include "action_chain_graph.h"

#include <rcsc/player/player_agent.h>

bool
tryBlockedWingInsideDribblePreference( rcsc::PlayerAgent * agent,
                                       const ActionChainGraph & graph,
                                       int possession_id,
                                       rcsc::Vector2D * executed_target = 0 );

void
updateBlockedWingInsidePreferenceFollowup( const rcsc::WorldModel & wm );

#endif
