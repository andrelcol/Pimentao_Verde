// Counterfactual next-pass DNN neck FOV probe. Never applies DNN neck commands.
#ifndef SRC_NEXT_PASS_DNN_NECK_MECHANISM_PROBE_H
#define SRC_NEXT_PASS_DNN_NECK_MECHANISM_PROBE_H

#include <rcsc/player/player_agent.h>
#include <rcsc/geom/angle_deg.h>
#include <rcsc/geom/vector_2d.h>
#include <cmath>
#include <string>

namespace next_pass_dnn_neck_probe {

constexpr const char * kSchemaVersion = "next_pass_dnn_neck_mechanism_probe_v1";
constexpr const char * kProtocolSha256 =
    "68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697";
constexpr const char * kModelSha256 =
    "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2";
// Frozen before matches (PROBE_PROTOCOL).
constexpr int kStalePosCountGe = 2;

struct FovCone {
    double gaze_deg = 0;
    double half_width_deg = 0;
    double left_bound_deg = 0;
    double right_bound_deg = 0;
};

// Pure geometry (fixture-tested). epsilon_edge_deg matches protocol.
inline double normDegDiffAbs(double a, double b) {
    double d = a - b;
    while (d > 180.0) d -= 360.0;
    while (d < -180.0) d += 360.0;
    return d < 0 ? -d : d;
}

inline bool angleInFov(double gaze_deg, double half_width_deg, double target_deg,
                       double epsilon_edge_deg = 0.5) {
    return normDegDiffAbs(target_deg, gaze_deg) <= half_width_deg + epsilon_edge_deg;
}

inline FovCone makeFov(double gaze_deg, double view_width_deg) {
    FovCone c;
    c.gaze_deg = gaze_deg;
    c.half_width_deg = view_width_deg * 0.5;
    double left = gaze_deg - c.half_width_deg;
    double right = gaze_deg + c.half_width_deg;
    while (left > 180.0) left -= 360.0;
    while (left < -180.0) left += 360.0;
    while (right > 180.0) right -= 360.0;
    while (right < -180.0) right += 360.0;
    c.left_bound_deg = left;
    c.right_bound_deg = right;
    return c;
}

// Clamp requested neck moment like ActionEffector::setTurnNeck (moment + angle limits + rint).
inline double clampNeckMoment(double requested_moment_deg,
                              double current_neck_deg,
                              double max_moment,
                              double min_moment,
                              double max_neck_angle,
                              double min_neck_angle) {
    double command_moment = requested_moment_deg;
    if (command_moment > max_moment + 0.01) command_moment = max_moment;
    if (command_moment < min_moment - 0.01) command_moment = min_moment;
    command_moment = std::rint(command_moment);
    double next_neck = current_neck_deg + command_moment;
    if (next_neck > max_neck_angle) {
        command_moment = std::rint(max_neck_angle - current_neck_deg);
    }
    if (current_neck_deg + command_moment < min_neck_angle) {
        command_moment = std::rint(min_neck_angle - current_neck_deg);
    }
    return command_moment;
}

inline double resultingNeckDeg(double current_neck_deg, double clamped_moment_deg,
                               double max_neck_angle, double min_neck_angle) {
    double n = current_neck_deg + clamped_moment_deg;
    if (n > max_neck_angle) n = max_neck_angle;
    if (n < min_neck_angle) n = min_neck_angle;
    return n;
}

} // namespace next_pass_dnn_neck_probe

class NextPassDnnNeckMechanismProbe {
public:
    static NextPassDnnNeckMechanismProbe & i();

    // Register/unregister PlayerAgent::setNeckActionObserver when flag enabled.
    void ensureObserverRegistered();
    void maybeUnregisterObserver();

    // Called from setNeckAction observer (flag must already be true).
    void onSetNeckAction(rcsc::PlayerAgent * agent, rcsc::NeckAction * act, bool overwritten);

    // Called from SamplePlayer::handleActionEnd — observes effector turn_neck + FOV.
    void maybeLogAfterCommands(rcsc::PlayerAgent * agent);

    // Cycle bookkeeping reset (optional).
    void onNewCycle(int cycle);

private:
    NextPassDnnNeckMechanismProbe() = default;
    bool observer_registered_ = false;
    int cycle_ = -1;
    int override_count_ = 0;
    std::string last_action_type_ = "NO_COMMAND";
    int last_target_unum_ = -1; // -1 = null
    rcsc::Vector2D last_target_point_ = rcsc::Vector2D::INVALIDATED;
    std::string last_module_ = "none";
    bool had_set_neck_ = false;
    int last_logged_carrier_ = -1;
    int last_logged_cycle_ = -1;
    int dedupe_gap_ = 5;
};

#endif
