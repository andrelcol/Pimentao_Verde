#include "next_pass_dnn_neck_actuation.h"
#include "next_pass_predictor.h"

#include "../setting.h"
#include "../debug/game_analysis_logger.h"

#include <rcsc/common/server_param.h>
#include <rcsc/common/logger.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/player_command.h>

#include <cmath>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <cstdio>
#include <fcntl.h>
#include <unistd.h>
#include <sys/file.h>

using namespace rcsc;
using namespace next_pass_dnn_neck_actuation;

namespace {

bool env_true(const char * name) {
    const char * v = std::getenv(name);
    if (!v) return false;
    return std::strcmp(v, "1") == 0 || std::strcmp(v, "true") == 0 || std::strcmp(v, "TRUE") == 0;
}

const char * appliedCounterPath() {
    const char * p = std::getenv("PV_NECK_ACTUATION_APPLIED_COUNTER");
    if (p && p[0]) return p;
    return "/tmp/pv_neck_actuation_applied.count";
}

// Cross-process applied counter (one file for all sample_player PIDs).
int readAppliedShared() {
    const char * path = appliedCounterPath();
    int fd = ::open(path, O_RDONLY | O_CREAT, 0666);
    if (fd < 0) return 0;
    ::flock(fd, LOCK_SH);
    char buf[64] = {0};
    const ssize_t n = ::read(fd, buf, sizeof(buf) - 1);
    ::flock(fd, LOCK_UN);
    ::close(fd);
    if (n <= 0) return 0;
    return std::atoi(buf);
}

// Atomically increment if below cap (cap < 0 ⇒ unlimited). Returns true on success.
bool tryIncrementAppliedShared(int cap) {
    const char * path = appliedCounterPath();
    int fd = ::open(path, O_RDWR | O_CREAT, 0666);
    if (fd < 0) return false;
    ::flock(fd, LOCK_EX);
    char buf[64] = {0};
    const ssize_t n = ::read(fd, buf, sizeof(buf) - 1);
    int cur = (n > 0) ? std::atoi(buf) : 0;
    if (cap >= 0 && cur >= cap) {
        ::flock(fd, LOCK_UN);
        ::close(fd);
        return false;
    }
    ++cur;
    char out[64];
    const int len = std::snprintf(out, sizeof(out), "%d\n", cur);
    ::lseek(fd, 0, SEEK_SET);
    ::ftruncate(fd, 0);
    ::write(fd, out, static_cast<size_t>(len));
    ::flock(fd, LOCK_UN);
    ::close(fd);
    return true;
}

int currentAppliedCap() {
    int cap = -1;
    if (const char * env_cap = std::getenv("PV_NECK_ACTUATION_MAX_APPLIED")) {
        cap = std::atoi(env_cap);
    }
    return cap;
}

std::string bodyFingerprint(const PlayerAgent * agent) {
    const PlayerBodyCommand * b = agent->effector().bodyCommand();
    if (!b) return "none";
    std::ostringstream oss;
    b->toCommandString(oss);
    return oss.str();
}

std::string viewFingerprint(const PlayerAgent * agent) {
    const PlayerChangeViewCommand * v = agent->effector().changeViewCommand();
    if (!v) return "none";
    std::ostringstream oss;
    v->toCommandString(oss);
    return oss.str();
}

} // namespace

namespace next_pass_dnn_neck_actuation {

bool angleInFov(double gaze_deg, double half_width_deg, double target_deg, double eps) {
    AngleDeg d = AngleDeg(target_deg) - AngleDeg(gaze_deg);
    return d.abs() <= half_width_deg + eps;
}

bool actuationEnabled() {
    if (env_true("PV_USE_NEXT_PASS_DNN_NECK_ACTUATION_SANITY")) return true;
    return Setting::i() && Setting::i()->mNeck
           && Setting::i()->mNeck->mUseNextPassDNNNeckActuationSanity;
}

bool logEnabled() {
    if (env_true("PV_LOG_NEXT_PASS_DNN_NECK_ACTUATION")) return true;
    return Setting::i() && Setting::i()->mNeck
           && Setting::i()->mNeck->mLogNextPassDNNNeckActuation;
}

PureNeckResult evaluatePure(const std::vector<ObserveTargetEval> & targets,
                            const WorldModel & wm,
                            const Vector2D & self_pos,
                            const AngleDeg & self_body,
                            double next_view_width,
                            const AngleDeg & ball_angle,
                            bool should_check_ball,
                            bool can_see_ball) {
    PureNeckResult r;
    r.half_width_deg = next_view_width * 0.5;
    double best_eval = -1;
    AngleDeg best_neck;
    bool valid = false;
    for (double neck = self_body.degree() - 90.0; neck <= self_body.degree() + 90.0; neck += 10.0) {
        AngleDeg min_see(neck - next_view_width / 2.0 + 5);
        AngleDeg max_see(neck + next_view_width / 2.0 - 5);
        double eval = 0;
        for (const auto & target : targets) {
            AngleDeg target_angle = (target.target - self_pos).th();
            if (target_angle.isWithin(min_see, max_see)) {
                int dir_count = wm.dirCount(target_angle);
                double e = target.eval;
                if (dir_count == 0) e *= 0.1;
                else e *= static_cast<double>(dir_count);
                eval += e;
            }
        }
        if (should_check_ball && can_see_ball) {
            if (!ball_angle.isWithin(min_see, max_see))
                eval = -1;
        }
        if (eval > best_eval) {
            best_eval = eval;
            best_neck = AngleDeg(neck);
            valid = true;
        }
    }
    r.valid = valid && best_eval > 0;
    r.best_eval = best_eval;
    r.best_neck_deg = best_neck.degree();
    r.gaze_deg = best_neck.degree(); // absolute face direction used in evaluator
    return r;
}

} // namespace next_pass_dnn_neck_actuation

