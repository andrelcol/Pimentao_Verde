// Mechanical neck actuation sanity: offer DNN receiver as normal neck candidate.
#ifndef SRC_NEXT_PASS_DNN_NECK_ACTUATION_H
#define SRC_NEXT_PASS_DNN_NECK_ACTUATION_H

#include <rcsc/player/player_agent.h>
#include <rcsc/geom/angle_deg.h>
#include <rcsc/geom/vector_2d.h>
#include <string>
#include <vector>
#include <unordered_set>

#include "neck_decision.h"

namespace next_pass_dnn_neck_actuation {

constexpr const char * kSchemaVersion = "next_pass_dnn_neck_actuation_sanity_v1";
constexpr const char * kProtocolSha256 =
    "58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d";
constexpr const char * kModelSha256 =
    "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2";
constexpr int kStalePosCountGe = 2;

struct PureNeckResult {
    bool valid = false;
    double best_neck_deg = 0;
    double best_eval = -1;
    double gaze_deg = 0;
    double half_width_deg = 0;
};

struct OfferDecision {
    bool eligible = false;
    bool offered = false;
    bool latched = false;
    bool blocked = false;
    std::string block_reason;
    int dnn_unum = 0;
    rcsc::Vector2D dnn_pos = rcsc::Vector2D::INVALIDATED;
    double dnn_top1_prob = 0;
    std::string possession_id;
};

PureNeckResult evaluatePure(const std::vector<ObserveTargetEval> & targets,
                            const rcsc::WorldModel & wm,
                            const rcsc::Vector2D & self_pos,
                            const rcsc::AngleDeg & self_body,
                            double next_view_width,
                            const rcsc::AngleDeg & ball_angle,
                            bool should_check_ball,
                            bool can_see_ball);

bool angleInFov(double gaze_deg, double half_width_deg, double target_deg, double eps = 0.5);
bool actuationEnabled();
bool logEnabled();
std::string makeBodyFp(const rcsc::PlayerAgent * a);
std::string makeViewFp(const rcsc::PlayerAgent * a);

} // namespace next_pass_dnn_neck_actuation

class NextPassDnnNeckActuation {
public:
    static NextPassDnnNeckActuation & i();

    // Evaluate eligibility / latch; if offered, caller must addTarget(dnn_pos, 20).
    next_pass_dnn_neck_actuation::OfferDecision evaluateOffer(
        rcsc::PlayerAgent * agent,
        const next_pass_dnn_neck_actuation::PureNeckResult & control,
        const rcsc::Vector2D & self_pos,
        const rcsc::AngleDeg & self_body,
        double next_view_width);

    void logCycle(rcsc::PlayerAgent * agent,
                  const next_pass_dnn_neck_actuation::PureNeckResult & control,
                  const next_pass_dnn_neck_actuation::PureNeckResult & treated,
                  const next_pass_dnn_neck_actuation::OfferDecision & offer,
                  bool selected,
                  bool applied,
                  const char * body_fp_before,
                  const char * body_fp_after,
                  const char * view_fp);

    int appliedCount() const { return applied_total_; }
    int offeredCount() const { return offered_total_; }
    int selectedCount() const { return selected_total_; }
    int eligibleCount() const { return eligible_total_; }
    int blockedCount() const { return blocked_total_; }
    void setMaxApplied(int n) { max_applied_ = n; }
    // Team-global cap via shared counter file. Returns false if cap reached.
    bool tryNoteApplied();
    void noteSelected() { ++selected_total_; }

    // Call each with-ball cycle to resolve pending t+1..t+3 observation updates.
    void maybeLogPostAction(rcsc::PlayerAgent * agent);

    void armPostAction(int apply_cycle, int self_unum, int target_unum, int age_before,
                       const std::string & possession_id);

private:
    NextPassDnnNeckActuation() = default;
    std::unordered_set<std::string> latched_possessions_;
    int streak_carrier_ = -1;
    int streak_start_ = -1;
    int last_cycle_ = -1;
    int offered_total_ = 0;
    int selected_total_ = 0;
    int applied_total_ = 0;
    int eligible_total_ = 0;
    int blocked_total_ = 0;
    int max_applied_ = -1;

    struct PendingPost {
        int apply_cycle = -1;
        int self_unum = 0;
        int target_unum = 0;
        int age_before = -1;
        std::string possession_id;
        bool done = true;
    };
    PendingPost pending_post_;
};

#endif
