// -*-c++-*-
/*!
  \file v222_possession_trial.h
  \brief Possession-randomized V2.2.2 trial ledger + state machine (protocol V1).
*/
#ifndef V222_POSSESSION_TRIAL_H
#define V222_POSSESSION_TRIAL_H

#include <rcsc/geom/vector_2d.h>
#include <rcsc/player/world_model.h>

#include <string>

namespace V222PossessionTrial {

enum class State
{
    Idle = 0,
    P9PossessionArmed,
    TrialEnrolled,
    OutcomeWindow,
    Washout,
    ReadyForNextPossession
};

struct EnrollResult
{
    bool enrolled = false;
    bool already_enrolled_same_possession = false;
    bool failed_closed = false;
    const char * fail_reason = "";
    int trial_index = -1;
    std::string assigned_arm; // TREATMENT_APPLY | CONTROL_SHADOW
    std::string trial_id;
    std::string possession_id;
};

bool trialEnabled();
bool loggingEnabled();
bool configOkOrFailClosed( std::string & reason );

// Per-cycle update of possession / washout / censor. Call before eligibility.
void onCycle( const rcsc::WorldModel & wm,
              bool play_on,
              double ball_dist_to_p9,
              bool ball_nearer_opponent,
              int carrier_unum,
              bool half_boundary,
              bool time_over,
              bool referee_restart );

bool canEnroll();
State state();
const std::string & possessionId();

// Ledger enroll MUST succeed (fsync) before TREATMENT apply.
EnrollResult tryEnroll( const rcsc::WorldModel & wm,
                        int runner_unum,
                        const rcsc::Vector2D & target );

void markActualAction( const char * actual_action,
                       const char * compliance,
                       const char * noncompliance_reason );

void maybeCompleteIfWindowClosed( const rcsc::WorldModel & wm );

void logTrialEvent( const rcsc::WorldModel & wm,
                    const char * event_type,
                    const EnrollResult * enroll,
                    bool assignment_created,
                    bool behavior_applied );

} // namespace V222PossessionTrial

#endif
