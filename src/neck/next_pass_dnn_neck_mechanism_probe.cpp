#include "next_pass_dnn_neck_mechanism_probe.h"
#include "next_pass_dnn_shadow.h"

#include "../setting.h"
#include "../debug/game_analysis_logger.h"
#include "../chain_action/action_chain_holder.h"
#include "../chain_action/neck_turn_to_receiver.h"

#include <rcsc/common/server_param.h>
#include <rcsc/common/logger.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/player/view_mode.h>
#include "basic_actions/neck_turn_to_ball.h"
#include "basic_actions/neck_turn_to_point.h"
#include "basic_actions/neck_scan_field.h"
#include "basic_actions/neck_scan_players.h"
#include "basic_actions/neck_turn_to_ball_or_scan.h"
#include "basic_actions/neck_turn_to_player_or_scan.h"
#include "basic_actions/neck_turn_to_ball_and_player.h"
#include "basic_actions/neck_turn_to_goalie_or_scan.h"
#include "basic_actions/neck_turn_to_low_conf_teammate.h"
#include "basic_actions/neck_turn_to_relative.h"
#include <rcsc/player/player_command.h>

#include <cmath>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <typeinfo>

using namespace rcsc;
using namespace next_pass_dnn_neck_probe;

namespace {

bool env_flag_true(const char * name) {
    const char * v = std::getenv(name);
    if (!v) return false;
    return std::strcmp(v, "1") == 0 || std::strcmp(v, "true") == 0 || std::strcmp(v, "TRUE") == 0;
}

bool probeEnabled() {
    if (env_flag_true("PV_LOG_NEXT_PASS_DNN_NECK_MECHANISM")) return true;
    if (!Setting::i() || !Setting::i()->mNeck) return false;
    return Setting::i()->mNeck->mLogNextPassDNNNeckMechanism;
}

void observerThunk(PlayerAgent * agent, NeckAction * act, bool overwritten) {
    NextPassDnnNeckMechanismProbe::i().onSetNeckAction(agent, act, overwritten);
}

std::string classifyAction(NeckAction * act, int * out_unum, Vector2D * out_point, std::string * out_module) {
    *out_unum = -1;
    *out_point = Vector2D::INVALIDATED;
    *out_module = "unknown";
    if (!act) {
        *out_module = "none";
        return "NO_COMMAND";
    }
    if (dynamic_cast<Neck_TurnToBall *>(act)) {
        *out_module = "Neck_TurnToBall";
        return "TURN_TO_BALL";
    }
    if (dynamic_cast<Neck_TurnToPoint *>(act)) {
        *out_module = "Neck_TurnToPoint";
        // M_points is private; point recovered from resulting gaze offline if needed
        return "TURN_TO_POINT";
    }
    if (dynamic_cast<Neck_ScanField *>(act) || dynamic_cast<Neck_ScanPlayers *>(act)) {
        *out_module = "Neck_Scan*";
        return "SCAN_FIELD";
    }
    if (dynamic_cast<Neck_TurnToBallOrScan *>(act)) {
        *out_module = "Neck_TurnToBallOrScan";
        return "BALL_OR_SCAN";
    }
    if (dynamic_cast<Neck_TurnToPlayerOrScan *>(act)) {
        *out_module = "Neck_TurnToPlayerOrScan";
        return "PLAYER_OR_SCAN";
    }
    if (dynamic_cast<Neck_TurnToBallAndPlayer *>(act)
        || dynamic_cast<Neck_TurnToGoalieOrScan *>(act)
        || dynamic_cast<Neck_TurnToLowConfTeammate *>(act)) {
        *out_module = "Neck_TurnTo*Player*";
        return "PLAYER_OR_SCAN";
    }
    if (dynamic_cast<Neck_TurnToReceiver *>(act)) {
        *out_module = "Neck_TurnToReceiver";
        const auto & path = ActionChainHolder::i().graph().getAllChain();
        if (!path.empty() && path.front().action().category() == CooperativeAction::Pass) {
            *out_unum = path.front().action().targetPlayerUnum();
            *out_point = path.front().action().targetPoint();
        }
        return "TURN_TO_PLAYER";
    }
    if (dynamic_cast<Neck_TurnToRelative *>(act)) {
        *out_module = "Neck_TurnToRelative";
        return "KEEP_CURRENT";
    }
    *out_module = typeid(*act).name();
    return "OTHER";
}

const char * viewWidthStr(ViewWidth::Type t) {
    switch (t) {
    case ViewWidth::NARROW: return "narrow";
    case ViewWidth::NORMAL: return "normal";
    case ViewWidth::WIDE: return "wide";
    default: return "illegal";
    }
}

} // namespace

