#ifndef GAME_ANALYSIS_PASS_RECEIVER_H
#define GAME_ANALYSIS_PASS_RECEIVER_H

#include <rcsc/geom/vector_2d.h>

namespace rcsc {
class WorldModel;
}

struct GameAnalysisPassReceiverInfo {
    double receiver_dist_to_goal = -1.0;
    double receiver_nearest_opp_dist = -1.0;
};

void
gameAnalysisFillPassReceiver( const rcsc::WorldModel & wm,
                              const int receiver_unum,
                              const rcsc::Vector2D & receive_point,
                              GameAnalysisPassReceiverInfo & rec );

#endif
