#include "next_pass_dnn_neck_randomized_pilot.h"
#include "next_pass_predictor.h"

#include "../setting.h"
#include "../debug/game_analysis_logger.h"
#include "../chain_action/action_chain_holder.h"
#include "../chain_action/cooperative_action.h"

#include <rcsc/common/server_param.h>
#include <rcsc/player/intercept_table.h>

#include "rapidjson/document.h"
#include "rapidjson/stringbuffer.h"
#include "rapidjson/writer.h"

#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cmath>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <iomanip>
#include <unordered_set>
#include <vector>
#include <ctime>

using namespace rcsc;
using next_pass_dnn_neck_actuation::PureNeckResult;
using next_pass_dnn_neck_actuation::OfferDecision;
using next_pass_dnn_neck_actuation::angleInFov;
using next_pass_dnn_neck_randomized_pilot::kProtocolSha256;
using next_pass_dnn_neck_randomized_pilot::kPlanSha256;
using next_pass_dnn_neck_randomized_pilot::kTreatment;
using next_pass_dnn_neck_randomized_pilot::kControl;
using next_pass_dnn_neck_randomized_pilot::kPrimaryWindow;
using next_pass_dnn_neck_randomized_pilot::kWashout;
using next_pass_dnn_neck_randomized_pilot::kStalePosCountGe;
using next_pass_dnn_neck_randomized_pilot::kPlanLen;
using next_pass_dnn_neck_randomized_pilot::kSchemaVersion;

namespace {

bool envTrue(const char * name) {
    const char * v = std::getenv(name);
    if (!v) return false;
    return std::strcmp(v, "1") == 0 || std::strcmp(v, "true") == 0 || std::strcmp(v, "TRUE") == 0;
}

std::string envOr(const char * name, const std::string & fallback = "") {
    const char * v = std::getenv(name);
    if (v && v[0]) return std::string(v);
    return fallback;
}

struct FileLock {
    int fd_ = -1;
    bool ok_ = false;
    explicit FileLock(const std::string & path) {
        fd_ = ::open(path.c_str(), O_RDWR | O_CREAT, 0666);
        if (fd_ < 0) return;
        if (::flock(fd_, LOCK_EX) != 0) {
            ::close(fd_);
            fd_ = -1;
            return;
        }
        ok_ = true;
    }
    ~FileLock() {
        if (fd_ >= 0) {
            ::flock(fd_, LOCK_UN);
            ::close(fd_);
        }
    }
    bool ok() const { return ok_; }
};

bool appendLineFsync(const std::string & path, const std::string & line) {
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_APPEND, 0666);
    if (fd < 0) return false;
    const std::string out = line + "\n";
    const ssize_t n = ::write(fd, out.data(), out.size());
    if (n != static_cast<ssize_t>(out.size())) {
        ::close(fd);
        return false;
    }
    ::fsync(fd);
    ::close(fd);
    return true;
}

bool atomicWrite(const std::string & path, const std::string & content) {
    const std::string tmp = path + ".tmp";
    int fd = ::open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) return false;
    const ssize_t n = ::write(fd, content.data(), content.size());
    if (n != static_cast<ssize_t>(content.size())) {
        ::close(fd);
        return false;
    }
    ::fsync(fd);
    ::close(fd);
    return ::rename(tmp.c_str(), path.c_str()) == 0;
}

struct OpenTrial {
    int global_trial_id = -1;
    int trial_index = -1;
    std::string arm;
    std::string possession_id;
    int carrier = -1;
    int enroll_cycle = -1;
    int dnn_unum = -1;
    int age_at_enroll = -1;
    bool resolved = false;
    bool offered = false;
    bool selected = false;
    bool applied = false;
    bool contamination = false;
    std::string primary = "PENDING";
    std::string fail_reason;
    bool manip_fresh = false;
    bool manip_done = false;
};

struct Runtime {
    bool loaded = false;
    bool fail_closed = false;
    std::string fail_reason;
    std::vector<std::string> sequence;
    std::string plan_path;
    std::string ledger_dir;
    std::string run_id;
    std::string match_id;
    std::string plan_sha;

