// Isolated next-pass DNN shadow (neck observation only). Does not mutate neck/body/view/Chain.
#ifndef SRC_NEXT_PASS_DNN_SHADOW_H
#define SRC_NEXT_PASS_DNN_SHADOW_H

#include <rcsc/player/player_agent.h>
#include <string>
#include <vector>
#include <array>

struct NextPassDnnShadowResult {
    bool ok = false;
    std::string reason;
    std::array<double, 12> probs{};
    int top1 = -1;
    int top2 = -1;
    int top3 = -1;
    double top1_p = 0;
    double top2_p = 0;
    double top3_p = 0;
    double entropy = 0;
    double no_pass_p = 0;
    int predicted_receiver = 0;
    double inference_us = 0;
    std::size_t feature_count = 0;
    std::string feature_hash;
    std::vector<double> features_copy; // filled only for first N valid events
    std::vector<int> ignored;
    std::string validity_mask;
};

class NextPassDnnShadow {
public:
    static NextPassDnnShadow & i();

    // Production parser + evaluator on a private network instance (not NextPassPredictor::pass_prediction).
    bool ensureLoaded(const std::string & path);
    NextPassDnnShadowResult evaluateFeatures(const std::vector<double> & features,
                                            const std::vector<int> & ignored,
                                            int kicker_unum);

    // Builds features with production OffensiveDataExtractor; never calls setNeck/setBody.
    NextPassDnnShadowResult evaluateWorld(const rcsc::WorldModel & wm);

    // Runtime hook: log-only if flag/env enabled. Must be called AFTER body/neck/view/comm decisions.
    void maybeLogAfterDecision(rcsc::PlayerAgent * agent);

    static constexpr const char * kModelSha256 =
        "21817c0fcaaba91381174633f927ace75b0f10ee2ee62007660ca4e8478a19a2";
    static constexpr const char * kInputSchemaVersion = "ode_pass_prediction_yushan_w_fw_v1";
    static constexpr const char * kOutputMappingVersion = "next_pass_predictor_predict_pass_v1";
    static constexpr int kFeatureCount = 463;
    static constexpr int kOutputCount = 12;

private:
    NextPassDnnShadow() = default;
    bool loaded_ = false;
    std::string loaded_path_;
    void * net_ = nullptr; // DeepNueralNetwork* type-erased in cpp
    int hex_events_remaining_ = 100;
    int last_eval_cycle_ = -1;
    int last_carrier_ = -1;
};

#endif
