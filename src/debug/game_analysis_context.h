#ifndef GAME_ANALYSIS_CONTEXT_H
#define GAME_ANALYSIS_CONTEXT_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/types.h>

#include <string>

namespace rcsc {
class GameMode;
class WorldModel;
}

enum class GameAnalysisFieldZone {
    defensive_third,
    middle_third,
    attacking_third
};

std::string
gameAnalysisPlayModeString( const rcsc::GameMode & mode );

GameAnalysisFieldZone
gameAnalysisFieldZone( const rcsc::WorldModel & wm );

void
gameAnalysisScores( const rcsc::WorldModel & wm,
                    int & our_score,
                    int & their_score );

std::string
gameAnalysisFieldZoneString( GameAnalysisFieldZone zone );

bool
gameAnalysisPositionValid( const rcsc::Vector2D & pos );

bool
gameAnalysisIsFinalThird( const rcsc::WorldModel & wm );

// Player WorldModel uses team-centric coordinates (both sides attack +X).
const char *
gameAnalysisWorldModelFrame();

double
gameAnalysisDistToGoal( const rcsc::WorldModel & wm,
                        const rcsc::Vector2D & pos );

const char *
gameAnalysisAttackLane( double y );

const char *
gameAnalysisAttackLaneFromPos( const rcsc::Vector2D & pos );

void
gameAnalysisResetMovementTrace( const rcsc::WorldModel & wm );

void
gameAnalysisNoteMovementDecision( const rcsc::WorldModel & wm,
                                  const char * module,
                                  const rcsc::Vector2D & target,
                                  const char * reason );

void
gameAnalysisActivateSupportAssignmentTrace( const rcsc::WorldModel & wm,
                                            const rcsc::Vector2D & assigned_target,
                                            const char * support_slot,
                                            int carrier_unum,
                                            const rcsc::Vector2D & carrier_pos,
                                            const char * support_version,
                                            int hold_cycles );

void
gameAnalysisUpdateSupportAssignmentTrace( const rcsc::WorldModel & wm,
                                          bool assignment_active,
                                          bool assignment_released,
                                          const char * release_reason,
                                          int hold_cycle_index,
                                          int hold_cycles,
                                          bool overrode_unmark,
                                          bool overrode_scape,
                                          bool target_too_far,
                                          bool target_still_safe,
                                          bool target_still_onside );

void
gameAnalysisFinalizeSupportAssignmentTrace( const rcsc::WorldModel & wm );

#endif
