#include "next_pass_dnn_shadow.h"

#include "../setting.h"
#include "../data_extractor/DEState.h"
#include "../data_extractor/offensive_data_extractor.h"
#include "../debug/game_analysis_logger.h"
#include "../chain_action/action_chain_holder.h"

#include <CppDNN/DeepNueralNetwork.h>
#include <rcsc/player/intercept_table.h>
#include <rcsc/common/logger.h>

#include <chrono>
#include <cmath>
#include <cstring>
#include <algorithm>
#include <sstream>
#include <iomanip>
#include <cstdlib>

using namespace rcsc;

namespace {

std::string sha256_hex_features(const std::vector<double> & feats) {
    // Lightweight FNV-1a 64-bit over IEEE754 bytes (not cryptographic; labeled feature_hash).
    uint64_t h = 14695981039346656037ull;
    for (double d : feats) {
        uint64_t u;
        static_assert(sizeof(double) == 8, "double");
        std::memcpy(&u, &d, 8);
        for (int i = 0; i < 8; ++i) {
            h ^= (u >> (8 * i)) & 0xff;
            h *= 1099511628211ull;
        }
    }
    std::ostringstream oss;
    oss << std::hex << std::setw(16) << std::setfill('0') << h;
    return oss.str();
}

std::string features_to_hex(const std::vector<double> & feats) {
    std::ostringstream oss;
    for (size_t i = 0; i < feats.size(); ++i) {
        uint64_t u;
        std::memcpy(&u, &feats[i], 8);
        if (i) oss << ',';
        oss << "hex:" << std::hex << std::setw(16) << std::setfill('0') << u;
    }
    return oss.str();
}

bool env_flag_true(const char * name) {
    const char * v = std::getenv(name);
    if (!v) return false;
    return std::strcmp(v, "1") == 0 || std::strcmp(v, "true") == 0 || std::strcmp(v, "TRUE") == 0;
}

} // namespace

NextPassDnnShadow &
NextPassDnnShadow::i()
{
    static NextPassDnnShadow s;
    return s;
}

bool
NextPassDnnShadow::ensureLoaded(const std::string & path)
{
    if (loaded_ && loaded_path_ == path) return true;
    if (net_ == nullptr) {
        net_ = new DeepNueralNetwork();
    }
    auto * net = static_cast<DeepNueralNetwork *>(net_);
    net->mLayers.clear();
    if (!net->ReadFromKeras(path)) {
        return false;
    }
    if (net->mLayers.size() != 4) return false;
    // dims: 128x463, 64x128, 32x64, 12x32
    if (net->mLayers[0].mWeight.rows() != 128 || net->mLayers[0].mWeight.cols() != 463) return false;
    if (net->mLayers[1].mWeight.rows() != 64 || net->mLayers[1].mWeight.cols() != 128) return false;
    if (net->mLayers[2].mWeight.rows() != 32 || net->mLayers[2].mWeight.cols() != 64) return false;
    if (net->mLayers[3].mWeight.rows() != 12 || net->mLayers[3].mWeight.cols() != 32) return false;
    loaded_ = true;
    loaded_path_ = path;
    return true;
}