    int streak_carrier = -1;
    int streak_start = -1;
    int last_cycle = -1;
    std::unordered_set<std::string> possession_latched;
    int last_enroll_cycle = -100000;
    std::string last_enroll_possession;
    bool last_enroll_poss_changed = true;

    OpenTrial open;
    bool has_open = false;
};

Runtime & rt() {
    static Runtime R;
    return R;
}

bool loadPlan(Runtime & R) {
    std::ifstream in(R.plan_path.c_str());
    if (!in) {
        R.fail_reason = "plan_missing";
        return false;
    }
    std::stringstream ss; ss << in.rdbuf();
    rapidjson::Document doc;
    doc.Parse(ss.str().c_str());
    if (doc.HasParseError() || !doc.IsObject() || !doc.HasMember("arms") || !doc["arms"].IsArray()) {
        R.fail_reason = "plan_parse";
        return false;
    }
    R.sequence.clear();
    for (auto & v : doc["arms"].GetArray()) {
        if (!v.IsString()) {
            R.fail_reason = "plan_arm_type";
            return false;
        }
        R.sequence.emplace_back(v.GetString());
    }
    if (static_cast<int>(R.sequence.size()) != kPlanLen) {
        R.fail_reason = "plan_len";
        return false;
    }
    R.plan_sha = kPlanSha256;
    return true;
}

void ensureInit() {
    Runtime & R = rt();
    if (R.loaded) return;
    R.loaded = true;
    R.plan_path = envOr("PV_NECK_PILOT_PLAN_PATH");
    R.ledger_dir = envOr("PV_NECK_PILOT_LEDGER_PATH");
    R.run_id = envOr("PV_NECK_PILOT_RUN_ID");
    R.match_id = envOr("PV_NECK_PILOT_MATCH_ID");
    if (R.plan_path.empty() || R.ledger_dir.empty() || R.run_id.empty()) {
        R.fail_closed = true;
        R.fail_reason = "pilot_paths_missing";
        return;
    }
    ::mkdir(R.ledger_dir.c_str(), 0775);
    if (!loadPlan(R)) {
        R.fail_closed = true;
        return;
    }
}