NextPassDnnNeckMechanismProbe &
NextPassDnnNeckMechanismProbe::i()
{
    static NextPassDnnNeckMechanismProbe s;
    return s;
}

void
NextPassDnnNeckMechanismProbe::ensureObserverRegistered()
{
    if (!probeEnabled()) {
        maybeUnregisterObserver();
        return;
    }
    if (!observer_registered_) {
        PlayerAgent::setNeckActionObserver(&observerThunk);
        observer_registered_ = true;
    }
}

void
NextPassDnnNeckMechanismProbe::maybeUnregisterObserver()
{
    if (observer_registered_) {
        PlayerAgent::setNeckActionObserver(nullptr);
        observer_registered_ = false;
    }
}

void
NextPassDnnNeckMechanismProbe::onNewCycle(int cycle)
{
    if (cycle != cycle_) {
        cycle_ = cycle;
        override_count_ = 0;
        last_action_type_ = "NO_COMMAND";
        last_target_unum_ = -1;
        last_target_point_ = Vector2D::INVALIDATED;
        last_module_ = "none";
        had_set_neck_ = false;
    }
}

void
NextPassDnnNeckMechanismProbe::onSetNeckAction(PlayerAgent * agent, NeckAction * act, bool overwritten)
{
    if (!probeEnabled() || !agent) return;
    onNewCycle(agent->world().time().cycle());
    if (overwritten || had_set_neck_) ++override_count_;
    had_set_neck_ = true;
    int unum = -1;
    Vector2D pt = Vector2D::INVALIDATED;
    std::string mod;
    last_action_type_ = classifyAction(act, &unum, &pt, &mod);
    last_target_unum_ = unum;
    last_target_point_ = pt;
    last_module_ = mod;
}

