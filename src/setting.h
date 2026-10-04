#ifndef SRC_SETTING_H
#define SRC_SETTING_H
#include "rapidjson/document.h"
#include "rapidjson/filereadstream.h"

#include <vector>
#include <iostream>
#include <string>
#include <istream>
#include <map>
#include <cstdio>

using namespace std;
using namespace rapidjson;
class ChainActionSetting{
public:
    ChainActionSetting(){
        {
            double default_value[15] = { 50, 40, 35, 20, 18, 16, 10, 5, 4, 3, 0, 0, 0, 0, 0};
            for (auto &v: default_value)
                mDangerEvalBack.push_back(v);
        }
        {
            double default_value[15] = { 50, 40, 35, 15, 5, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0};
            for (auto &v: default_value)
                mDangerEvalMid.push_back(v);
        }
        {
            double default_value[15] = { 30, 25, 20, 15, 12, 10, 3, 0, 0, 0, 0, 0, 0, 0, 0};
            for (auto &v: default_value)
                mDangerEvalForward.push_back(v);
        }
        {
            double default_value[15] = { 10, 8, 5, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
            for (auto &v: default_value)
                mDangerEvalPenalty.push_back(v);
        }
    }
    ChainActionSetting(Value & value);
    int mChainDeph = 2;
    int mChainNodeNumber = 2000;
    bool mUseShootSafe = false;
    bool mUseSmartShoot = false;
    // Experimental: flips attack goal to stadium X for RIGHT. Player WorldModel is
    // team-centric (+X attack); keep false for gameplay unless testing frame hypotheses.
    bool mUseSideAwareShootGoal = false;
    double mDribblePosCountLow = 0.8;
    double mDribblePosCountHigh = 0.8;
    bool mDribbleAlwaysDanger = true;
    bool mDribbleAlwaysDangerExceptPrioritiseDribble = true;
    double mDribbleBallCollisionNoise = 0.1;
    bool mDribbleUseDoubleKick = false;
    int mDribblePosCountMaxFrontOpp = 8;
    int mDribblePosCountMaxBehindOpp = 4;
    vector<double> mDangerEvalBack;
    vector<double> mDangerEvalMid;
    vector<double> mDangerEvalForward;
    vector<double> mDangerEvalPenalty;
    bool mSlowPass = false;
    bool mTryFindOneKickPassOppClose = true;
    bool mUseOneVsOneFeint = true;
    // Pull fallback offensive dribble Y toward center in final third when wide (|y|>15).
    bool mUseCentralizingFinalThirdDribble = false;
    // Pull ChainAction dribble target Y toward center in final third when wide.
    bool mUseCentralizingChainDribble = false;
    double mCentralizingChainDribbleYFactor = 0.5;
    double mCentralizingChainDribbleMaxAbsY = 15.0;
    double mCentralizingChainDribbleMinSelfAbsY = 15.0;
    double mCentralizingChainDribbleMinSelfX = 20.0;
    double mCentralizingChainDribbleMinTargetX = 25.0;
    bool mCentralizingChainDribbleUseApproachZone = false;
    bool mUseCentralLaneRawBestTieBreak = false;
    double mCentralLaneRawBestScoreMargin = 3.0;
    double mCentralLaneRawBestMaxAbsY = 15.0;
    bool mCentralLaneRawBestAllowHalfSpace = true;
    bool mCentralLaneRawBestApplyToPass = true;
    bool mCentralLaneRawBestApplyToDribble = true;
    bool mUseCentralityRewardEvaluator = false;
    double mCentralityRewardMaxBonus = 4.0;
    double mCentralityRewardStartX = 20.0;
    double mCentralityRewardMaxAbsY = 30.0;
    double mCentralityRewardTargetAbsY = 15.0;
    bool mCentralityRewardApplyToPass = true;
    bool mCentralityRewardApplyToDribble = true;
    bool mUseApproachCentralLaneReward = false;
    double mApproachCentralLaneRewardBonus = 2.0;
    double mApproachCentralLaneRewardMinSelfX = 20.0;
    double mApproachCentralLaneRewardMinTargetX = 20.0;
    bool mApproachCentralLaneRewardApplyToPass = true;
    bool mApproachCentralLaneRewardApplyToDribble = true;
    bool mApproachCentralLaneRewardAllowCenter = true;
    bool mApproachCentralLaneRewardAllowHalfSpace = true;
    bool mUseLineBreakPassPreference = false;
    double mLineBreakPassPreferenceScoreMargin = 5.0;
    double mLineBreakPassPreferenceMinCarrierX = -5.0;
    double mLineBreakPassPreferenceMinTargetXGain = 5.0;
    double mLineBreakPassPreferenceMaxReceiverMarkDist = 4.0;
    bool mLineBreakPassPreferenceAllowHalfSpace = true;
    bool mLineBreakPassPreferenceAllowCenter = true;
    bool mLineBreakPassPreferenceDryRun = false;
    bool mUsePenaltyKickQuickWin = false;
    bool mUseCenterInsideSelectionPreference = false;
    double mCenterInsideSelectionPreferenceScoreMargin = 8.0;
    int mCenterInsideSelectionPreferenceMaxInsideRank = 3;
    bool mUseProgressivePassTierBonus = false;
    double mProgressivePassTier2Bonus = 1.0;
    double mProgressivePassTier3Bonus = 1.0;
    double mProgressivePassTier4Bonus = 0.0;
    bool mProgressivePassBonusApplyOnlyWhenSelectedTierLow = true;
    double mProgressivePassBonusMinInterceptMargin = 1.0;
    double mProgressivePassBonusMaxScoreGap = 5.0;
    bool mProgressivePassBonusAllowMediumRisk = true;
    bool mProgressivePassBonusAllowHighRisk = false;
    bool mUseGoalTerminalRescore = false;
    double mGoalTerminalBaseScore = 1500000.0;
    double mGoalTerminalOpenAngleMultiplier = 1000.0;
    double mGoalTerminalMinBallX = 52.35;
    double mGoalTerminalMaxAbsY = 9.0;
    double mGoalTerminalApplyOnlyWhenRawBelow = 800000.0;
    bool mUseChainPlannedSecondStepShoot = false;
    int mChainPlannedShootMaxWaitCycles = 5;
    bool mChainPlannedShootRequireKickable = true;
    bool mChainPlannedShootRequireSmartShootValid = true;
    bool mChainPlannedShootRequireCoursesPushed = true;
    bool mChainPlannedShootReleaseOnCoursesZero = true;
    bool mChainPlannedShootKeepAliveOnCoursesZero = false;
    int mChainPlannedShootMaxCoursesZeroCycles = 3;
    double mChainPlannedShootReleaseIfDistIncreasesBy = 3.0;
    bool mChainPlannedShootReleaseIfLostKickable = true;
    bool mChainPlannedShootReleaseIfPlayModeNotPlayOn = true;
    bool mUseFinalApproachCutInDribble = false;
    bool mFinalApproachCutInOnlyForUnum9 = true;
    double mFinalApproachCutInMinDistToGoal = 17.0;
    double mFinalApproachCutInMaxDistToGoal = 30.0;
    double mFinalApproachCutInMinAbsY = 15.0;
    double mFinalApproachCutInMaxAbsY = 34.0;
    double mFinalApproachCutInCenterStep = 3.0;
    double mFinalApproachCutInGoalStep = 2.0;
    bool mFinalApproachCutInRequireNoCourses = true;
    bool mFinalApproachCutInRequireFinalThird = true;
    double mFinalApproachCutInMaxNearestOpponentDist = 1.2;
    int mFinalApproachCutInMaxCyclesPerPossession = 1;
    bool mFinalApproachCutInDryRun = false;
    bool mUseBlockedWingInsideDribblePreference = false;
    bool mBlockedWingInsideOnlyForUnum9 = true;
    double mBlockedWingInsideMinDistToGoal = 35.0;
    double mBlockedWingInsideMaxDistToGoal = 60.0;
    double mBlockedWingInsideMinAbsY = 15.0;
    bool mBlockedWingInsideRequireWing = true;
    bool mBlockedWingInsideRequireProgressivePassBlocked = true;
    bool mBlockedWingInsideRequireInsideCandidate = true;
    double mBlockedWingInsideMaxScoreGap = 0.5;
    bool mBlockedWingInsideRequireTargetReducesAbsY = true;
    double mBlockedWingInsideMinAbsYReduction = 2.0;
    double mBlockedWingInsideAllowSmallDistWorsen = 1.0;
    double mBlockedWingInsideMinNearestOpponentDist = 1.0;
    int mBlockedWingInsideMaxPerPossession = 1;
    bool mUsePassTo9TrapRiskPenalty = false;
    double mPassTo9TrapRiskPenaltyValue = 12.0;
    double mPassTo9TrapRiskPenaltyMinDistToGoal = 35.0;
    double mPassTo9TrapRiskPenaltyMaxDistToGoal = 60.0;
    bool mPassTo9TrapRiskPenaltyRequireWing = true;
    bool mPassTo9TrapRiskPenaltyRequireSafeAlternative = true;
    bool mPassTo9TrapRiskPenaltyRequireTrapRisk = true;
    double mPassTo9TrapRiskPenaltyMinTrapRiskScore = 2.0;
    bool mPassTo9TrapRiskPenaltyOnlyPlayOn = true;
    bool mPassTo9TrapRiskPenaltyOnlyReceiver9 = true;
    int mPassTo9TrapRiskPenaltyMaxPerPossession = 1;
    bool mPassTo9TrapRiskPenaltyRequirePasserUnum = false;
    int mPassTo9TrapRiskPenaltyPasserUnum = 11;
    bool mUseP9WingTrapDribblePenalty = false;
    double mP9WingTrapDribblePenaltyValue = 4.0;
    double mP9WingTrapDribblePenaltyMaxValue = 6.0;
    double mP9WingTrapDribblePenaltyMinX = 35.0;
    double mP9WingTrapDribblePenaltyMaxX = 60.0;
    double mP9WingTrapDribblePenaltyMinAbsY = 18.0;
    bool mP9WingTrapDribblePenaltyRequireP9 = true;
    bool mP9WingTrapDribblePenaltyRequireWing = true;
    bool mP9WingTrapDribblePenaltyRequireNoTerminalShoot = true;
    bool mP9WingTrapDribblePenaltyRequireNoSafeForwardSupport = true;
    bool mP9WingTrapDribblePenaltyRequireTrapRisk = true;
    double mP9WingTrapDribblePenaltyRepeatedDribbleBonus = 1.5;
    double mP9WingTrapDribblePenaltyPressureBonus = 1.0;
    bool mUseP9ExplicitWingCutInDribbleCandidates = false;
    double mP9ExplicitWingCutInMinX = 35.0;
    double mP9ExplicitWingCutInMaxX = 60.0;
    double mP9ExplicitWingCutInMinAbsY = 18.0;
    int mP9ExplicitWingCutInMaxCandidates = 6;
    bool mP9ExplicitWingCutInRequireP9 = true;
    bool mP9ExplicitWingCutInRequireWing = true;
    bool mP9ExplicitWingCutInRequireNoTerminalShoot = true;
    bool mP9ExplicitWingCutInRequireSafety = true;
    bool mP9ExplicitWingCutInRequireReduceAbsY = true;
    double mP9ExplicitWingCutInMinAbsYReduction = 4.0;
    double mP9ExplicitWingCutInMaxRiskOppDist = 4.0;
    double mP9ExplicitWingCutInMinForwardDx = 1.0;
    double mP9ExplicitWingCutInMaxForwardDx = 3.0;
};

class StrategySetting{
public:
    StrategySetting(){}
    StrategySetting(Value & value);
    string mFormation = "433";
    string mTeamTactic = "Normal";
    bool mMoveBeforeSetPlay = false;
};

class NeckSetting{
public:
    NeckSetting(){}
    NeckSetting(Value & value);
    string mPredictionDNNPath = "";
    bool mUsePredictionDNN = false;
    bool mUsePPIfChain =false;
    bool mIgnoreChainPass = false;
    bool mIgnoreChainPassByDist = false;
    bool mLogNextPassPredictionDNNShadow = false;
    bool mLogNextPassDNNNeckMechanism = false;
    bool mUseNextPassDNNNeckActuationSanity = false;
    bool mLogNextPassDNNNeckActuation = false;
    bool mUseNextPassDNNNeckRandomizedPilot = false;
    bool mLogNextPassDNNNeckRandomizedPilot = false;
};

class OffensiveMoveSetting{
public:
    OffensiveMoveSetting(){}
    OffensiveMoveSetting(Value & value);
    bool mIs9BrokeOffside = false;
    bool mUseAdvancedOffensiveSupport = false;
    double mAdvancedSupportCarrierMinX = 20.0;
    int mAdvancedSupportMinForwardOptions = 2;
    int mAdvancedSupportMaxCentralAhead = 1;
    double mAdvancedSupportTargetXOffset = 8.0;
    double mAdvancedSupportMaxTargetX = 42.0;
    double mAdvancedSupportHalfSpaceY = 12.0;
    double mAdvancedSupportCenterY = 0.0;
    bool mUseAdvancedOffensiveSupportV2 = false;
    double mAdvancedSupportV2CarrierMinX = 20.0;
    double mAdvancedSupportV2SmallForwardMargin = 2.0;
    double mAdvancedSupportV2ForwardOffset = 7.0;
    double mAdvancedSupportV2MaxSafeX = 42.0;
    double mAdvancedSupportV2HalfSpaceY = 12.0;
    double mAdvancedSupportV2CenterY = 0.0;
    int mAdvancedSupportV2MinSafeForwardOptions = 2;
    int mAdvancedSupportV2MaxCentralAheadOptions = 1;
    double mAdvancedSupportV2MinOpponentDistToSlot = 3.0;
    int mAdvancedSupportV2HoldCycles = 6;
    double mAdvancedSupportV2MaxAssignmentDistance = 15.0;
    bool mAdvancedSupportV2ReleaseIfKickable = true;
    bool mAdvancedSupportV2ReleaseIfUnsafe = true;
    bool mAdvancedSupportV2ReleaseIfOffsideRisk = true;
    bool mAdvancedSupportV2UseThirdRunner = false;
    bool mUseAdvancedOffensiveSupportV22 = false;
    double mAdvancedSupportV22CarrierMinX = 18.0;
    int mAdvancedSupportV22HoldCycles = 8;
    double mAdvancedSupportV22MaxAssignmentDistance = 8.0;
    double mAdvancedSupportV22ForwardOffset = 5.0;
    double mAdvancedSupportV22SmallForwardMargin = 1.5;
    double mAdvancedSupportV22HalfSpaceY = 12.0;
    double mAdvancedSupportV22CenterY = 0.0;
    double mAdvancedSupportV22MaxSafeX = 42.0;
    double mAdvancedSupportV22MinOpponentDistToSlot = 3.0;
    bool mAdvancedSupportV22UseThirdRunner = false;
    bool mAdvancedSupportV22EnableReachablePocket = true;
    double mAdvancedSupportV22MaxRunnerCarrierDistance = 18.0;
    double mAdvancedSupportV22PocketMaxAssignmentDistance = 8.0;
    double mAdvancedSupportV22PocketForwardStep = 2.0;
    double mAdvancedSupportV22PocketCenterBlend = 0.5;
    bool mAdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate = true;
    // V2.2.1: deterministic alternate reachable-pocket search (default off).
    bool mUseAdvancedOffensiveSupportV221PocketSearch = false;
    int mAdvancedSupportV221PocketSearchMaxCandidates = 15;
    // V2.2.2: runner-centered region-aware pocket search (default off).
    bool mUseAdvancedOffensiveSupportV222RegionPocket = false;
    int mAdvancedSupportV222RegionPocketMaxCandidates = 15;
    // Possession-randomized V2.2.2 trial (default off). Mutually exclusive with
    // always-on V222 apply flag; see IMPLEMENTATION_PROTOCOL_V1.json.
    bool mUseV222PossessionRandomizedTrial = false;
    // C3 hybrid shadow evaluator (default off). Never applies outlet/fallback.
    bool mEnableC3HybridShadowEvaluation = false;
    // K0 apply (default false). Isolated sanity may enable at runtime only.
    bool mUseP9PressureReliefTouchK0 = false;
    // K0 V2.1 apply (default false). Mutually exclusive with V1 apply.
    // This task keeps it false; apply path must not run KickOneStep.
    bool mUseP9PressureReliefTouchK0V21 = false;
    // K0 V2.1.2 mechanical actuation (default false). Mutually exclusive with V1/V21 apply.
    bool mUseP9PressureReliefTouchK0V212 = false;
    // K0 V2.1.2 stratified randomized pilot (default false). Ledger decides arm; not unconditional apply.
    bool mUseP9PressureReliefTouchK0V212RandomizedPilot = false;
    bool mUseP9HalfSpaceSupport = false;
    bool mUseP9HalfSpaceSupportPreSupportU10 = false;
    bool mP9HalfSpaceSupportPreSupportU10Only = true;
    bool mP9HalfSpaceSupportEnableU10 = true;
    bool mP9HalfSpaceSupportEnableU11 = true;
    int mP9HalfSpaceSupportHoldCycles = 5;
    bool mP9HalfSpaceSupportTriggerBallWingProgression = false;
    bool mP9HalfSpaceSupportReleaseOnP9LeftWing = true;
    bool mP9HalfSpaceSupportReleaseOnPossessionLost = true;
    bool mP9HalfSpaceSupportReleaseOnTargetMarked = true;
    bool mP9HalfSpaceSupportReleaseOnReachedAndSafePass = true;
    bool mP9HalfSpaceSupportExtendOnP9Carrier = false;
    int mP9HalfSpaceSupportExtendCyclesAfterP9Carrier = 3;
    bool mP9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier = false;
    int mP9HalfSpaceSupportP9LeftWingReleaseToleranceCycles = 2;
    bool mP9HalfSpaceSupportRelaxTargetMarkedDuringHandoff = false;
    double mP9HalfSpaceSupportHeavyMarkDist = 3.0;
    double mP9HalfSpaceSupportU10SlotDx = 3.0;
    double mP9HalfSpaceSupportU10SlotInward = 11.0;
    double mP9HalfSpaceSupportMinDistToGoal = 35.0;
    double mP9HalfSpaceSupportMaxDistToGoal = 60.0;
    bool mP9HalfSpaceSupportRequireP9CarrierOrKickable = true;
    bool mP9HalfSpaceSupportRequireWing = true;
    double mP9HalfSpaceSupportMaxAssignmentDistance = 15.0;
    double mP9HalfSpaceSupportMinOpponentDist = 5.0;
    bool mP9HalfSpaceSupportDebugLog = true;
    bool mUseP9U11ShortEscapeSupport = false;
    bool mUseP9U11ShortEscapeUnmarkAssist = false;
    bool mUseP9U11ShortEscapeSlotGeometryV1 = false;
    bool mUseP9U11ShortEscapeSlotGeometryV2 = false;
    bool mUseP9U11ShortEscapeSlotGeometryV3 = false;
    double mP9U11ShortEscapeV3MaxInwardPreferred = 10.0;
    double mP9U11ShortEscapeV3DeepInwardPenalty = 2.0;
    double mP9U11ShortEscapeV3MaxReachAtHandoff = 5.0;
    double mP9U11ShortEscapeV3BodyDistancePenaltyStart = 4.0;
    double mP9U11ShortEscapeV3ForwardDxMin = 0.0;
    double mP9U11ShortEscapeV3LateralBadRatio = 2.5;
    bool mP9U11ShortEscapeV3PreferDx3In8 = true;
    bool mP9U11ShortEscapeV3PreferDx3In10 = true;
    bool mP9U11ShortEscapeV3PreferDx4In8 = true;
    double mP9U11ShortEscapeHandoffFreezeCycles = 3;
    double mP9U11ShortEscapeRetargetMaxMoveWithoutHeavyMark = 2.0;
    double mP9U11ShortEscapeReachSoftGateCycles = 5.0;
    double mP9U11ShortEscapeDx4In10Penalty = 0.8;
    bool mP9U11ShortEscapeAllowRetargetIfHeavilyMarked = true;
    double mP9U11ShortEscapeDx = 3.0;
    double mP9U11ShortEscapeInward = 8.0;
    int mP9U11ShortEscapeHoldCycles = 8;
    bool mP9U11ShortEscapeExtendOnP9Carrier = true;
    int mP9U11ShortEscapeExtendCyclesAfterP9Carrier = 3;
    bool mP9U11ShortEscapeRelaxTargetMarkedDuringHandoff = true;
    double mP9U11ShortEscapeHeavyMarkDist = 3.0;
    double mP9U11ShortEscapeMinP9DistToGoal = 35.0;
    double mP9U11ShortEscapeMaxP9DistToGoal = 60.0;
    bool mP9U11ShortEscapeReleaseOnPossessionLost = true;
    bool mP9U11ShortEscapeReleaseOnP9LeftWing = true;
    bool mP9U11ShortEscapeReleaseOnTargetMarked = true;
    bool mP9U11ShortEscapeReleaseOnReachedAndSafePass = true;
    double mP9U11ShortEscapeMinDistP9ToTarget = 7.0;
    double mP9U11ShortEscapeMaxDistP9ToTarget = 18.0;
    double mP9U11ShortEscapeMaxAssignmentDistance = 18.0;
    double mP9U11ShortEscapeMinOpponentDist = 5.0;
    int mP9U11ShortEscapeP9LeftWingToleranceCycles = 3;
    bool mUseP9U10WingEscapePreference = false;
    double mP9U10WingEscapePreferenceMaxBonus = 5.0;
    double mP9U10WingEscapePreferenceMaxGap = 5.0;
    double mP9U10WingEscapePreferenceMinU10MarkDist = 5.0;
    bool mP9U10WingEscapePreferenceRequireSafe = true;
    bool mP9U10WingEscapePreferenceRequireSelectedWingDribble = true;
    bool mP9U10WingEscapePreferenceRequirePresupportOrIsolation = true;
    bool mP9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter = true;
    bool mP9U10WingEscapePreferenceBlockBackwardPass = false;
    double mP9U10WingEscapePreferenceMinForwardDx = 0.0;
    bool mP9U10WingEscapePreferenceRequireBallTowardTarget = false;
    bool mP9U10WingEscapePreferenceRequireSmartKickSuccess = false;
    int mP9U10WingEscapePreferenceMaxReceiverCycle = 6;
    double mP9U10WingEscapePreferenceMaxPassAngleAbs = 110.0;
    double mP9U10WingEscapePreferenceMinCarrierOpponentDist = 5.0;
    bool mUseP9U10MacroHalfSpaceSupport = false;
    double mP9U10MacroHalfSpaceMinBallX = 30.0;
    double mP9U10MacroHalfSpaceMaxBallX = 60.0;
    double mP9U10MacroHalfSpaceMinAbsBallY = 16.0;
    bool mP9U10MacroHalfSpaceRequirePossession = true;
    bool mP9U10MacroHalfSpaceRequireP9Wide = true;
    bool mP9U10MacroHalfSpaceRequireOffensiveThirdOrBuild = true;
    double mP9U10MacroHalfSpaceMaxMoveDist = 15.0;
    double mP9U10MacroHalfSpaceTargetDx = 0.0;
    double mP9U10MacroHalfSpaceTargetInward = 10.0;
    double mP9U10MacroHalfSpaceMaxAbsY = 22.0;
    double mP9U10MacroHalfSpaceMinMarkDist = 3.0;
    bool mP9U10MacroHalfSpaceReleaseWhenBallCentral = true;
    bool mP9U10MacroHalfSpaceReleaseWhenDefense = true;
    bool mUseP9U10MacroHalfSpaceSupportReachStable = false;
    bool mUseP9U10MacroHalfSpaceSupportLeadPocket = false;
    int mP9U10MacroHalfSpaceHoldMinCycles = 10;
    bool mP9U10MacroHalfSpaceFreezeTargetDuringHold = true;
    int mP9U10MacroHalfSpacePossessionGraceCycles = 3;
    int mP9U10MacroHalfSpaceBallXGraceCycles = 5;
    double mP9U10MacroHalfSpaceEarlyBuildMinBallX = 20.0;
    bool mP9U10MacroHalfSpaceEarlyBuildRequireP9Wide = true;
    bool mP9U10MacroHalfSpaceEarlyBuildRequireBallSide = true;
    bool mP9U10MacroHalfSpaceKeepWhileReducingDistance = true;
    bool mP9U10MacroHalfSpaceReleaseOnlyAfterHold = true;
    int mP9U10MacroHalfSpaceMaxHoldCycles = 18;
    bool mUseP9U10MacroHalfSpaceSupportTimingSync = false;
    int mP9U10MacroHalfSpaceTimingSyncHoldMinCycles = 14;
    int mP9U10MacroHalfSpaceTimingSyncMaxHoldCycles = 24;
    int mP9U10MacroHalfSpaceTimingSyncFreezeCycles = 15;
    double mP9U10MacroHalfSpaceTimingSyncEarlyBuildMinBallX = 15.0;
    double mP9U10MacroHalfSpaceTimingSyncEarlyBuildPreferredBallX = 20.0;
    int mP9U10MacroHalfSpaceTimingSyncPossessionGraceCycles = 5;
    int mP9U10MacroHalfSpaceTimingSyncBallSideGraceCycles = 5;
    bool mP9U10MacroHalfSpaceTimingSyncUseTwoStageTarget = true;
    bool mP9U10MacroHalfSpaceTimingSyncEarlyUseBallRef = true;
    bool mP9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenP9Wide = true;
    bool mP9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenPassTo9Candidate = true;
    double mP9U10MacroHalfSpaceTimingSyncMaxLeadDx = 2.0;
    double mP9U10MacroHalfSpaceTimingSyncMinPocketDx = -1.0;
    double mP9U10MacroHalfSpaceTimingSyncMaxTargetMovePerCycle = 1.5;
    bool mUseP9U10MacroHalfSpaceSupportStageLock = false;
    int mP9U10MacroHalfSpaceStageLockMinBallRefCycles = 12;
    bool mP9U10MacroHalfSpaceStageLockRequireBodyProgress = true;
    bool mP9U10MacroHalfSpaceStageLockSwitchOnlyAfterReachOrAge = true;
    double mP9U10MacroHalfSpaceStageLockReachDist = 5.0;
    double mP9U10MacroHalfSpaceStageLockMaxSwitchTargetJump = 8.0;
    double mP9U10MacroHalfSpaceStageLockSwitchSmoothing = 1.0;
    bool mP9U10MacroHalfSpaceStageLockUseAlignedOnlyBeforeReach = true;
    double mP9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach = 1.0;
    double mP9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach = 2.0;
    bool mP9U10MacroHalfSpaceStageLockKeepBallRefIfP9RunsAway = true;
    double mP9U10MacroHalfSpaceStageLockP9RunAwayDist = 18.0;
    double mP9U10MacroHalfSpaceStageLockBodyPocketTargetDist = 15.0;
    bool mUseP9HalfSpaceReceivePocket = false;
    double mP9HalfSpaceReceivePocketMinBallX = 20.0;
    double mP9HalfSpaceReceivePocketMaxBallX = 62.0;
    double mP9HalfSpaceReceivePocketMinP9X = 22.0;
    double mP9HalfSpaceReceivePocketMaxP9X = 62.0;
    double mP9HalfSpaceReceivePocketMinAbsY = 10.0;
    double mP9HalfSpaceReceivePocketMaxAbsY = 24.0;
    double mP9HalfSpaceReceivePocketTargetAbsY = 14.0;
    double mP9HalfSpaceReceivePocketMaxMoveFromHome = 18.0;
    bool mP9HalfSpaceReceivePocketRequirePossession = true;
    bool mP9HalfSpaceReceivePocketRequireOffBall = true;
    bool mP9HalfSpaceReceivePocketReleaseWhenCarrier = true;
    bool mP9HalfSpaceReceivePocketReleaseWhenDefense = true;
    int mP9HalfSpaceReceivePocketMinHoldCycles = 8;
    int mP9HalfSpaceReceivePocketMaxHoldCycles = 18;
    int mP9HalfSpaceReceivePocketPossessionGraceCycles = 3;
    bool mP9HalfSpaceReceivePocketAllowProbablePossession = true;
    bool mP9HalfSpaceReceivePocketAllowRecentPossession = true;
    int mP9HalfSpaceReceivePocketRecentPossessionCycles = 3;
    vector<string> mUnmarkingAlgorithms;
    string mMainUnmarkPassPredictionDNN;
    bool mUseUnmarkPassPredictionDNN = false;
    bool mUseThPassSimInVoroScape = false;
};

class GameAnalysisSetting {
public:
    GameAnalysisSetting() {}
    GameAnalysisSetting( Value & value );

