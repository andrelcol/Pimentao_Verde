// -*-c++-*-
/*!
  \file k0_v212_fixtures_main.cpp
  \brief Shared-library fixtures for K0 V2.1.2 (decision + limiting diagnostic).
  Prints FIXTURES_OK on success.
*/
#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include "p9_pressure_relief_touch_k0_v212_gate.h"

#include <algorithm>
#include <cfenv>
#include <cmath>
#include <iostream>
#include <limits>
#include <random>
#include <string>
#include <vector>

using namespace P9PressureReliefTouchK0V212;

static LiveTackleServerParams defaultParams()
{
    LiveTackleServerParams p;
    p.tackle_dist = 2.0;
    p.tackle_back_dist = 0.0;
    p.tackle_width = 1.25;
    p.tackle_exponent = 6.0;
    return p;
}

static OpponentSnapshot makeOpp( int unum, double x, double y,
                                 bool valid, bool ghost = false, int pc = 0 )
{
    OpponentSnapshot o;
    o.unum = unum;
    o.pos = rcsc::Vector2D( x, y );
    o.valid = valid;
    o.ghost = ghost;
    o.pos_count = pc;
    return o;
}

static bool near( double a, double b, double tol = 1e-9 )
{
    return std::fabs( a - b ) <= tol;
}

