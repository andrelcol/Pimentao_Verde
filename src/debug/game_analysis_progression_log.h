#ifndef GAME_ANALYSIS_PROGRESSION_LOG_H
#define GAME_ANALYSIS_PROGRESSION_LOG_H

namespace rcsc {
class WorldModel;
}

struct GameAnalysisKickDecisionRecord;

void
gameAnalysisProgressionOnCycle( const rcsc::WorldModel & wm );

void
gameAnalysisProgressionOnKickDecision( const rcsc::WorldModel & wm,
                                       const GameAnalysisKickDecisionRecord & rec );

void
gameAnalysisProgressionOnOneVsOneFeint( const rcsc::WorldModel & wm,
                                        const bool considered,
                                        const bool executed );

#endif