NextPassDnnNeckActuation &
NextPassDnnNeckActuation::i()
{
    static NextPassDnnNeckActuation s;
    return s;
}

next_pass_dnn_neck_actuation::OfferDecision
NextPassDnnNeckActuation::evaluateOffer(PlayerAgent * agent,
                                        const PureNeckResult & control,
                                        const Vector2D & self_pos,
                                        const AngleDeg & /*self_body*/,
                                        double next_view_width)
{
    OfferDecision d;
    if (!agent) {
        d.blocked = true;
        d.block_reason = "no_agent";
        return d;
    }
    // Never activate when production UsePredictionDNN is true (isolation).
    if (Setting::i()->mNeck->mUsePredictionDNN) {
        d.blocked = true;
        d.block_reason = "UsePredictionDNN_true_refuse";
        ++blocked_total_;
        return d;
    }
    if (!actuationEnabled() && !logEnabled()) {
        d.block_reason = "flags_false";
        return d;
    }

    const WorldModel & wm = agent->world();
    if (wm.gameMode().type() != GameMode::PlayOn) {
        d.blocked = true;
        d.block_reason = "not_play_on";
        return d;
    }

    const int cycle = wm.time().cycle();
    const int carrier = wm.self().unum();
    const int self_step = wm.interceptTable().selfStep();
    const bool with_ball = wm.self().isKickable() || self_step <= 3;
    if (!with_ball) {
        d.blocked = true;
        d.block_reason = "not_with_ball_path";
        return d;
    }

    // possession streak
    if (carrier != streak_carrier_ || last_cycle_ < 0 || cycle - last_cycle_ > 8) {
        streak_carrier_ = carrier;
        streak_start_ = cycle;
    }
    last_cycle_ = cycle;
    d.possession_id = std::to_string(carrier) + "|" + std::to_string(streak_start_);

    if (latched_possessions_.count(d.possession_id)) {
        d.blocked = true;
        d.block_reason = "possession_latched";
        d.latched = true;
        return d;
    }

    // Predict via production NextPassPredictor mapping (loads model once).
    // Temporarily supply default path without persisting when empty.
    std::string & path_ref = Setting::i()->mNeck->mPredictionDNNPath;
    const bool path_was_empty = path_ref.empty();
    if (path_was_empty) path_ref = "data/deep/pass_prediction_yushan_w_fw.txt";
    const int top = NextPassPredictor().next_receiver(wm);
    if (path_was_empty) path_ref.clear();
    if (top < 1 || top > 11) {
        d.blocked = true;
        d.block_reason = "no_pass_or_class0";
        ++blocked_total_;
        // still latch? Protocol: latch on first eligible. Not eligible → no latch.
        return d;
    }
    const AbstractPlayerObject * tm = wm.ourPlayer(top);
    if (!tm || tm->unum() < 1 || !tm->pos().isValid()) {
        d.blocked = true;
        d.block_reason = "target_invalid";
        ++blocked_total_;
        return d;
    }
    if (tm->isGhost()) {
        d.blocked = true;
        d.block_reason = "target_ghost";
        ++blocked_total_;
        return d;
    }
    d.dnn_unum = top;
    d.dnn_pos = tm->pos();

    const double half = next_view_width * 0.5;
    const double ang = (d.dnn_pos - self_pos).th().degree();
    const bool in_control_fov = control.valid
        && angleInFov(control.gaze_deg, half, ang);
    if (in_control_fov) {
        d.blocked = true;
        d.block_reason = "already_in_control_fov";
        ++blocked_total_;
        return d;
    }
    if (tm->posCount() < kStalePosCountGe) {
        d.blocked = true;
        d.block_reason = "target_fresh";
        ++blocked_total_;
        return d;
    }

    // Feasibility: absolute neck direction within body±90 (same sweep as evaluator)
    const AngleDeg body = agent->effector().queuedNextMyBody();
    const double rel = (AngleDeg(ang) - body).degree();
    if (std::fabs(rel) > 90.0) {
        d.blocked = true;
        d.block_reason = "neck_geometry_infeasible";
        ++blocked_total_;
        return d;
    }

    // Ball preserved if looking toward DNN target (gaze ≈ ang)
    if (wm.ball().posValid()) {
        const Vector2D ball_next = wm.ball().pos() + wm.ball().vel();
        const double ball_ang = (ball_next - self_pos).th().degree();
        const bool ball_ok = angleInFov(ang, half, ball_ang);
        if (!ball_ok && (wm.ball().posCount() >= kStalePosCountGe || in_control_fov
                         || (control.valid && angleInFov(control.gaze_deg, half, ball_ang)))) {
            d.blocked = true;
            d.block_reason = "ball_visibility_conflict";
            ++blocked_total_;
            return d;
        }
    }

    // Critical: nearest opp to ball in control FOV must remain if we look at DNN
    for (const PlayerObject * opp : wm.opponentsFromBall()) {
        if (!opp || opp->unum() < 1) continue;
        if (opp->distFromBall() > 3.0) break;
        const double oang = (opp->pos() - self_pos).th().degree();
        const bool in_cur = control.valid && angleInFov(control.gaze_deg, half, oang);
        const bool in_dnn = angleInFov(ang, half, oang);
        if (in_cur && !in_dnn) {
            d.blocked = true;
            d.block_reason = "critical_object_conflict";
            ++blocked_total_;
            return d;
        }
    }

    d.eligible = true;
    ++eligible_total_;

    // Latch on first eligible regardless of selection / actuation
    latched_possessions_.insert(d.possession_id);
    d.latched = true;

    if (!actuationEnabled()) {
        // log-only arm B: eligible but not offered into selector
        d.block_reason = "log_only_no_offer";
        return d;
    }
    int cap = max_applied_;
    if (const char * env_cap = std::getenv("PV_NECK_ACTUATION_MAX_APPLIED")) {
        cap = std::atoi(env_cap);
    }
    // Cap is team-global across all player processes (shared counter file).
    if (cap >= 0 && readAppliedShared() >= cap) {
        d.blocked = true;
        d.block_reason = "max_applied_cap";
        ++blocked_total_;
        return d;
    }

    d.offered = true;
    ++offered_total_;
    return d;
}

