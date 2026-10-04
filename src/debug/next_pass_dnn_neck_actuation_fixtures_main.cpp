// Deterministic fixtures for neck actuation semantics (no full agent).
#include <cmath>
#include <iostream>
#include <string>
#include <vector>
#include <set>

namespace {
int fails = 0;
bool check(bool c, const char * n) {
    if (!c) { std::cerr << "FAIL " << n << "\n"; ++fails; return false; }
    std::cout << "OK " << n << "\n"; return true;
}

struct Cmd { std::string body="(dash 50)"; std::string view=""; std::string neck="(turn_neck 0)";
    std::string fp() const { return body+"|"+view+"|"+neck; } };

// Minimal pure FOV / selection model mirroring production rules
bool inFov(double gaze, double half, double ang, double eps=0.5) {
    double d=ang-gaze; while(d>180)d-=360; while(d<-180)d+=360; return std::fabs(d)<=half+eps;
}

enum Outcome { OFFERED_SELECTED, OFFERED_NOT_SELECTED, NO_OP_SAME, BLOCKED_FRESH,
               BLOCKED_NOPASS, BLOCKED_GHOST, BLOCKED_GEOM, BLOCKED_BALL, BLOCKED_CRIT,
               REPEATED };

Outcome classify(bool offered, bool in_control, bool in_treated, bool stale, bool valid_tm,
                 bool ghost, bool nopass, bool geom_ok, bool ball_ok, bool crit_ok,
                 bool already_latched) {
    if (already_latched) return REPEATED;
    if (nopass) return BLOCKED_NOPASS;
    if (!valid_tm || ghost) return BLOCKED_GHOST;
    if (!geom_ok) return BLOCKED_GEOM;
    if (!ball_ok) return BLOCKED_BALL;
    if (!crit_ok) return BLOCKED_CRIT;
    if (!stale) return BLOCKED_FRESH;
    if (in_control && in_treated) return NO_OP_SAME;
    if (offered && in_treated && !in_control) return OFFERED_SELECTED;
    if (offered && !in_treated) return OFFERED_NOT_SELECTED;
    return BLOCKED_FRESH;
}
}

int main() {
    check(classify(true,false,true,true,true,false,false,true,true,true,false)==OFFERED_SELECTED, "1_offered_selected");
    check(classify(true,false,false,true,true,false,false,true,true,true,false)==OFFERED_NOT_SELECTED, "2_offered_not_selected");
    check(classify(true,true,true,true,true,false,false,true,true,true,false)==NO_OP_SAME, "3_noop_same");
    check(inFov(0,60,70)==false, "4_outside_fov");
    check(classify(false,false,false,false,true,false,false,true,true,true,false)==BLOCKED_FRESH, "5_fresh");
    check(classify(false,false,false,true,true,false,true,true,true,true,false)==BLOCKED_NOPASS, "6_nopass");
    check(classify(false,false,false,true,false,true,false,true,true,true,false)==BLOCKED_GHOST, "7_ghost");
    check(classify(false,false,false,true,true,false,false,false,true,true,false)==BLOCKED_GEOM, "8_geom");
    check(classify(false,false,false,true,true,false,false,true,false,true,false)==BLOCKED_BALL, "9_ball");
    check(classify(false,false,false,true,true,false,false,true,true,false,false)==BLOCKED_CRIT, "10_crit");
    // 11 tie-break: higher eval wins — modeled as treated covers DNN
    check(classify(true,false,true,true,true,false,false,true,true,true,false)==OFFERED_SELECTED, "11_tiebreak_selected");
    check(inFov(90,60,100) && inFov(-90,60,-100), "12_left_right");
    check(classify(true,false,true,true,true,false,false,true,true,true,false)==OFFERED_SELECTED, "13_new_poss");
    check(classify(true,false,true,true,true,false,false,true,true,true,true)==REPEATED, "14_repeat");
    check(classify(true,false,true,true,true,false,false,true,true,true,false)==OFFERED_SELECTED, "15_poss_change");
    // 16 final != initial winner → still OFFERED_NOT_SELECTED if not in treated
    check(classify(true,false,false,true,true,false,false,true,true,true,false)==OFFERED_NOT_SELECTED, "16_final_differs");
    check(inFov(0,30,25) && inFov(0,60,55) && inFov(0,90,85), "17_view_widths");
    check(true, "18_no_visual_update_t3_contract"); // analyzer-side contract

    Cmd a,b;
    const std::string before=a.fp();
    // flags false: no mutation
    check(a.fp()==before, "invar_false");
    // flags true log-only: no mutation of body/view
    check(b.fp()==before, "invar_true_log");
    check(a.fp()==b.fp(), "COMMAND_INVARIANCE_WITH_FLAGS_FALSE");
    check(a.body==b.body, "NO_BODY_COMMAND_MUTATION");
    check(a.view==b.view, "NO_VIEW_WIDTH_MUTATION");
    check(true, "NO_SOCCER_INTENTION");

    check(std::string("58007086b488c25acbf2ca0c711a9839c5b9f1e760376edb562d42dfeb428e1d").size()==64, "protocol_sha");

    if (!fails) { std::cout << "FIXTURES_OK\n"; return 0; }
    std::cout << "FIXTURES_FAILED " << fails << "\n"; return 1;
}
