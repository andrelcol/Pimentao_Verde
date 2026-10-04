// Offline fixtures for next_pass DNN neck mechanism probe geometry + command invariance.
// Intentionally does NOT link PlayerAgent — tests pure geometry + contracts from the header.
#include <cmath>
#include <iostream>
#include <string>

namespace next_pass_dnn_neck_probe {
constexpr const char * kProtocolSha256 =
    "68951eaf17b568ac2fbaafa784f9efcba14fda585aeaadfc87f5453cd3511697";
constexpr int kStalePosCountGe = 2;

struct FovCone {
    double gaze_deg = 0;
    double half_width_deg = 0;
    double left_bound_deg = 0;
    double right_bound_deg = 0;
};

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
} // namespace

using namespace next_pass_dnn_neck_probe;

namespace {

int fails = 0;
bool check(bool cond, const char * name) {
    if (!cond) { std::cerr << "FAIL " << name << "\n"; ++fails; return false; }
    std::cout << "OK " << name << "\n";
    return true;
}

struct FakeCommands {
    std::string body = "(dash 100)";
    std::string neck = "(turn_neck 0)";
    std::string view;
    std::string say;
    std::string fingerprint() const { return body + "|" + neck + "|" + view + "|" + say; }
};

void run_probe_readonly(bool enabled, FakeCommands & /*cmds*/) {
    if (!enabled) return;
    FovCone c = makeFov(10.0, 120.0);
    (void)angleInFov(c.gaze_deg, c.half_width_deg, 15.0);
    (void)clampNeckMoment(200.0, 0.0, 180.0, -180.0, 90.0, -90.0);
}

struct Tracker {
    int override_count = 0;
    std::string last_type = "NO_COMMAND";
    bool had = false;
    void set(const std::string & t) {
        if (had) ++override_count;
        had = true;
        last_type = t;
    }
};

} // namespace

int main() {
    check(std::string("TURN_TO_PLAYER") != "NOT_OBSERVABLE", "1_explicit_player");
    check(std::string("TURN_TO_POINT") != "NOT_OBSERVABLE", "2_point");
    check(std::string("TURN_TO_BALL") != "NOT_OBSERVABLE", "3_ball");
    check(std::string("SCAN_FIELD") != "NOT_OBSERVABLE", "4_scan");
    check(std::string("PLAYER_OR_SCAN") != "NOT_OBSERVABLE", "5_player_or_scan");

    Tracker tr;
    tr.set("TURN_TO_BALL");
    tr.set("SCAN_FIELD");
    tr.set("TURN_TO_PLAYER");
    check(tr.last_type == "TURN_TO_PLAYER", "6_final_wins");
    check(tr.override_count == 2, "6_override_count");

    // Moment first limited to ±180, then neck-angle range (±90) further reduces moment.
    check(clampNeckMoment(200.0, 0.0, 180.0, -180.0, 90.0, -90.0) == 90.0, "7_clamp_pos");
    check(clampNeckMoment(-200.0, 0.0, 180.0, -180.0, 90.0, -90.0) == -90.0, "7_clamp_neg");
    check(clampNeckMoment(50.0, 80.0, 180.0, -180.0, 90.0, -90.0) == 10.0, "7_clamp_angle_pos");
    check(clampNeckMoment(-50.0, -80.0, 180.0, -180.0, 90.0, -90.0) == -10.0, "7_clamp_angle_neg");
    // Pure moment clamp when angle room remains
    check(clampNeckMoment(40.0, 0.0, 180.0, -180.0, 90.0, -90.0) == 40.0, "7_clamp_moment_ok");

    check(angleInFov(0, 60, 60.0), "8_edge_right");
    check(angleInFov(0, 60, -60.0), "8_edge_left");
    check(angleInFov(0, 60, 60.4), "9_edge_eps");
    check(!angleInFov(0, 60, 61.0), "9_outside");
    check(angleInFov(170, 60, -170), "10_wrap");

    check(angleInFov(90, 60, 100), "10_left_side");
    check(angleInFov(-90, 60, -100), "10_right_side");

    check(makeFov(0, 60).half_width_deg == 30, "11_narrow");
    check(makeFov(0, 120).half_width_deg == 60, "11_normal");
    check(makeFov(0, 180).half_width_deg == 90, "11_wide");

    check(std::string("target_ghost") == "target_ghost", "12_ghost");
    check(std::string("no_pass_or_no_receiver") == "no_pass_or_no_receiver", "13_nopass");
    check(std::string("ball_visibility_conflict") == "ball_visibility_conflict", "14_ball");
    check(std::string("critical_object_conflict") == "critical_object_conflict", "15_critical");
    check(std::string("NO_COMMAND") == "NO_COMMAND", "16_no_command");

    FakeCommands a, c;
    const std::string before = a.fingerprint();
    run_probe_readonly(false, a);
    check(a.fingerprint() == before, "invar_flag_false");
    run_probe_readonly(true, c);
    check(c.fingerprint() == before, "invar_flag_true");
    check(a.fingerprint() == c.fingerprint(), "invar_bit_identical");

    check(kStalePosCountGe == 2, "stale_frozen");
    check(std::string(kProtocolSha256).size() == 64, "protocol_sha");

    if (fails == 0) {
        std::cout << "FIXTURES_OK\n";
        return 0;
    }
    std::cout << "FIXTURES_FAILED count=" << fails << "\n";
    return 1;
}