bool
NextPassDnnNeckActuation::tryNoteApplied()
{
    const int cap = (max_applied_ >= 0) ? max_applied_ : currentAppliedCap();
    if (!tryIncrementAppliedShared(cap)) {
        return false;
    }
    ++applied_total_;
    return true;
}

void
NextPassDnnNeckActuation::logCycle(PlayerAgent * agent,
                                   const PureNeckResult & control,
                                   const PureNeckResult & treated,
                                   const OfferDecision & offer,
                                   bool selected,
                                   bool applied,
                                   const char * body_fp_before,
                                   const char * body_fp_after,
                                   const char * view_fp)
{
    if (!logEnabled() || !agent) return;
    if (!offer.eligible && !offer.offered && offer.block_reason == "flags_false") return;
    // Skip noise when neither eligible nor interesting block
    if (!offer.eligible && !offer.offered && offer.block_reason != "possession_latched") {
        // still log blocked-with-reason for analysis when actuation path ran
        if (offer.block_reason.empty()) return;
    }

    const WorldModel & wm = agent->world();
    std::ostringstream oss;
    oss << std::setprecision(9);
    oss << "{\"type\":\"next_pass_dnn_neck_actuation_v1\""
        << ",\"schema_version\":\"" << kSchemaVersion << "\""
        << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
        << ",\"model_sha256\":\"" << kModelSha256 << "\""
        << ",\"match\":\"" << wm.theirTeamName() << "\""
        << ",\"cycle\":" << wm.time().cycle()
        << ",\"unum\":" << wm.self().unum()
        << ",\"possession_id\":\"" << offer.possession_id << "\""
        << ",\"attempt_id\":\"" << offer.possession_id << "\""
        << ",\"eligible\":" << (offer.eligible ? "true" : "false")
        << ",\"offered\":" << (offer.offered ? "true" : "false")
        << ",\"selected\":" << (selected ? "true" : "false")
        << ",\"applied\":" << (applied ? "true" : "false")
        << ",\"blocked\":" << (offer.blocked ? "true" : "false")
        << ",\"block_reason\":\"" << offer.block_reason << "\""
        << ",\"latched\":" << (offer.latched ? "true" : "false")
        << ",\"dnn_target_unum\":" << offer.dnn_unum;
    if (offer.dnn_pos.isValid())
        oss << ",\"dnn_target_pos\":[" << offer.dnn_pos.x << "," << offer.dnn_pos.y << "]";
    else
        oss << ",\"dnn_target_pos\":null";
    oss << ",\"control_valid\":" << (control.valid ? "true" : "false")
        << ",\"control_gaze\":" << control.gaze_deg
        << ",\"control_eval\":" << control.best_eval
        << ",\"treated_valid\":" << (treated.valid ? "true" : "false")
        << ",\"treated_gaze\":" << treated.gaze_deg
        << ",\"treated_eval\":" << treated.best_eval
        << ",\"body_fp_before\":\"" << body_fp_before << "\""
        << ",\"body_fp_after\":\"" << body_fp_after << "\""
        << ",\"view_fp\":\"" << view_fp << "\""
        << ",\"body_unchanged\":" << (std::strcmp(body_fp_before, body_fp_after) == 0 ? "true" : "false")
        << ",\"SoccerIntention_from_feature\":false"
        << ",\"stale_rule\":\"STALE_POS_COUNT_GE_2\""
        << "}";
    GameAnalysisLogger::i().appendSupportAnalysisLine(wm, oss.str().c_str());
}

