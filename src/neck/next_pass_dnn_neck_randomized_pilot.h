// Possession-randomized DNN neck candidate pilot (non-confirmatory).
#ifndef SRC_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT_H
#define SRC_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT_H

#include <rcsc/player/player_agent.h>
#include <string>

#include "next_pass_dnn_neck_actuation.h"

namespace next_pass_dnn_neck_randomized_pilot {

constexpr const char * kSchemaVersion = "next_pass_dnn_neck_randomized_pilot_v1";
constexpr const char * kProtocolSha256 =
    "bd0c060e00a4caa5ddd22f647de5f9d0fba284049a6b898497584972a4c308cc";
constexpr const char * kPlanSha256 =
    "aea2b1ff6e1d35b54d3d93964ac940709078934a90a7fff0041d14da92d1cf64";
constexpr const char * kTreatment = "DNN_CANDIDATE_ENABLED";
constexpr const char * kControl = "NORMAL_NECK_CONTROL_SHADOW";
constexpr int kPrimaryWindow = 15;
constexpr int kWashout = 15;
constexpr int kStalePosCountGe = 2;
constexpr int kPlanLen = 256;

bool pilotEnabled();
bool logEnabled();

// Called from NeckDecisionWithBall::advancedWithBall.
// Eligibility → enroll (no arm) → reveal → offer only if TREATMENT.
// Returns true if caller should insert DNN candidate into selector.
bool maybeOfferCandidate(rcsc::PlayerAgent * agent,
                         const next_pass_dnn_neck_actuation::PureNeckResult & control,
                         const rcsc::Vector2D & self_pos,
                         double next_view_width,
                         next_pass_dnn_neck_actuation::OfferDecision * offer_out);

// After neck execute: log selection/application + update primary window.
void afterNeckDecision(rcsc::PlayerAgent * agent,
                       const next_pass_dnn_neck_actuation::PureNeckResult & control,
                       const next_pass_dnn_neck_actuation::PureNeckResult & treated,
                       const next_pass_dnn_neck_actuation::OfferDecision & offer,
                       bool offered,
                       bool selected,
                       bool applied,
                       const char * body_before,
                       const char * body_after,
                       const char * view_fp);

// Resolve pending primary outcomes / washout bookkeeping (any with-ball neck entry).
void onCycle(rcsc::PlayerAgent * agent);

} // namespace next_pass_dnn_neck_randomized_pilot

#endif
