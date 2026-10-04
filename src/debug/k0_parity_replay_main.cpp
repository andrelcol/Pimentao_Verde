// -*-c++-*-
/*!
  \file k0_parity_replay_main.cpp
  \brief Offline/historical K0 replay using the shared pure evaluator.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0.h"

#include <iostream>
#include <string>

int
main( int argc, char ** argv )
{
    if ( argc < 2 )
    {
        std::cerr << "usage: k0_parity_replay <json_line>\n";
        return 2;
    }
    const std::string json = argv[1];
    P9PressureReliefTouchK0::K0WorldSnap snap;
    std::string err;
    if ( ! P9PressureReliefTouchK0::buildSnapFromDumpJson( json.c_str(), snap, err ) )
    {
        std::cerr << "build_failed " << err << "\n";
        return 1;
    }
    // Historical C3 dumps are NO_SUPPORT by filter; ensure decision set.
    if ( snap.c3_decision.empty() ) snap.c3_decision = "NO_SUPPORT_REGION";

    const P9PressureReliefTouchK0::K0Decision dec
        = P9PressureReliefTouchK0::evaluateP9PressureReliefTouchK0( snap );

    // Determinism check: second call identical bits
    const P9PressureReliefTouchK0::K0Decision dec2
        = P9PressureReliefTouchK0::evaluateP9PressureReliefTouchK0( snap );
    if ( dec.eligible != dec2.eligible
         || dec.candidate_id != dec2.candidate_id
         || dec.requested_first_speed != dec2.requested_first_speed
         || dec.touch_target.x != dec2.touch_target.x
         || dec.touch_target.y != dec2.touch_target.y
         || dec.net_control_reserve != dec2.net_control_reserve )
    {
        std::cerr << "determinism_failed\n";
        return 3;
    }

    const std::string out = P9PressureReliefTouchK0::serializeShadowEvent(
        snap, dec, "replay", "replay", false, false, "" );
    std::cout << out << "\n";
    return 0;
}