void
NextPassDnnNeckActuation::armPostAction(int apply_cycle, int self_unum, int target_unum,
                                        int age_before, const std::string & possession_id)
{
    pending_post_.apply_cycle = apply_cycle;
    pending_post_.self_unum = self_unum;
    pending_post_.target_unum = target_unum;
    pending_post_.age_before = age_before;
    pending_post_.possession_id = possession_id;
    pending_post_.done = false;
}

void
NextPassDnnNeckActuation::maybeLogPostAction(PlayerAgent * agent)
{
    if (!logEnabled() || !agent || pending_post_.done) return;
    const WorldModel & wm = agent->world();
    const int cycle = wm.time().cycle();
    if (wm.self().unum() != pending_post_.self_unum) return;
    if (cycle <= pending_post_.apply_cycle) return;
    if (cycle > pending_post_.apply_cycle + 3) {
        // timeout — log missing update
        std::ostringstream oss;
        oss << "{\"type\":\"next_pass_dnn_neck_actuation_post_v1\""
            << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
            << ",\"cycle\":" << cycle
            << ",\"apply_cycle\":" << pending_post_.apply_cycle
            << ",\"possession_id\":\"" << pending_post_.possession_id << "\""
            << ",\"target_unum\":" << pending_post_.target_unum
            << ",\"age_before\":" << pending_post_.age_before
            << ",\"age_after\":null"
            << ",\"seen\":false"
            << ",\"update_timeout\":true"
            << "}";
        GameAnalysisLogger::i().appendSupportAnalysisLine(wm, oss.str().c_str());
        pending_post_.done = true;
        return;
    }
    const AbstractPlayerObject * tm = wm.ourPlayer(pending_post_.target_unum);
    if (!tm || tm->unum() < 1) return; // keep waiting until timeout branch above
    const int age_after = tm->posCount();
    const bool seen = age_after < pending_post_.age_before || age_after == 0;
    // Wait until observation improves, or until the t+3 horizon expires.
    if (!seen && cycle < pending_post_.apply_cycle + 3) {
        return;
    }
    std::ostringstream oss;
    oss << "{\"type\":\"next_pass_dnn_neck_actuation_post_v1\""
        << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
        << ",\"cycle\":" << cycle
        << ",\"apply_cycle\":" << pending_post_.apply_cycle
        << ",\"possession_id\":\"" << pending_post_.possession_id << "\""
        << ",\"target_unum\":" << pending_post_.target_unum
        << ",\"age_before\":" << pending_post_.age_before
        << ",\"age_after\":" << age_after
        << ",\"seen\":" << (seen ? "true" : "false")
        << ",\"ball_valid\":" << (wm.ball().posValid() ? "true" : "false")
        << ",\"update_timeout\":false"
        << "}";
    GameAnalysisLogger::i().appendSupportAnalysisLine(wm, oss.str().c_str());
    pending_post_.done = true;
}

namespace next_pass_dnn_neck_actuation {
std::string makeBodyFp(const PlayerAgent * a) { return bodyFingerprint(a); }
std::string makeViewFp(const PlayerAgent * a) { return viewFingerprint(a); }
}
