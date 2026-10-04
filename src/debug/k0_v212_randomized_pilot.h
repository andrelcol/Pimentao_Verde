// -*-c++-*-
/*!
  \file k0_v212_randomized_pilot.h
  \brief Stratified randomized pilot enrollment for K0 V2.1.2 (non-confirmatory).
*/
#ifndef K0_V212_RANDOMIZED_PILOT_H
#define K0_V212_RANDOMIZED_PILOT_H

#include <rcsc/player/player_agent.h>

#include <string>

namespace K0V212RandomizedPilot {

struct EnrollResult
{
    bool enrolled = false;
    bool already_enrolled = false;
    bool failed_closed = false;
    bool ineligible = false;
    const char * fail_reason = "";
    int global_trial_id = -1;
    int stratum_trial_index = -1;
    std::string stratum;
    std::string arm; // TREATMENT_APPLY | CONTROL_SHADOW
    std::string episode_key;
};

bool pilotEnabled();
bool configOkOrFailClosed( std::string & reason );

// Call each cycle for P9 to advance washout / open-window bookkeeping.
void onCycle( int cycle, bool play_on );

// True if a primary window from a prior enrollment is still open.
bool primaryWindowOpen( int cycle );

// Cycles since last global enrollment (>= washout required before new enroll).
int cyclesSinceLastEnrollment( int cycle );

// Enroll first SAFE of episode. Consumes one arm from stratum sequence.
EnrollResult tryEnroll( const rcsc::WorldModel & wm,
                        const std::string & episode_id,
                        const std::string & relief_class,
                        const std::string & candidate_id );

bool episodeEnrollmentLatch( const std::string & episode_id );
bool episodeActuationSuccessLatch( const std::string & episode_id );
void markActuationSuccess( const std::string & episode_id, bool ok );

const std::string & lastAssignedArm();
int lastEnrollmentCycle();

} // namespace K0V212RandomizedPilot

#endif