OfferDecision evaluateEligibility(PlayerAgent * agent,
                                  const PureNeckResult & control,
                                  const Vector2D & self_pos,
                                  double next_view_width) {
    OfferDecision d;
    if (!agent) {
        d.blocked = true;
        d.block_reason = "no_agent";
        return d;
    }
    if (Setting::i()->mNeck->mUsePredictionDNN) {
        d.blocked = true;
        d.block_reason = "UsePredictionDNN_true_refuse";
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

    Runtime & R = rt();
    if (carrier != R.streak_carrier || R.last_cycle < 0 || cycle - R.last_cycle > 8) {
        if (R.has_open && !R.open.resolved
            && R.open.possession_id == (std::to_string(R.streak_carrier) + "|" + std::to_string(R.streak_start))) {
            // possession change while trial open — resolved in onCycle
        }
        if (!R.last_enroll_possession.empty()
            && R.last_enroll_possession != (std::to_string(carrier) + "|" + std::to_string(cycle))) {
            // streak restart implies possession identity change for latch purposes
        }
        R.streak_carrier = carrier;
        R.streak_start = cycle;
    }
    R.last_cycle = cycle;
    d.possession_id = std::to_string(carrier) + "|" + std::to_string(R.streak_start);

    if (R.possession_latched.count(d.possession_id)) {
        d.blocked = true;
        d.block_reason = "possession_latched";
        d.latched = true;
        return d;
    }

    // Washout: need possession change AND >=15 cycles since last enrollment.
    if (R.last_enroll_cycle > -100000) {
        const bool poss_changed = (d.possession_id != R.last_enroll_possession);
        if (!(poss_changed && (cycle - R.last_enroll_cycle) >= kWashout)) {
            d.blocked = true;
            d.block_reason = poss_changed ? "washout_cycles" : "washout_same_possession";
            return d;
        }
    }
    if (R.has_open && !R.open.resolved) {
        d.blocked = true;
        d.block_reason = "primary_window_open";
        return d;
    }

    std::string & path_ref = Setting::i()->mNeck->mPredictionDNNPath;
    const bool path_was_empty = path_ref.empty();
    if (path_was_empty) path_ref = "data/deep/pass_prediction_yushan_w_fw.txt";
    const int top = NextPassPredictor().next_receiver(wm);
    if (path_was_empty) path_ref.clear();
    if (top < 1 || top > 11) {
        d.blocked = true;
        d.block_reason = "no_pass_or_class0";
        return d;
    }
    const AbstractPlayerObject * tm = wm.ourPlayer(top);
    if (!tm || tm->unum() < 1 || !tm->pos().isValid()) {
        d.blocked = true;
        d.block_reason = "target_invalid";
        return d;
    }
    if (tm->isGhost()) {
        d.blocked = true;
        d.block_reason = "target_ghost";
        return d;
    }
    d.dnn_unum = top;
    d.dnn_pos = tm->pos();

    const double half = next_view_width * 0.5;
    const double ang = (d.dnn_pos - self_pos).th().degree();
    const bool in_control_fov = control.valid && angleInFov(control.gaze_deg, half, ang);
    if (in_control_fov) {
        d.blocked = true;
        d.block_reason = "already_in_control_fov";
        return d;
    }
    if (tm->posCount() < kStalePosCountGe) {
        d.blocked = true;
        d.block_reason = "target_fresh";
        return d;
    }
    const AngleDeg body = agent->effector().queuedNextMyBody();
    const double rel = (AngleDeg(ang) - body).degree();
    if (std::fabs(rel) > 90.0) {
        d.blocked = true;
        d.block_reason = "neck_geometry_infeasible";
        return d;
    }
    if (wm.ball().posValid()) {
        const Vector2D ball_next = wm.ball().pos() + wm.ball().vel();
        const double ball_ang = (ball_next - self_pos).th().degree();
        const bool ball_ok = angleInFov(ang, half, ball_ang);
        if (!ball_ok && (wm.ball().posCount() >= kStalePosCountGe
                         || (control.valid && angleInFov(control.gaze_deg, half, ball_ang)))) {
            d.blocked = true;
            d.block_reason = "ball_visibility_conflict";
            return d;
        }
    }
    for (const PlayerObject * opp : wm.opponentsFromBall()) {
        if (!opp || opp->unum() < 1) continue;
        if (opp->distFromBall() > 3.0) break;
        const double oang = (opp->pos() - self_pos).th().degree();
        const bool in_cur = control.valid && angleInFov(control.gaze_deg, half, oang);
        const bool in_dnn = angleInFov(ang, half, oang);
        if (in_cur && !in_dnn) {
            d.blocked = true;
            d.block_reason = "critical_object_conflict";
            return d;
        }
    }
    d.eligible = true;
    return d;
}

struct EnrollResult {
    bool enrolled = false;
    bool failed_closed = false;
    bool ineligible = false;
    std::string fail_reason;
    int global_trial_id = -1;
    int trial_index = -1;
    std::string arm;
};

EnrollResult tryEnroll(const WorldModel & wm, const OfferDecision & elig) {
    EnrollResult out;
    ensureInit();
    Runtime & R = rt();
    if (R.fail_closed) {
        out.failed_closed = true;
        out.fail_reason = R.fail_reason;
        return out;
    }
    const int cycle = wm.time().cycle();
    const std::string lock_path = R.ledger_dir + "/ledger.lock";
    const std::string events_path = R.ledger_dir + "/ledger_events.jsonl";
    const std::string header_path = R.ledger_dir + "/ledger_header.json";
    FileLock lock(lock_path);
    if (!lock.ok()) {
        out.failed_closed = true;
        out.fail_reason = "ledger_lock_failed";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    // Duplicate possession enrollment
    {
        std::ifstream ein(events_path.c_str());
        std::string line;
        while (ein && std::getline(ein, line)) {
            rapidjson::Document doc;
            doc.Parse(line.c_str());
            if (doc.HasParseError() || !doc.IsObject()) continue;
            if (!doc.HasMember("status") || std::strcmp(doc["status"].GetString(), "ENROLLED") != 0)
                continue;
            if (doc.HasMember("possession_id")
                && elig.possession_id == doc["possession_id"].GetString()
                && doc.HasMember("match")
                && R.match_id == doc["match"].GetString()) {
                out.ineligible = true;
                out.fail_reason = "possession_already_enrolled";
                R.possession_latched.insert(elig.possession_id);
                return out;
            }
        }
    }

    // Cross-process washout / open window (same match)
    {
        std::ifstream ein(events_path.c_str());
        std::string line;
        while (ein && std::getline(ein, line)) {
            rapidjson::Document doc;
            doc.Parse(line.c_str());
            if (doc.HasParseError() || !doc.IsObject()) continue;
            if (!doc.HasMember("status") || std::strcmp(doc["status"].GetString(), "ENROLLED") != 0)
                continue;
            if (doc.HasMember("match") && R.match_id != doc["match"].GetString())
                continue;
            if (!doc.HasMember("cycle")) continue;
            const int elig_c = doc["cycle"].GetInt();
            if (cycle <= elig_c + kPrimaryWindow) {
                out.ineligible = true;
                out.fail_reason = "primary_window_open_ledger";
                return out;
            }
            const std::string pid = doc.HasMember("possession_id") ? doc["possession_id"].GetString() : "";
            if (!(elig.possession_id != pid && (cycle - elig_c) >= kWashout)) {
                out.ineligible = true;
                out.fail_reason = "washout_ledger";
                return out;
            }
        }
    }

    std::ifstream hin(header_path.c_str());
    if (!hin) {
        out.failed_closed = true;
        out.fail_reason = "ledger_header_missing";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }
    std::stringstream hss; hss << hin.rdbuf();
    rapidjson::Document hdoc;
    hdoc.Parse(hss.str().c_str());
    if (hdoc.HasParseError() || !hdoc.IsObject()) {
        out.failed_closed = true;
        out.fail_reason = "ledger_header_parse";
        return out;
    }
    if (!hdoc.HasMember("plan_sha256")
        || kPlanSha256 != std::string(hdoc["plan_sha256"].GetString())) {
        out.failed_closed = true;
        out.fail_reason = "plan_hash_mismatch";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }
    if (!hdoc.HasMember("run_id") || R.run_id != hdoc["run_id"].GetString()) {
        out.failed_closed = true;
        out.fail_reason = "run_id_mismatch";
        return out;
    }
    if (!hdoc.HasMember("protocol_sha256")
        || kProtocolSha256 != std::string(hdoc["protocol_sha256"].GetString())) {
        out.failed_closed = true;
        out.fail_reason = "protocol_hash_mismatch";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    int idx = hdoc["next_trial_index"].GetInt();
    // recover from events
    {
        std::ifstream ein(events_path.c_str());
        std::string line;
        int max_i = -1;
        while (ein && std::getline(ein, line)) {
            rapidjson::Document doc;
            doc.Parse(line.c_str());
            if (doc.HasParseError() || !doc.IsObject()) continue;
            if (!doc.HasMember("status") || std::strcmp(doc["status"].GetString(), "ENROLLED") != 0)
                continue;
            if (doc.HasMember("trial_index"))
                max_i = std::max(max_i, doc["trial_index"].GetInt());
        }
        if (max_i + 1 > idx) idx = max_i + 1;
        if (hdoc["next_trial_index"].GetInt() > idx) {
            out.failed_closed = true;
            out.fail_reason = "index_skip";
            R.fail_closed = true;
            R.fail_reason = out.fail_reason;
            return out;
        }
    }
    if (idx < 0 || idx >= kPlanLen) {
        out.failed_closed = true;
        out.fail_reason = "PLAN_EXHAUSTED";
        return out;
    }
    const std::string & arm = R.sequence[idx];

    // Pre-randomization snapshot already held in elig; enroll then reveal.
    rapidjson::StringBuffer buffer;
    rapidjson::Writer<rapidjson::StringBuffer> writer(buffer);
    writer.StartObject();
    writer.Key("type"); writer.String("next_pass_dnn_neck_pilot_enroll_v1");
    writer.Key("status"); writer.String("ENROLLED");
    writer.Key("global_trial_id"); writer.Int(idx);
    writer.Key("trial_index"); writer.Int(idx);
    writer.Key("arm"); writer.String(arm.c_str());
    writer.Key("match"); writer.String(R.match_id.c_str());
    writer.Key("cycle"); writer.Int(cycle);
    writer.Key("unum"); writer.Int(wm.self().unum());
    writer.Key("possession_id"); writer.String(elig.possession_id.c_str());
    writer.Key("dnn_target_unum"); writer.Int(elig.dnn_unum);
    writer.Key("plan_sha256"); writer.String(next_pass_dnn_neck_randomized_pilot::kPlanSha256);
    writer.Key("protocol_sha256"); writer.String(next_pass_dnn_neck_randomized_pilot::kProtocolSha256);
    writer.Key("run_id"); writer.String(R.run_id.c_str());
    writer.Key("timestamp_unix"); writer.Int(static_cast<int>(::time(nullptr)));
    writer.Key("primary_status"); writer.String("PENDING");
    writer.Key("pre_arm_blind"); writer.Bool(true);
    writer.EndObject();

    if (!appendLineFsync(events_path, buffer.GetString())) {
        out.failed_closed = true;
        out.fail_reason = "enroll_fsync_failed";
        R.fail_closed = true;
        R.fail_reason = out.fail_reason;
        return out;
    }

    hdoc["next_trial_index"].SetInt(idx + 1);
    rapidjson::StringBuffer hb;
    rapidjson::Writer<rapidjson::StringBuffer> hw(hb);
    hdoc.Accept(hw);
    atomicWrite(header_path, std::string(hb.GetString()) + "\n");

    R.possession_latched.insert(elig.possession_id);
    R.last_enroll_cycle = cycle;
    R.last_enroll_possession = elig.possession_id;
    R.last_enroll_poss_changed = false;

    out.enrolled = true;
    out.global_trial_id = idx;
    out.trial_index = idx;
    out.arm = arm;
    return out;
}

void logJsonl(const WorldModel & wm, const std::string & json) {
    GameAnalysisLogger::i().appendSupportAnalysisLine(wm, json.c_str());
}

void resolvePrimary(PlayerAgent * agent, const char * status, const char * reason) {
    Runtime & R = rt();
    if (!R.has_open || R.open.resolved) return;
    R.open.resolved = true;
    R.open.primary = status;
    R.open.fail_reason = reason ? reason : "";

    const WorldModel & wm = agent->world();
    std::ostringstream oss;
    oss << "{\"type\":\"next_pass_dnn_neck_pilot_primary_v1\""
        << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
        << ",\"run_id\":\"" << R.run_id << "\""
        << ",\"match\":\"" << R.match_id << "\""
        << ",\"trial_index\":" << R.open.trial_index
        << ",\"arm\":\"" << R.open.arm << "\""
        << ",\"possession_id\":\"" << R.open.possession_id << "\""
        << ",\"enroll_cycle\":" << R.open.enroll_cycle
        << ",\"resolve_cycle\":" << wm.time().cycle()
        << ",\"primary\":\"" << R.open.primary << "\""
        << ",\"fail_reason\":\"" << R.open.fail_reason << "\""
        << ",\"offered\":" << (R.open.offered ? "true" : "false")
        << ",\"selected\":" << (R.open.selected ? "true" : "false")
        << ",\"applied\":" << (R.open.applied ? "true" : "false")
        << ",\"contamination\":" << (R.open.contamination ? "true" : "false")
        << ",\"manip_fresh\":" << (R.open.manip_fresh ? "true" : "false")
        << ",\"dnn_target_unum\":" << R.open.dnn_unum
        << "}";
    logJsonl(wm, oss.str());

    // Append outcome to ledger (ITT missing stays if crash before this)
    const std::string events_path = R.ledger_dir + "/ledger_events.jsonl";
    const std::string lock_path = R.ledger_dir + "/ledger.lock";
    FileLock lock(lock_path);
    if (lock.ok()) {
        rapidjson::StringBuffer buffer;
        rapidjson::Writer<rapidjson::StringBuffer> w(buffer);
        w.StartObject();
        w.Key("type"); w.String("OUTCOME");
        w.Key("status"); w.String("OUTCOME");
        w.Key("trial_index"); w.Int(R.open.trial_index);
        w.Key("arm"); w.String(R.open.arm.c_str());
        w.Key("match"); w.String(R.match_id.c_str());
        w.Key("primary"); w.String(R.open.primary.c_str());
        w.Key("fail_reason"); w.String(R.open.fail_reason.c_str());
        w.Key("resolve_cycle"); w.Int(wm.time().cycle());
        w.Key("run_id"); w.String(R.run_id.c_str());
        w.EndObject();
        appendLineFsync(events_path, buffer.GetString());
    }
}

std::string classifyBody(const WorldModel & wm, int * receiver_out, int * recv_age_out) {
    if (receiver_out) *receiver_out = -1;
    if (recv_age_out) *recv_age_out = -1;
    if (!wm.self().isKickable()) return "no_kickable";
    const ActionChainGraph & graph = ActionChainHolder::i().graph();
    if (graph.getAllChain().empty()) return "hold";
    const CooperativeAction & act = graph.getFirstAction();
    switch (act.category()) {
    case CooperativeAction::Pass: {
        const int ru = act.targetPlayerUnum();
        if (receiver_out) *receiver_out = ru;
        if (ru >= 1 && ru <= 11) {
            const AbstractPlayerObject * tm = wm.ourPlayer(ru);
            if (tm && tm->unum() >= 1) {
                if (recv_age_out) *recv_age_out = tm->posCount();
                return "pass";
            }
        }
        return "kick_no_receiver";
    }
    case CooperativeAction::Shoot:
        return "shoot";
    case CooperativeAction::Dribble:
        return "dribble";
    case CooperativeAction::Hold:
        return "hold";
    default:
        return "other";
    }
}

bool possessionLost(const WorldModel & wm, int carrier) {
    if (wm.gameMode().type() != GameMode::PlayOn) return true;
    if (wm.kickableOpponent()) return true;
    if (wm.kickableTeammate() && !wm.self().isKickable()
        && wm.self().unum() == carrier) {
        // teammate took ball — possession changed (failure for enrolled carrier pass)
        return true;
    }
    const int our = wm.interceptTable().teammateStep();
    const int their = wm.interceptTable().opponentStep();
    if (!wm.self().isKickable() && their <= our && their <= 2) return true;
    return false;
}

} // namespace

namespace next_pass_dnn_neck_randomized_pilot {

bool pilotEnabled() {
    if (envTrue("PV_USE_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT")) return true;
    return Setting::i() && Setting::i()->mNeck
           && Setting::i()->mNeck->mUseNextPassDNNNeckRandomizedPilot;
}

bool logEnabled() {
    if (envTrue("PV_LOG_NEXT_PASS_DNN_NECK_RANDOMIZED_PILOT")) return true;
    return Setting::i() && Setting::i()->mNeck
           && Setting::i()->mNeck->mLogNextPassDNNNeckRandomizedPilot;
}

void onCycle(PlayerAgent * agent) {
    if (!pilotEnabled() || !agent) return;
    ensureInit();
    Runtime & R = rt();
    if (R.fail_closed || !R.has_open || R.open.resolved) return;

    const WorldModel & wm = agent->world();
    const int cycle = wm.time().cycle();
    if (wm.self().unum() != R.open.carrier) return;

    // Manipulation check t+1..t+3
    if (!R.open.manip_done && cycle > R.open.enroll_cycle
        && cycle <= R.open.enroll_cycle + 3) {
        const AbstractPlayerObject * tm = wm.ourPlayer(R.open.dnn_unum);
        if (tm && tm->unum() >= 1) {
            if (tm->posCount() <= 1 || tm->posCount() < R.open.age_at_enroll) {
                R.open.manip_fresh = true;
                R.open.manip_done = true;
            } else if (cycle >= R.open.enroll_cycle + 3) {
                R.open.manip_done = true;
            }
        }
    } else if (!R.open.manip_done && cycle > R.open.enroll_cycle + 3) {
        R.open.manip_done = true;
    }

    // Track possession change for washout
    const std::string cur_poss = std::to_string(wm.self().unum()) + "|"
        + std::to_string(R.streak_start);
    if (cur_poss != R.open.possession_id) {
        R.last_enroll_poss_changed = true;
    }

    int recv = -1, age = -1;
    const std::string body = classifyBody(wm, &recv, &age);
    if (body == "pass") {
        if (age >= 0 && age <= 1) {
            resolvePrimary(agent, "SUCCESS", "fresh_targeted_pass");
        } else {
            resolvePrimary(agent, "FAILURE", "stale_pass");
        }
        return;
    }
    if (body == "shoot") {
        resolvePrimary(agent, "FAILURE", "shoot");
        return;
    }
    if (body == "dribble") {
        resolvePrimary(agent, "FAILURE", "dribble");
        return;
    }
    if (possessionLost(wm, R.open.carrier)) {
        resolvePrimary(agent, "FAILURE", "possession_lost");
        return;
    }
    if (cycle >= R.open.enroll_cycle + kPrimaryWindow) {
        if (body == "hold" || body == "no_kickable" || body == "other" || body == "kick_no_receiver") {
            resolvePrimary(agent, "FAILURE", "no_pass_in_window");
        } else {
            resolvePrimary(agent, "FAILURE", "no_pass_in_window");
        }
    }
}

bool maybeOfferCandidate(PlayerAgent * agent,
                         const PureNeckResult & control,
                         const Vector2D & self_pos,
                         double next_view_width,
                         OfferDecision * offer_out) {
    OfferDecision empty;
    if (offer_out) *offer_out = empty;
    if (!pilotEnabled() || !agent) return false;
    ensureInit();
    Runtime & R = rt();
    if (R.fail_closed) return false;

    onCycle(agent);

    // 1) eligibility without knowing arm
    OfferDecision elig = evaluateEligibility(agent, control, self_pos, next_view_width);
    if (offer_out) *offer_out = elig;
    if (!elig.eligible) return false;

    // 2) pre-randomization snapshot (logged blind)
    const WorldModel & wm = agent->world();
    {
        std::ostringstream oss;
        oss << "{\"type\":\"next_pass_dnn_neck_pilot_presnap_v1\""
            << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
            << ",\"cycle\":" << wm.time().cycle()
            << ",\"unum\":" << wm.self().unum()
            << ",\"possession_id\":\"" << elig.possession_id << "\""
            << ",\"dnn_target_unum\":" << elig.dnn_unum
            << ",\"arm_known\":false"
            << ",\"eligible\":true"
            << "}";
        if (logEnabled()) logJsonl(wm, oss.str());
    }

    // 3-5) atomic enroll + reveal
    EnrollResult er = tryEnroll(wm, elig);
    if (!er.enrolled) {
        if (offer_out) {
            offer_out->blocked = true;
            offer_out->block_reason = er.fail_reason;
            offer_out->eligible = false;
        }
        return false;
    }

    const AbstractPlayerObject * tm = wm.ourPlayer(elig.dnn_unum);
    OpenTrial ot;
    ot.global_trial_id = er.global_trial_id;
    ot.trial_index = er.trial_index;
    ot.arm = er.arm;
    ot.possession_id = elig.possession_id;
    ot.carrier = wm.self().unum();
    ot.enroll_cycle = wm.time().cycle();
    ot.dnn_unum = elig.dnn_unum;
    ot.age_at_enroll = tm ? tm->posCount() : -1;
    R.open = ot;
    R.has_open = true;

    if (offer_out) {
        offer_out->eligible = true;
        offer_out->possession_id = elig.possession_id;
        offer_out->dnn_unum = elig.dnn_unum;
        offer_out->dnn_pos = elig.dnn_pos;
        offer_out->latched = true;
    }

    // 6) apply treatment or control
    if (er.arm == kTreatment) {
        if (offer_out) offer_out->offered = true;
        R.open.offered = true;
        return true; // caller inserts candidate
    }
    // CONTROL: shadow only
    if (offer_out) {
        offer_out->offered = false;
        offer_out->block_reason = "CONTROL_SHADOW_NO_OFFER";
    }
    return false;
}

void afterNeckDecision(PlayerAgent * agent,
                       const PureNeckResult & control,
                       const PureNeckResult & treated,
                       const OfferDecision & offer,
                       bool offered,
                       bool selected,
                       bool applied,
                       const char * body_before,
                       const char * body_after,
                       const char * view_fp) {
    if (!pilotEnabled() || !agent) return;
    Runtime & R = rt();
    if (!R.has_open || R.open.resolved) {
        // still log if we just enrolled this cycle
    }
    const WorldModel & wm = agent->world();
    if (R.has_open && !R.open.resolved
        && wm.time().cycle() == R.open.enroll_cycle
        && wm.self().unum() == R.open.carrier) {
        R.open.offered = offered;
        R.open.selected = selected;
        R.open.applied = applied;
        if (R.open.arm == kControl && (offered || applied)) {
            R.open.contamination = true;
        }
    }

    if (!logEnabled()) return;
    std::ostringstream oss;
    oss << std::setprecision(9);
    oss << "{\"type\":\"next_pass_dnn_neck_pilot_cycle_v1\""
        << ",\"schema_version\":\"" << kSchemaVersion << "\""
        << ",\"protocol_sha256\":\"" << kProtocolSha256 << "\""
        << ",\"plan_sha256\":\"" << kPlanSha256 << "\""
        << ",\"run_id\":\"" << R.run_id << "\""
        << ",\"match\":\"" << R.match_id << "\""
        << ",\"cycle\":" << wm.time().cycle()
        << ",\"unum\":" << wm.self().unum()
        << ",\"possession_id\":\"" << offer.possession_id << "\""
        << ",\"trial_index\":" << (R.has_open ? R.open.trial_index : -1)
        << ",\"arm\":\"" << (R.has_open ? R.open.arm : "") << "\""
        << ",\"eligible\":" << (offer.eligible ? "true" : "false")
        << ",\"offered\":" << (offered ? "true" : "false")
        << ",\"selected\":" << (selected ? "true" : "false")
        << ",\"applied\":" << (applied ? "true" : "false")
        << ",\"block_reason\":\"" << offer.block_reason << "\""
        << ",\"dnn_target_unum\":" << offer.dnn_unum
        << ",\"control_gaze\":" << control.gaze_deg
        << ",\"treated_gaze\":" << treated.gaze_deg
        << ",\"body_fp_before\":\"" << (body_before ? body_before : "") << "\""
        << ",\"body_fp_after\":\"" << (body_after ? body_after : "") << "\""
        << ",\"view_fp\":\"" << (view_fp ? view_fp : "") << "\""
        << ",\"body_unchanged\":"
        << ((body_before && body_after && std::strcmp(body_before, body_after) == 0) ? "true" : "false")
        << ",\"SoccerIntention_from_feature\":false"
        << ",\"contamination\":"
        << ((R.has_open && R.open.contamination) ? "true" : "false")
        << "}";
    logJsonl(wm, oss.str());
}

} // namespace next_pass_dnn_neck_randomized_pilot