NextPassDnnShadowResult
NextPassDnnShadow::evaluateFeatures(const std::vector<double> & features,
                                    const std::vector<int> & ignored,
                                    int /*kicker_unum*/)
{
    NextPassDnnShadowResult r;
    if (features.size() != static_cast<size_t>(kFeatureCount)) {
        r.reason = "feature_count_mismatch";
        return r;
    }
    if (!net_) {
        r.reason = "net_null";
        return r;
    }
    auto * net = static_cast<DeepNueralNetwork *>(net_);
    MatrixXd input(kFeatureCount, 1);
    for (int i = 0; i < kFeatureCount; ++i) input(i, 0) = features[static_cast<size_t>(i)];

    const auto t0 = std::chrono::steady_clock::now();
    net->Calculate(input);
    const auto t1 = std::chrono::steady_clock::now();
    r.inference_us = std::chrono::duration<double, std::micro>(t1 - t0).count();

    double sum = 0;
    for (int i = 0; i < kOutputCount; ++i) {
        double p = net->mOutput(i);
        if (!std::isfinite(p)) {
            r.reason = "nan_inf_output";
            return r;
        }
        r.probs[static_cast<size_t>(i)] = p;
        sum += p;
    }
    if (std::fabs(sum - 1.0) > 1e-3) {
        r.reason = "softmax_sum_not_one";
        return r;
    }

    r.no_pass_p = r.probs[0];
    // Production mapping: index 0 excluded; 1..11 = unum
    std::vector<std::pair<double, int>> cand;
    for (int i = 1; i < kOutputCount; ++i) {
        if (std::find(ignored.begin(), ignored.end(), i) != ignored.end()) continue;
        cand.emplace_back(r.probs[static_cast<size_t>(i)], i);
    }
    std::sort(cand.begin(), cand.end(), [](auto & a, auto & b) { return a.first > b.first; });
    if (!cand.empty()) {
        r.top1 = cand[0].second; r.top1_p = cand[0].first;
        r.predicted_receiver = r.top1;
    }
    if (cand.size() > 1) { r.top2 = cand[1].second; r.top2_p = cand[1].first; }
    if (cand.size() > 2) { r.top3 = cand[2].second; r.top3_p = cand[2].first; }

    double ent = 0;
    for (double p : r.probs) {
        if (p > 1e-12) ent -= p * std::log(p);
    }
    r.entropy = ent;
    r.feature_count = features.size();
    r.feature_hash = sha256_hex_features(features);
    r.ignored = ignored;
    r.ok = true;
    r.reason = "ok";
    return r;
}

NextPassDnnShadowResult
NextPassDnnShadow::evaluateWorld(const WorldModel & wm)
{
    NextPassDnnShadowResult r;
    DEState state(wm);
    const int fastest_tm = wm.self().unum();
    const int tm_reach_cycle = wm.interceptTable().selfStep();
    if (!state.updateKicker(fastest_tm, wm.ball().inertiaPoint(tm_reach_cycle))) {
        r.reason = "update_kicker_failed";
        return r;
    }
    std::vector<int> ignored;
    std::ostringstream mask;
    for (int i = 1; i <= 11; ++i) {
        const AbstractPlayerObject * p = wm.ourPlayer(i);
        const bool bad = (p == nullptr || p->unum() < 1 || !p->pos().isValid() || wm.self().unum() == i);
        mask << (bad ? '0' : '1');
        if (bad) ignored.push_back(i);
    }
    auto features = OffensiveDataExtractor::i().get_data(state);
    r = evaluateFeatures(features, ignored, wm.self().unum());
    r.validity_mask = mask.str();
    if (r.ok && hex_events_remaining_ > 0) {
        r.features_copy = features;
        --hex_events_remaining_;
    }
    return r;
}