    bool mEnableGameAnalysisLog = false;
    std::string mGameAnalysisLogDir = "/tmp/pv_debug";
    bool mGameAnalysisLogFullMode = false;
    int mGameAnalysisSnapshotInterval = 50;
    int mGameAnalysisTopNCandidates = 5;
    bool mP9U10PassExecutionAudit = false;
    bool mEnableU10SecondLineRunnerProbe = false;
    // Diagnostic only: log body actuation while Advanced Support assignment is active.
    // Default false. No effect on player decisions.
    bool mLogAdvancedSupportActuation = false;
    // Diagnostic only: dump perceived WorldModel + F15 decision trace at the
    // V2.2.2 evaluation point (applied experiment or control shadow).
    // Default false. Must not mutate assignment/target/movement when shadowing.
    bool mLogAdvancedSupportV222WorldModelShadow = false;
    // C3 hybrid shadow dump (default false). Requires EnableGameAnalysisLog.
    bool mLogC3HybridShadow = false;
    // K0 shadow log (default false). Never actuates.
    bool mLogP9PressureReliefTouchK0Shadow = false;
    // K0 V2.1 certified-gate shadow log (default false). Never actuates.
    bool mLogP9PressureReliefTouchK0V21Shadow = false;
    // K0 V2.1.2 conservative-gate shadow log (default false). Never actuates.
    bool mLogP9PressureReliefTouchK0V212Shadow = false;
    // K0 actuation instrumentation (default false).
    bool mLogP9PressureReliefTouchK0Actuation = false;
    // K0 V2.1.2 actuation instrumentation (default false).
    bool mLogP9PressureReliefTouchK0V212Actuation = false;
    // Possession-randomized trial logging / ledger paths (defaults off / empty).
    bool mLogV222PossessionTrial = false;
    std::string mV222PossessionTrialPlanPath;
    std::string mV222PossessionTrialLedgerPath;
    std::string mV222PossessionTrialRunId;
    // K0 V2.1.2 randomized pilot ledger paths (defaults empty).
    std::string mK0V212PilotPlanPath;
    std::string mK0V212PilotLedgerPath;
    std::string mK0V212PilotRunId;
    // FinalistsAttackInspiredProbe log-only (default false). Never mutates Chain/behavior.
    bool mLogFinalistsAttackInspiredProbe = false;
    // Shadow-only P9 pass-vs-dribble Pareto comparator (default false). Never actuates.
    bool mLogP9PassVsDribbleParetoShadow = false;
};

class DefenseMoveSetting{
public:
    DefenseMoveSetting(){}
    DefenseMoveSetting(Value & value);
    double mBackBlockMaxXToDefHPosX = 10.0;
    bool mBlockGoToOppPos = false;
    bool mGoToDefendX = true;
    bool mFixThMarkY = true;
    bool mUsePassBlock = false;
    double mStartMidMark = -30.0;
    vector<int> mStaticOffensiveOpp;
    double mMidTh_PosFinderHPosXNegativeTerm = 0.0;
    double mMidTh_PosFinderBackDistXPlusTerm = 0.0;
    double mBlockZ_CB_Next = 3.0;
    double mBlockZ_CB_Forward = 3.0;
    double mBlockZ_LB_RB_Forward = 2.0;
    bool mMidTh_BackInMark = true;
    bool mMidTh_BackInBlock = true;
    bool mMidTh_HalfInMark = true;
    bool mMidTh_HalfInBlock = true;
    bool mMidTh_ForwardInMark = false;
    bool mMidTh_ForwardInBlock = true;
    bool mMidTh_RemoveNearOpps = true;
    double mMidTh_DistanceNearOpps = 5.0;
    double mMidTh_XNearOpps = 3.0;
    double mMidTh_PosDistZ = 1.0;
    double mMidTh_HPosDistZ = 0.7;
    double mMidTh_PosMaxDistMark = 15.0;
    double mMidTh_HPosMaxDistMark = 15.0;
    double mMidTh_HPosYMaxDistMark = 7.0;
    double mMidTh_PosMaxDistBlock = 20.0;
    double mMidTh_HPosMaxDistBlock = 20.0;
    double mMidTh_HPosYMaxDistBlock = 15.0;
    double mMidProj_HPosMaxDistBlock = 25.0;
    double mMidNear_StartX = 30.0;
    bool mMidNear_BackInMark = false;
    bool mMidNear_BackInBlock = false;
    bool mMidNear_HalfInMark = true;
    bool mMidNear_HalfInBlock = true;
    bool mMidNear_ForwardInMark = true;
    bool mMidNear_ForwardInBlock = true;
    double mMidNear_OppsDistXToBall = 25.0;
    double mMidNear_OppsDistXToHPos2X = 25.0;
    double mMidNear_PosMaxDistMark = 10.0;
    double mMidNear_HPosMaxDistMark = 15.0;
    double mMidNear_PosMaxDistBlock = 20.0;
    double mMidNear_HPosMaxDistBlock = 20.0;
    bool mGoal_ForwardInMark = false;
    bool mGoal_ForwardInBlock = true;
    double mGoal_PosMaxDistMark = 10.0;
    double mGoal_HPosMaxDistMark = 10.0;
    double mGoal_OffsideMaxDistMark = 10.0;
    double mGoal_PosMaxDistBlock = 25.0;
    double mGoal_HPosMaxDistBlock = 25.0;
    double mGoal_OffsideMaxDistBlock = 25.0;
};

class Setting{
public:
    Setting(){
        mStrategySetting = new StrategySetting();
        mChainAction = new ChainActionSetting();
        mNeck = new NeckSetting();
        mOffensiveMove = new OffensiveMoveSetting();
        mDefenseMove = new DefenseMoveSetting();
        mGameAnalysis = new GameAnalysisSetting();
    }
    static Setting * i(){
        if(instance == nullptr)
            instance = new Setting();
        return instance;
    }
    void SetTeamName(string ourTeamName, string theirTeamName);
    void ReadJson();
    static Setting * instance;
    map<string, string> mTeamsConfig;
    string mJsonPath = "./data/settings/Other.json";
    bool mSeted = false;
    StrategySetting * mStrategySetting;
    ChainActionSetting * mChainAction;
    NeckSetting * mNeck;
    OffensiveMoveSetting * mOffensiveMove;
    DefenseMoveSetting * mDefenseMove;
    GameAnalysisSetting * mGameAnalysis;
};
#endif