void
NextPassDnnNeckMechanismProbe::maybeLogAfterCommands(PlayerAgent * agent)
{
    if (!probeEnabled() || !agent) return;
    // Refuse if production DNN neck path is enabled — isolation.
    if (Setting::i()->mNeck->mUsePredictionDNN) {
        dlog.addText(Logger::TEAM, "neck_mech_probe: refuse UsePredictionDNN=true");
        return;
    }

    ensureObserverRegistered();
    const WorldModel & wm = agent->world();
    if (wm.gameMode().type() != GameMode::PlayOn) return;

    const int self_step = wm.interceptTable().selfStep();
    const bool kickable = wm.self().isKickable();
    if (!kickable && self_step > 3) return;

    const int carrier = wm.self().unum();
    const int cycle = wm.time().cycle();
    onNewCycle(cycle);

    // Dedup similar to shadow (≥5 cycles per carrier)
    if (carrier == last_logged_carrier_ && cycle - last_logged_cycle_ < dedupe_gap_) return;

    // Effective turn_neck from effector (final after doNeckAction)
    const PlayerTurnNeckCommand * tn = agent->effector().turnNeckCommand();
    const bool final_observed = (tn != nullptr) || had_set_neck_;
    if (!had_set_neck_ && !tn) {
        // Truly no neck command — still log as NO_COMMAND for coverage of case 16
        // but only if we are kickable carrier eligible
    }

    const ServerParam & SP = ServerParam::i();
    const double body_now = wm.self().body().degree();
    const double neck_now = wm.self().neck().degree();
    const double face_now = wm.self().face().degree();
    const AngleDeg next_body = agent->effector().queuedNextMyBody();
    const Vector2D next_pos = agent->effector().queuedNextSelfPos();
    ViewWidth next_view = agent->effector().queuedNextViewWidth();
    const double view_w = next_view.width();

    double queued_moment = 0.0;
    if (tn) queued_moment = tn->moment();
    const double next_neck = resultingNeckDeg(neck_now, queued_moment,
                                              SP.maxNeckAngle(), SP.minNeckAngle());
    const double gaze = (next_body + AngleDeg(next_neck)).degree();
    FovCone cur_fov = makeFov(gaze, view_w);

    // DNN counterfactual (private; never setNeck)
    std::string model_path = Setting::i()->mNeck->mPredictionDNNPath;
    if (model_path.empty()) model_path = "data/deep/pass_prediction_yushan_w_fw.txt";
    if (!NextPassDnnShadow::i().ensureLoaded(model_path)) {
        // try source-tree relative path used in fixtures
        if (!NextPassDnnShadow::i().ensureLoaded("src/data/deep/pass_prediction_yushan_w_fw.txt")) {
            dlog.addText(Logger::TEAM, "neck_mech_probe: model load failed");
            return;
        }
    }

    NextPassDnnShadowResult dnn = NextPassDnnShadow::i().evaluateWorld(wm);
    int dnn_target = dnn.predicted_receiver;
    Vector2D dnn_pos = Vector2D::INVALIDATED;
    double dnn_req = 0, dnn_clamped = 0, dnn_gaze = gaze;
    FovCone dnn_fov = cur_fov;
    bool geom_ok = false;
    bool ball_ok = true;
    bool crit_conflict = false;
    std::string reject;

    if (!dnn.ok) {
        reject = dnn.reason.empty() ? "dnn_eval_failed" : dnn.reason;
    } else if (dnn_target <= 0) {
        reject = "no_pass_or_no_receiver";
    } else {
        const AbstractPlayerObject * tm = wm.ourPlayer(dnn_target);
        if (!tm || tm->unum() < 1 || tm->posCount() > 30) {
            reject = "target_invalid";
        } else if (tm->isGhost()) {
            reject = "target_ghost";
            dnn_pos = tm->pos();
        } else {
            dnn_pos = tm->pos() + tm->vel();
            const AngleDeg target_rel = (dnn_pos - next_pos).th() - next_body;
            dnn_req = (target_rel - AngleDeg(neck_now)).degree();
            dnn_clamped = clampNeckMoment(dnn_req, neck_now,
                                          SP.maxNeckMoment(), SP.minNeckMoment(),
                                          SP.maxNeckAngle(), SP.minNeckAngle());
            const double dnn_neck = resultingNeckDeg(neck_now, dnn_clamped,
                                                     SP.maxNeckAngle(), SP.minNeckAngle());
            dnn_gaze = (next_body + AngleDeg(dnn_neck)).degree();
            dnn_fov = makeFov(dnn_gaze, view_w);
            // Feasible if target lands in counterfactual FOV
            const double ang_to = (dnn_pos - next_pos).th().degree();
            geom_ok = angleInFov(dnn_gaze, dnn_fov.half_width_deg, ang_to);
            if (!geom_ok) reject = "geometry_infeasible";

            // Ball preserved?
            if (wm.ball().posValid()) {
                const Vector2D ball_next = wm.ball().pos() + wm.ball().vel();
                const double ball_ang = (ball_next - next_pos).th().degree();
                ball_ok = angleInFov(dnn_gaze, dnn_fov.half_width_deg, ball_ang);
                if (!ball_ok) {
                    // Only conflict if ball was in current FOV or ball age high
                    const bool ball_in_cur = angleInFov(gaze, cur_fov.half_width_deg, ball_ang);
                    if (ball_in_cur || wm.ball().posCount() >= kStalePosCountGe) {
                        crit_conflict = false; // ball visibility conflict flag separate
                        if (reject.empty()) reject = "ball_visibility_conflict";
                    }
                }
            }
            // Critical: nearest kickable-threat opponent currently in FOV that would leave
            for (const PlayerObject * opp : wm.opponentsFromSelf()) {
                if (!opp || opp->unum() < 1) continue;
                if (opp->distFromBall() > 3.0) continue;
                const double oang = (opp->pos() - next_pos).th().degree();
                const bool in_cur = angleInFov(gaze, cur_fov.half_width_deg, oang);
                const bool in_dnn = angleInFov(dnn_gaze, dnn_fov.half_width_deg, oang);
                if (in_cur && !in_dnn) {
                    crit_conflict = true;
                    if (reject.empty() || reject == "ball_visibility_conflict")
                        reject = "critical_object_conflict";
                    break;
                }
            }
        }
    }

    const bool episode_first = (carrier != last_logged_carrier_);
    std::ostringstream poss;
    poss << "self-" << carrier << "-" << cycle;

    std::ostringstream oss;
    oss << std::setprecision(9);
    oss << "{\"type\":\"next_pass_dnn_neck_mechanism_probe_v1\""
        << ",\"schema_version\":\"" << kSchemaVersion << "\""
        << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
        << ",\"match_id\":\"" << wm.theirTeamName() << "\""
        << ",\"cycle\":" << cycle
        << ",\"side\":\"" << (wm.ourSide() == LEFT ? "l" : "r") << "\""
        << ",\"self_unum\":" << wm.self().unum()
        << ",\"carrier_unum\":" << carrier
        << ",\"possession_id\":\"" << poss.str() << "\""
        << ",\"episode_first_eligible\":" << (episode_first ? "true" : "false")
        << ",\"decision_stage\":\"handleActionEnd_after_makeCommand\""
        << ",\"neck_override_count\":" << override_count_
        << ",\"final_neck_decision_observed\":" << (final_observed ? "true" : "false")
        << ",\"body_angle\":" << body_now
        << ",\"neck_angle\":" << neck_now
        << ",\"global_face_angle\":" << face_now
        << ",\"view_width\":\"" << viewWidthStr(next_view.type()) << "\""
        << ",\"view_width_deg\":" << view_w
        << ",\"ball_pos\":[" << wm.ball().pos().x << "," << wm.ball().pos().y << "]"
        << ",\"ball_pos_count\":" << wm.ball().posCount()
        << ",\"queued_next_body\":" << next_body.degree()
        << ",\"queued_neck_moment_real\":" << queued_moment
        << ",\"predicted_resulting_neck_angle_real\":" << next_neck
        << ",\"current_action_type\":\"" << last_action_type_ << "\"";
    if (last_target_unum_ > 0) oss << ",\"current_target_unum\":" << last_target_unum_;
    else oss << ",\"current_target_unum\":null";
    if (last_target_point_.isValid())
        oss << ",\"current_target_point\":[" << last_target_point_.x << "," << last_target_point_.y << "]";
    else oss << ",\"current_target_point\":null";
    oss << ",\"current_requested_neck_moment\":" << queued_moment
        << ",\"current_queued_neck_moment\":" << queued_moment
        << ",\"current_resulting_gaze_angle\":" << gaze
        << ",\"current_view_left_bound\":" << cur_fov.left_bound_deg
        << ",\"current_view_right_bound\":" << cur_fov.right_bound_deg
        << ",\"current_decision_module\":\"" << last_module_ << "\""
        << ",\"current_override_source\":\"last_setNeckAction_wins\""
        << ",\"server_max_neck_moment\":" << SP.maxNeckMoment()
        << ",\"server_max_neck_angle\":" << SP.maxNeckAngle()
        << ",\"server_visible_angle\":" << SP.visibleAngle()
        << ",\"model_sha256\":\"" << kModelSha256 << "\"";

    // teammates compact
    oss << ",\"teammates\":[";
    for (int u = 1; u <= 11; ++u) {
        if (u > 1) oss << ',';
        const AbstractPlayerObject * tm = wm.ourPlayer(u);
        if (!tm || tm->unum() < 1) {
            oss << "{\"unum\":" << u << ",\"valid\":false}";
            continue;
        }
        oss << "{\"unum\":" << u
            << ",\"pos\":[" << tm->pos().x << "," << tm->pos().y << "]"
            << ",\"vel\":[" << tm->vel().x << "," << tm->vel().y << "]"
            << ",\"valid\":true"
            << ",\"ghost\":" << (tm->isGhost() ? "true" : "false")
            << ",\"pos_count\":" << tm->posCount()
            << "}";
    }
    oss << "]";

    // DNN block
    oss << ",\"dnn_ok\":" << (dnn.ok ? "true" : "false");
    if (dnn.ok) {
        oss << ",\"probabilities\":[";
        for (int i = 0; i < 12; ++i) {
            if (i) oss << ',';
            oss << dnn.probs[static_cast<size_t>(i)];
        }
        oss << "]"
            << ",\"top1_class\":" << dnn.top1 << ",\"top1_prob\":" << dnn.top1_p
            << ",\"top2_class\":" << dnn.top2 << ",\"top2_prob\":" << dnn.top2_p
            << ",\"top3_class\":" << dnn.top3 << ",\"top3_prob\":" << dnn.top3_p
            << ",\"dnn_target_unum\":" << dnn_target;
    } else {
        oss << ",\"probabilities\":null,\"dnn_target_unum\":null";
    }
    if (dnn_pos.isValid())
        oss << ",\"dnn_target_pos\":[" << dnn_pos.x << "," << dnn_pos.y << "]";
    else
        oss << ",\"dnn_target_pos\":null";
    oss << ",\"dnn_requested_moment\":" << dnn_req
        << ",\"dnn_clamped_moment\":" << dnn_clamped
        << ",\"dnn_resulting_gaze_angle\":" << dnn_gaze
        << ",\"dnn_view_left_bound\":" << dnn_fov.left_bound_deg
        << ",\"dnn_view_right_bound\":" << dnn_fov.right_bound_deg
        << ",\"geometry_feasible\":" << (geom_ok ? "true" : "false")
        << ",\"ball_preserved_in_view\":" << (ball_ok ? "true" : "false")
        << ",\"critical_object_conflict\":" << (crit_conflict ? "true" : "false")
        << ",\"counterfactual_reject_reason\":\"" << reject << "\""
        << ",\"stale_rule\":\"STALE_POS_COUNT_GE_2\""
        << ",\"probe_mutates_commands\":false"
        << "}";

    GameAnalysisLogger::i().appendSupportAnalysisLine(wm, oss.str().c_str());
    last_logged_carrier_ = carrier;
    last_logged_cycle_ = cycle;
}