void
NextPassDnnShadow::maybeLogAfterDecision(PlayerAgent * agent)
{
    if (!agent) return;
    const bool flag = Setting::i()->mNeck->mLogNextPassPredictionDNNShadow
                      || env_flag_true("PV_LOG_NEXT_PASS_PREDICTION_DNN_SHADOW");
    if (!flag) return;
    // Never enable production neck consumer in this task.
    if (Setting::i()->mNeck->mUsePredictionDNN) {
        dlog.addText(Logger::TEAM, "next_pass_dnn_shadow: refusing because UsePredictionDNN=true");
        return;
    }

    const WorldModel & wm = agent->world();
    if (wm.gameMode().type() != GameMode::PlayOn) return;
    if (!wm.self().isKickable() && wm.interceptTable().selfStep() > 3) return;

    // Dedup: at most one eval per carrier every 5 cycles
    const int cycle = wm.time().cycle();
    const int carrier = wm.self().unum();
    if (carrier == last_carrier_ && last_eval_cycle_ >= 0 && cycle - last_eval_cycle_ < 5) return;

    std::string path = Setting::i()->mNeck->mPredictionDNNPath;
    if (path.empty()) {
        path = "data/deep/pass_prediction_yushan_w_fw.txt";
    }
    if (!ensureLoaded(path)) return;

    auto res = evaluateWorld(wm);
    if (!res.ok) return;
    last_eval_cycle_ = cycle;
    last_carrier_ = carrier;

    // Snapshot: decisions already queued on agent; shadow must not alter them.
    std::string body_cmd = "queued_after_role";
    std::string neck_cmd = "queued_after_role";
    std::string view_cmd = "queued_after_role";

    int chain_cat = -1;
    int chain_recv = -1;
    Vector2D chain_target = Vector2D::INVALIDATED;
    const auto & path_chain = ActionChainHolder::i().graph().getAllChain();
    if (!path_chain.empty()) {
        chain_cat = static_cast<int>(path_chain.front().action().category());
        chain_recv = path_chain.front().action().targetPlayerUnum();
        chain_target = path_chain.front().action().targetPoint();
    }

    Vector2D recv_pos = Vector2D::INVALIDATED;
    int recv_pos_count = -1;
    if (res.predicted_receiver >= 1 && res.predicted_receiver <= 11) {
        const AbstractPlayerObject * tm = wm.ourPlayer(res.predicted_receiver);
        if (tm && tm->unum() > 0 && tm->pos().isValid()) {
            recv_pos = tm->pos();
            recv_pos_count = tm->posCount();
        }
    }

    std::ostringstream oss;
    oss << std::setprecision(9);
    oss << "{\"type\":\"next_pass_prediction_dnn_shadow_v1\""
        << ",\"schema_version\":\"next_pass_prediction_dnn_shadow_v1\""
        << ",\"match\":\"" << wm.theirTeamName() << "\""
        << ",\"cycle\":" << cycle
        << ",\"side\":\"" << (wm.ourSide() == LEFT ? "l" : "r") << "\""
        << ",\"playmode\":\"play_on\""
        << ",\"possession_id\":\"self-" << carrier << "-" << cycle << "\""
        << ",\"current_carrier\":" << carrier
        << ",\"self_unum\":" << wm.self().unum()
        << ",\"ball_pos\":[" << wm.ball().pos().x << "," << wm.ball().pos().y << "]"
        << ",\"ball_vel\":[" << wm.ball().vel().x << "," << wm.ball().vel().y << "]"
        << ",\"model_sha256\":\"" << kModelSha256 << "\""
        << ",\"input_schema_version\":\"" << kInputSchemaVersion << "\""
        << ",\"feature_count\":" << res.feature_count
        << ",\"feature_vector_hash\":\"" << res.feature_hash << "\""
        << ",\"validity_mask\":\"" << res.validity_mask << "\""
        << ",\"output_mapping_version\":\"" << kOutputMappingVersion << "\""
        << ",\"probabilities\":[";
    for (int i = 0; i < 12; ++i) {
        if (i) oss << ',';
        oss << res.probs[static_cast<size_t>(i)];
    }
    oss << "]"
        << ",\"top1_class\":" << res.top1 << ",\"top1_prob\":" << res.top1_p
        << ",\"top2_class\":" << res.top2 << ",\"top2_prob\":" << res.top2_p
        << ",\"top3_class\":" << res.top3 << ",\"top3_prob\":" << res.top3_p
        << ",\"entropy\":" << res.entropy
        << ",\"no_pass_probability\":" << res.no_pass_p
        << ",\"predicted_receiver\":" << res.predicted_receiver;
    if (recv_pos.isValid()) {
        oss << ",\"receiver_position\":[" << recv_pos.x << "," << recv_pos.y << "]"
            << ",\"receiver_pos_count\":" << recv_pos_count;
    } else {
        oss << ",\"receiver_position\":null,\"receiver_pos_count\":null";
    }
    oss << ",\"current_neck_target\":null"
        << ",\"dnn_would_change_neck\":null"
        << ",\"chain_selected_action\":" << chain_cat
        << ",\"chain_selected_receiver\":" << chain_recv;
    if (chain_target.isValid()) {
        oss << ",\"chain_selected_target\":[" << chain_target.x << "," << chain_target.y << "]";
    } else {
        oss << ",\"chain_selected_target\":null";
    }
    oss << ",\"body_command\":\"" << body_cmd << "\""
        << ",\"neck_command\":\"" << neck_cmd << "\""
        << ",\"view_command\":\"" << view_cmd << "\""
        << ",\"inference_time_us\":" << res.inference_us
        << ",\"shadow_isolation\":\"private_DeepNueralNetwork_no_setNeck_no_UsePredictionDNN\"";
    if (!res.features_copy.empty()) {
        oss << ",\"features_hex\":\"" << features_to_hex(res.features_copy) << "\"";
    }
    oss << "}";

    GameAnalysisLogger::i().appendSupportAnalysisLine(wm, oss.str().c_str());
}