int
main()
{
    if ( std::fegetround() != FE_TONEAREST )
        std::fesetround( FE_TONEAREST ); // fixtures process only; library itself never sets

    int fails = 0;
    auto check = [&]( const std::string & id, bool ok )
    {
        if ( ! ok ) { std::cerr << "FAIL " << id << "\n"; ++fails; }
    };

    const LiveTackleServerParams sp = defaultParams();
    K0V1Lite v1; v1.eligible = true;
    WorldSnapshot w;
    w.ball.pos = rcsc::Vector2D( 10, 0 );

    int decision_perm_mm = 0;
    int limiting_perm_mm = 0;
    int margin_perm_mm = 0;

    // empty
    {
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "empty_NO_VALID",
               d.certificate == CertificateType::NO_VALID_OPPONENT
               && d.evaluated_valid_opponent_count == 0
               && d.reject
               && d.limiting_opponent_unum < 0
               && ! d.has_limiting_margin
               && ! isSafeAccept( d.certificate ) );
    }
    // only invalid
    {
        w.opponents = { makeOpp( 1, 0, 0, false ) };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "only_invalid_NO_VALID",
               d.certificate == CertificateType::NO_VALID_OPPONENT
               && d.evaluated_valid_opponent_count == 0
               && d.limiting_opponent_unum < 0 );
    }
    // multi invalid
    {
        w.opponents = { makeOpp( 1, 0, 0, false ), makeOpp( 2, 1, 0, false ), makeOpp( 3, 2, 0, false ) };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "multi_invalid_NO_VALID", d.certificate == CertificateType::NO_VALID_OPPONENT );
    }
    // ghost far
    {
        w.opponents = { makeOpp( 5, 0, 0, true, true, 0 ) };
        w.ball.pos = rcsc::Vector2D( 10, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "ghost_far_accept",
               d.certificate == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE
               && d.evaluated_valid_opponent_count == 1
               && d.limiting_opponent_unum == 5 );
    }
    // ghost near
    {
        w.opponents = { makeOpp( 5, 0, 0, true, true, 0 ) };
        w.ball.pos = rcsc::Vector2D( 2, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "ghost_near_reject",
               d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE
               && d.evaluated_valid_opponent_count == 1
               && d.limiting_opponent_unum == 5 );
    }
    // normal far / near
    {
        w.opponents = { makeOpp( 2, 0, 0, true, false, 0 ) };
        w.ball.pos = rcsc::Vector2D( 10, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "normal_far_accept",
               d.certificate == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE );
        w.ball.pos = rcsc::Vector2D( 2, 0 );
        d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "normal_near_reject",
               d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE );
    }
    // invalids + far/near
    {
        w.opponents = { makeOpp( 1, 0, 0, false ), makeOpp( 8, 0, 0, true, false, 0 ) };
        w.ball.pos = rcsc::Vector2D( 10, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "invalids_plus_far",
               d.certificate == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE
               && d.evaluated_valid_opponent_count == 1
               && d.limiting_opponent_unum == 8 );
        w.ball.pos = rcsc::Vector2D( 2, 0 );
        d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "invalids_plus_near",
               d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE
               && d.limiting_opponent_unum == 8 );
    }
    // NaN → failure_opponent, limiting null
    {
        OpponentSnapshot o = makeOpp( 4, 0, 0, true );
        o.pos.x = std::numeric_limits<double>::quiet_NaN();
        w.opponents = { o };
        w.ball.pos = rcsc::Vector2D( 10, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "nan_INVALID",
               d.certificate == CertificateType::INVALID_OPPONENT_STATE
               && d.failure_opponent_unum == 4
               && d.limiting_opponent_unum < 0
               && ! d.has_limiting_margin );
    }
    // bad params + empty
    {
        LiveTackleServerParams bad = sp;
        bad.tackle_exponent = std::numeric_limits<double>::quiet_NaN();
        w.opponents.clear();
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, bad );
        check( "bad_params",
               d.certificate == CertificateType::INVALID_SERVER_PARAMS
               && d.limiting_opponent_unum < 0 );
    }
    // threshold equality
    {
        w.opponents = { makeOpp( 1, 0, 0, true, false, 0 ) };
        const double r0 = posRadius( 0, false );
        const double T = upward( upward( Rconservative( sp ) + r0 ) + kNumericMargin );
        w.ball.pos = rcsc::Vector2D( T, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "exact_threshold_reject",
               d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE );
        w.ball.pos = rcsc::Vector2D( std::nextafter( T, -std::numeric_limits<double>::infinity() ), 0 );
        d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "ulp_below_reject",
               d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE );
        w.ball.pos = rcsc::Vector2D( T + r0 + 1e-3, 0 );
        d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "clearly_above_accept",
               d.certificate == CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE );
    }
    // 1) two SAFE: first very far (unum1), second closer (unum5) → limiting=5
    {
        w.ball.pos = rcsc::Vector2D( 0, 0 );
        w.opponents = {
            makeOpp( 1, 40, 0, true, false, 0 ),
            makeOpp( 5, 8, 0, true, false, 0 ),
        };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "two_safe_closer_limits",
               ! d.reject
               && d.limiting_opponent_unum == 5
               && d.has_limiting_margin );
        // 2) same list permuted
        w.opponents = {
            makeOpp( 5, 8, 0, true, false, 0 ),
            makeOpp( 1, 40, 0, true, false, 0 ),
        };
        auto d2 = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "two_safe_perm_decision", d.reject == d2.reject && d.certificate == d2.certificate );
        check( "two_safe_perm_limiting", d.limiting_opponent_unum == d2.limiting_opponent_unum );
        check( "two_safe_perm_margin",
               d.has_limiting_margin && d2.has_limiting_margin
               && d.certificate_margin_lower_d2_minus_upper_T2
                  == d2.certificate_margin_lower_d2_minus_upper_T2 );
        if ( d.reject != d2.reject || d.certificate != d2.certificate ) ++decision_perm_mm;
        if ( d.limiting_opponent_unum != d2.limiting_opponent_unum ) ++limiting_perm_mm;
        if ( d.certificate_margin_lower_d2_minus_upper_T2
             != d2.certificate_margin_lower_d2_minus_upper_T2 ) ++margin_perm_mm;
    }
    // 3) exact margin tie → lower unum wins
    {
        w.ball.pos = rcsc::Vector2D( 0, 0 );
        // identical geometry at unum 3 and 7 → same signed margin; tie → 3
        w.opponents = {
            makeOpp( 7, 10, 0, true, false, 0 ),
            makeOpp( 3, 10, 0, true, false, 0 ),
        };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "tie_lower_unum",
               ! d.reject
               && d.limiting_opponent_unum == 3
               && d.has_limiting_margin );
        // verify per-opponent margins equal
        double m3 = 0, m7 = 0;
        for ( const auto & p : d.per_opponent )
        {
            if ( p.unum == 3 ) m3 = p.signed_margin_d2;
            if ( p.unum == 7 ) m7 = p.signed_margin_d2;
        }
        check( "tie_margins_equal", m3 == m7 );
    }
    // 4) one REJECT + rest SAFE → reject is limiting
    {
        w.ball.pos = rcsc::Vector2D( 0, 0 );
        w.opponents = {
            makeOpp( 1, 40, 0, true, false, 0 ),
            makeOpp( 9, 1.0, 0, true, false, 0 ), // near → WITHIN
            makeOpp( 2, 20, 0, true, false, 0 ),
        };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "one_reject_limits",
               d.reject
               && d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE
               && d.limiting_opponent_unum == 9
               && d.has_limiting_margin
               && d.certificate_margin_lower_d2_minus_upper_T2 <= 0.0 );
    }
    // 5) two rejects → smaller signed margin is limiting
    {
        w.ball.pos = rcsc::Vector2D( 0, 0 );
        w.opponents = {
            makeOpp( 4, 2.0, 0, true, false, 0 ),  // WITHIN, farther
            makeOpp( 8, 0.5, 0, true, false, 0 ),  // WITHIN, closer → more negative margin
            makeOpp( 1, 30, 0, true, false, 0 ),
        };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "two_rejects_argmin",
               d.reject
               && d.limiting_opponent_unum == 8
               && d.has_limiting_margin );
    }
    // 6) zero valid → NO_VALID, limiting null (already covered; reinforce)
    {
        w.opponents.clear();
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "zero_valid_null_limiting",
               d.certificate == CertificateType::NO_VALID_OPPONENT
               && d.limiting_opponent_unum < 0
               && ! d.has_limiting_margin );
    }
    // 7) invalid state → failure_opponent, limiting null (already covered)

    // 8) event 904 regression — limiting unum 5, margin ≈ 40.4846
    {
        w.ball.pos = rcsc::Vector2D( 8.0991788452315348, -29.593293665536109 );
        w.opponents = {
            makeOpp( 5, 14.444690649959277, -26.116754105109884, true, false, 0 ),
            makeOpp( 3, 15.157356826463609, -17.538299140097322, true, false, 0 ),
            makeOpp( 8, 4.2789779212251551, -15.246791902227947, true, false, 1 ),
            makeOpp( 6, 11.531788843010023, -9.0091780590376622, true, false, 1 ),
            makeOpp( 11, -12.370403589759629, -9.146755889131601, true, false, 1 ),
            makeOpp( 7, 4.7392627442227298, -0.83465864772975928, true, false, 1 ),
            makeOpp( 2, 15.711498805596868, -0.65629764053129636, true, false, 0 ),
            makeOpp( 10, -22.002013885709601, -21.915851340771663, true, false, 9 ),
            makeOpp( 1, 38.021333386250618, -2.722201405572477, true, false, 0 ),
            makeOpp( 4, 14.263935721706464, 13.311607600845134, true, false, 1 ),
            makeOpp( 9, -15.131725609907756, 11.664624890802786, true, false, 1 ),
        };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "event_904_safe", ! d.reject );
        check( "event_904_limiting_5", d.limiting_opponent_unum == 5 );
        check( "event_904_margin",
               d.has_limiting_margin
               && near( d.certificate_margin_lower_d2_minus_upper_T2, 40.4846422426256, 1e-6 ) );
    }
    // 9) prospective rejects regression
    {
        w.ball.pos = rcsc::Vector2D( 15.902237971762389, -30.377100631934571 );
        w.opponents = {
            makeOpp( 10, 14.773957778388917, -30.868426154476492, true, false, 0 ),
            makeOpp( 6, 21.441218945571123, -29.485739974370809, true, false, 2 ),
            makeOpp( 8, 16.63203435412386, -19.95736748226674, true, false, 0 ),
            makeOpp( 3, 22.70511519779037, -21.38018182137283, true, false, 1 ),
            makeOpp( 4, 21.564960252748346, -11.605425941277019, true, false, 0 ),
            makeOpp( 11, -0.97705847312883054, -13.133103344193604, true, false, 6 ),
            makeOpp( 2, 23.240224735093463, -4.4819315970281011, true, false, 0 ),
            makeOpp( 7, 12.369550997408769, -3.8870220788595113, true, false, 0 ),
            makeOpp( 1, 37.36953987631631, -4.1108901368449651, true, false, 1 ),
            makeOpp( 5, 22.724597975942253, 9.0236282749411014, true, false, 0 ),
            makeOpp( 9, 0.36053546683837712, 11.238676118296873, true, false, 0 ),
        };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "reject_5227",
               d.reject
               && d.limiting_opponent_unum == 10
               && d.has_limiting_margin
               && near( d.certificate_margin_lower_d2_minus_upper_T2, -9.53254360773819, 1e-6 ) );

        w.ball.pos = rcsc::Vector2D( 9.3397108668498188, -30.250672350211989 );
        w.opponents = {
            makeOpp( 10, 7.3327259086560561, -29.230037200210628, true, false, 0 ),
            makeOpp( 8, 8.4631600149990049, -21.706897485726806, true, false, 2 ),
            makeOpp( 6, 18.449581676361369, -28.240897429971696, true, false, 0 ),
            makeOpp( 2, 15.921643349729301, -19.809204413520778, true, false, 1 ),
            makeOpp( 11, 0.053024222801157178, -12.241892289416899, true, false, 2 ),
            makeOpp( 3, 17.571387821440464, -10.719967762956868, true, false, 1 ),
            makeOpp( 7, 7.3012532044722711, -4.6280217701577726, true, false, 2 ),
            makeOpp( 5, 17.666888443798431, -2.3787001675923114, true, false, 1 ),
            makeOpp( 1, 34.411745613645593, -3.1487257782128037, true, false, 0 ),
            makeOpp( 4, 16.384480787990103, 8.7321543551744689, true, false, 1 ),
            makeOpp( 9, -4.2919254975651002, 12.252782593974178, true, false, 2 ),
        };
        d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "reject_1775",
               d.reject
               && d.limiting_opponent_unum == 10
               && d.has_limiting_margin
               && near( d.certificate_margin_lower_d2_minus_upper_T2, -6.118077278991818, 1e-6 ) );
    }
    // 10) random permutation bit-equality
    {
        w.ball.pos = rcsc::Vector2D( 8.0991788452315348, -29.593293665536109 );
        std::vector<OpponentSnapshot> base = {
            makeOpp( 5, 14.444690649959277, -26.116754105109884, true, false, 0 ),
            makeOpp( 3, 15.157356826463609, -17.538299140097322, true, false, 0 ),
            makeOpp( 8, 4.2789779212251551, -15.246791902227947, true, false, 1 ),
            makeOpp( 6, 11.531788843010023, -9.0091780590376622, true, false, 1 ),
            makeOpp( 11, -12.370403589759629, -9.146755889131601, true, false, 1 ),
            makeOpp( 7, 4.7392627442227298, -0.83465864772975928, true, false, 1 ),
            makeOpp( 2, 15.711498805596868, -0.65629764053129636, true, false, 0 ),
            makeOpp( 10, -22.002013885709601, -21.915851340771663, true, false, 9 ),
            makeOpp( 1, 38.021333386250618, -2.722201405572477, true, false, 0 ),
            makeOpp( 4, 14.263935721706464, 13.311607600845134, true, false, 1 ),
            makeOpp( 9, -15.131725609907756, 11.664624890802786, true, false, 1 ),
        };
        w.opponents = base;
        auto ref = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        std::mt19937 rng( 20260929 );
        for ( int t = 0; t < 32; ++t )
        {
            auto perm = base;
            std::shuffle( perm.begin(), perm.end(), rng );
            w.opponents = perm;
            auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
            if ( d.reject != ref.reject || d.certificate != ref.certificate
                 || d.v212_eligible != ref.v212_eligible )
                ++decision_perm_mm;
            if ( d.limiting_opponent_unum != ref.limiting_opponent_unum )
                ++limiting_perm_mm;
            if ( d.has_limiting_margin != ref.has_limiting_margin
                 || d.certificate_margin_lower_d2_minus_upper_T2
                    != ref.certificate_margin_lower_d2_minus_upper_T2
                 || d.limiting_lower_d2 != ref.limiting_lower_d2
                 || d.limiting_upper_threshold_d2 != ref.limiting_upper_threshold_d2 )
                ++margin_perm_mm;
        }
        check( "random_perm_decision", decision_perm_mm == 0 );
        check( "random_perm_limiting", limiting_perm_mm == 0 );
        check( "random_perm_margin", margin_perm_mm == 0 );
    }
    // 1218 historical
    {
        w.ball.pos = rcsc::Vector2D( 49.20940201569766, -23.148296626411742 );
        w.opponents = { makeOpp( 5, 49.603325943137214, -22.140774799560504, true ) };
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "event_1218",
               d.certificate == CertificateType::WITHIN_CONSERVATIVE_TACKLE_ENVELOPE );
    }
    // LEFT/RIGHT
    {
        w.opponents = { makeOpp( 1, 0, 0, true ) };
        w.ball.pos = rcsc::Vector2D( -10, 0 );
        auto dL = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        w.ball.pos = rcsc::Vector2D( 10, 0 );
        auto dR = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "left_right", dL.certificate == dR.certificate );
    }
    // determinism
    {
        w.opponents = { makeOpp( 1, 0, 0, true ) };
        w.ball.pos = rcsc::Vector2D( 10, 0 );
        auto a = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        auto b = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "determinism",
               a.certificate == b.certificate
               && a.evaluated_valid_opponent_count == b.evaluated_valid_opponent_count
               && a.limiting_opponent_unum == b.limiting_opponent_unum
               && a.certificate_margin_lower_d2_minus_upper_T2
                  == b.certificate_margin_lower_d2_minus_upper_T2 );
    }
    // empty never safe
    {
        w.opponents.clear();
        w.ball.pos = rcsc::Vector2D( 99, 0 );
        auto d = evaluateP9PressureReliefTouchK0V212( v1, w, sp );
        check( "empty_never_safe",
               d.certificate != CertificateType::CERTIFIED_SAFE_CONSERVATIVE_OUTER_ENVELOPE );
    }
    // RCG→RIGHT WorldModel frame fixture (documentation only; gate not transformed)
    {
        // Event 904 ball in WM RIGHT frame is as logged. Global RCG would be negated.
        const double wm_x = 8.0991788452315348;
        const double wm_y = -29.593293665536109;
        const double rcg_x = -wm_x;
        const double rcg_y = -wm_y;
        check( "coord_frame_negation",
               near( rcg_x, -8.0991788452315348 ) && near( rcg_y, 29.593293665536109 ) );
        // Gate must receive WM coords (not RCG global) — already used above for event_904.
        (void)rcg_x; (void)rcg_y;
    }

    if ( fails == 0 )
    {
        std::cout << "FIXTURES_OK"
                  << " decision_permutation_mismatches=" << decision_perm_mm
                  << " limiting_permutation_mismatches=" << limiting_perm_mm
                  << " margin_permutation_mismatches=" << margin_perm_mm
                  << "\n";
        return 0;
    }
    std::cout << "FIXTURES_FAILED nfail=" << fails
              << " decision_permutation_mismatches=" << decision_perm_mm
              << " limiting_permutation_mismatches=" << limiting_perm_mm
              << " margin_permutation_mismatches=" << margin_perm_mm
              << "\n";
    return 1;
}
