#include "setting.h"
using namespace std;
using namespace rapidjson;


ChainActionSetting::ChainActionSetting(Value & value){
    if(value.HasMember("ChainDeph"))
    {
        mChainDeph = value["ChainDeph"].GetInt();
    }
    if(value.HasMember("ChainNodeNumber"))
    {
        mChainNodeNumber = value["ChainNodeNumber"].GetInt();
    }
    if(value.HasMember("UseShootSafe"))
    {
        mUseShootSafe = value["UseShootSafe"].GetBool();
    }
    if ( value.HasMember( "UseSmartShoot" ) )
    {
        mUseSmartShoot = value["UseSmartShoot"].GetBool();
    }
    if ( value.HasMember( "UseSideAwareShootGoal" ) )
    {
        // Experimental coordinate test; keep false in match JSON (team-centric WM uses +X attack).
        mUseSideAwareShootGoal = value["UseSideAwareShootGoal"].GetBool();
    }
    if(value.HasMember("DribblePosCountLow"))
    {
        mDribblePosCountLow = value["DribblePosCountLow"].GetFloat();
    }
    if(value.HasMember("DribblePosCountHigh"))
    {
        mDribblePosCountHigh = value["DribblePosCountHigh"].GetFloat();
    }
    if(value.HasMember("DribbleAlwaysDanger"))
    {
        mDribbleAlwaysDanger = value["DribbleAlwaysDanger"].GetBool();
    }
    if(value.HasMember("DribbleAlwaysDangerExceptPrioritiseDribble"))
    {
        mDribbleAlwaysDangerExceptPrioritiseDribble = value["DribbleAlwaysDangerExceptPrioritiseDribble"].GetBool();
    }
    if(value.HasMember("DribbleBallCollisionNoise"))
    {
        mDribbleBallCollisionNoise = value["DribbleBallCollisionNoise"].GetFloat();
    }
    if(value.HasMember("DribbleBallCollisionNoise"))
    {
        mDribbleUseDoubleKick = value["DribbleUseDoubleKick"].GetBool();
    }
    if(value.HasMember("DribblePosCountMaxFrontOpp"))
    {
        mDribblePosCountMaxFrontOpp = value["DribblePosCountMaxFrontOpp"].GetInt();
    }
    if(value.HasMember("DribblePosCountMaxBehindOpp"))
    {
        mDribblePosCountMaxBehindOpp = value["DribblePosCountMaxBehindOpp"].GetInt();
    }

    mDangerEvalBack.clear();
    mDangerEvalMid.clear();
    mDangerEvalForward.clear();
    mDangerEvalPenalty.clear();
    if(value.HasMember("DangerEvalBack")){
        for (size_t i = 0; i < value["DangerEvalBack"].GetArray().Size(); i += 1){
            mDangerEvalBack.push_back(value["DangerEvalBack"].GetArray()[i].GetDouble());
        }
    }else{
        double default_value[15] = { 50, 40, 35, 20, 18, 16, 10, 5, 4, 3, 0, 0, 0, 0, 0};
        for (auto &v: default_value)
            mDangerEvalBack.push_back(v);
    }
    if(value.HasMember("DangerEvalMid")){
        for (size_t i = 0; i < value["DangerEvalMid"].GetArray().Size(); i += 1){
            mDangerEvalMid.push_back(value["DangerEvalMid"].GetArray()[i].GetDouble());
        }
    }else{
        double default_value[15] = { 50, 40, 35, 15, 5, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0};
        for (auto &v: default_value)
            mDangerEvalMid.push_back(v);
    }
    if(value.HasMember("DangerEvalForward")){
        for (size_t i = 0; i < value["DangerEvalForward"].GetArray().Size(); i += 1){
            mDangerEvalForward.push_back(value["DangerEvalForward"].GetArray()[i].GetDouble());
        }
    }else{
        double default_value[15] = { 30, 25, 20, 15, 12, 10, 3, 0, 0, 0, 0, 0, 0, 0, 0};
        for (auto &v: default_value)
            mDangerEvalForward.push_back(v);
    }
    if(value.HasMember("DangerEvalPenalty")){
        for (size_t i = 0; i < value["DangerEvalPenalty"].GetArray().Size(); i += 1){
            mDangerEvalPenalty.push_back(value["DangerEvalPenalty"].GetArray()[i].GetDouble());
        }
    }else{
        double default_value[15] = { 10, 8, 5, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
        for (auto &v: default_value)
            mDangerEvalPenalty.push_back(v);
    }
    if(value.HasMember("SlowPass"))
    {
        mSlowPass = value["SlowPass"].GetBool();
    }
    if(value.HasMember("TryFindOneKickPassOppClose"))
    {
        mTryFindOneKickPassOppClose = value["TryFindOneKickPassOppClose"].GetBool();
    }
    if ( value.HasMember( "UseOneVsOneFeint" ) )
    {
        mUseOneVsOneFeint = value["UseOneVsOneFeint"].GetBool();
    }
    if ( value.HasMember( "UseCentralizingFinalThirdDribble" ) )
    {
        mUseCentralizingFinalThirdDribble
            = value["UseCentralizingFinalThirdDribble"].GetBool();
    }
    if ( value.HasMember( "UseCentralizingChainDribble" ) )
    {
        mUseCentralizingChainDribble
            = value["UseCentralizingChainDribble"].GetBool();
    }
    if ( value.HasMember( "CentralizingChainDribbleYFactor" ) )
    {
        mCentralizingChainDribbleYFactor
            = value["CentralizingChainDribbleYFactor"].GetDouble();
    }
    if ( value.HasMember( "CentralizingChainDribbleMaxAbsY" ) )
    {
        mCentralizingChainDribbleMaxAbsY
            = value["CentralizingChainDribbleMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "CentralizingChainDribbleMinSelfAbsY" ) )
    {
        mCentralizingChainDribbleMinSelfAbsY
            = value["CentralizingChainDribbleMinSelfAbsY"].GetDouble();
    }
    if ( value.HasMember( "CentralizingChainDribbleMinSelfX" ) )
    {
        mCentralizingChainDribbleMinSelfX
            = value["CentralizingChainDribbleMinSelfX"].GetDouble();
    }
    if ( value.HasMember( "CentralizingChainDribbleMinTargetX" ) )
    {
        mCentralizingChainDribbleMinTargetX
            = value["CentralizingChainDribbleMinTargetX"].GetDouble();
    }
    if ( value.HasMember( "CentralizingChainDribbleUseApproachZone" ) )
    {
        mCentralizingChainDribbleUseApproachZone
            = value["CentralizingChainDribbleUseApproachZone"].GetBool();
    }
    if ( value.HasMember( "UseCentralLaneRawBestTieBreak" ) )
    {
        mUseCentralLaneRawBestTieBreak
            = value["UseCentralLaneRawBestTieBreak"].GetBool();
    }
    if ( value.HasMember( "CentralLaneRawBestScoreMargin" ) )
    {
        mCentralLaneRawBestScoreMargin
            = value["CentralLaneRawBestScoreMargin"].GetDouble();
    }
    if ( value.HasMember( "CentralLaneRawBestMaxAbsY" ) )
    {
        mCentralLaneRawBestMaxAbsY
            = value["CentralLaneRawBestMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "CentralLaneRawBestAllowHalfSpace" ) )
    {
        mCentralLaneRawBestAllowHalfSpace
            = value["CentralLaneRawBestAllowHalfSpace"].GetBool();
    }
    if ( value.HasMember( "CentralLaneRawBestApplyToPass" ) )
    {
        mCentralLaneRawBestApplyToPass
            = value["CentralLaneRawBestApplyToPass"].GetBool();
    }
    if ( value.HasMember( "CentralLaneRawBestApplyToDribble" ) )
    {
        mCentralLaneRawBestApplyToDribble
            = value["CentralLaneRawBestApplyToDribble"].GetBool();
    }
    if ( value.HasMember( "UseCentralityRewardEvaluator" ) )
    {
        mUseCentralityRewardEvaluator
            = value["UseCentralityRewardEvaluator"].GetBool();
    }
    if ( value.HasMember( "CentralityRewardMaxBonus" ) )
    {
        mCentralityRewardMaxBonus
            = value["CentralityRewardMaxBonus"].GetDouble();
    }
    if ( value.HasMember( "CentralityRewardStartX" ) )
    {
        mCentralityRewardStartX
            = value["CentralityRewardStartX"].GetDouble();
    }
    if ( value.HasMember( "CentralityRewardMaxAbsY" ) )
    {
        mCentralityRewardMaxAbsY
            = value["CentralityRewardMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "CentralityRewardTargetAbsY" ) )
    {
        mCentralityRewardTargetAbsY
            = value["CentralityRewardTargetAbsY"].GetDouble();
    }
    if ( value.HasMember( "CentralityRewardApplyToPass" ) )
    {
        mCentralityRewardApplyToPass
            = value["CentralityRewardApplyToPass"].GetBool();
    }
    if ( value.HasMember( "CentralityRewardApplyToDribble" ) )
    {
        mCentralityRewardApplyToDribble
            = value["CentralityRewardApplyToDribble"].GetBool();
    }
    if ( value.HasMember( "UseApproachCentralLaneReward" ) )
    {
        mUseApproachCentralLaneReward
            = value["UseApproachCentralLaneReward"].GetBool();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardBonus" ) )
    {
        mApproachCentralLaneRewardBonus
            = value["ApproachCentralLaneRewardBonus"].GetDouble();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardMinSelfX" ) )
    {
        mApproachCentralLaneRewardMinSelfX
            = value["ApproachCentralLaneRewardMinSelfX"].GetDouble();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardMinTargetX" ) )
    {
        mApproachCentralLaneRewardMinTargetX
            = value["ApproachCentralLaneRewardMinTargetX"].GetDouble();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardApplyToPass" ) )
    {
        mApproachCentralLaneRewardApplyToPass
            = value["ApproachCentralLaneRewardApplyToPass"].GetBool();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardApplyToDribble" ) )
    {
        mApproachCentralLaneRewardApplyToDribble
            = value["ApproachCentralLaneRewardApplyToDribble"].GetBool();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardAllowCenter" ) )
    {
        mApproachCentralLaneRewardAllowCenter
            = value["ApproachCentralLaneRewardAllowCenter"].GetBool();
    }
    if ( value.HasMember( "ApproachCentralLaneRewardAllowHalfSpace" ) )
    {
        mApproachCentralLaneRewardAllowHalfSpace
            = value["ApproachCentralLaneRewardAllowHalfSpace"].GetBool();
    }
    if ( value.HasMember( "UseLineBreakPassPreference" ) )
    {
        mUseLineBreakPassPreference
            = value["UseLineBreakPassPreference"].GetBool();
    }
    if ( value.HasMember( "LineBreakPassPreferenceScoreMargin" ) )
    {
        mLineBreakPassPreferenceScoreMargin
            = value["LineBreakPassPreferenceScoreMargin"].GetDouble();
    }
    if ( value.HasMember( "LineBreakPassPreferenceMinCarrierX" ) )
    {
        mLineBreakPassPreferenceMinCarrierX
            = value["LineBreakPassPreferenceMinCarrierX"].GetDouble();
    }
    if ( value.HasMember( "LineBreakPassPreferenceMinTargetXGain" ) )
    {
        mLineBreakPassPreferenceMinTargetXGain
            = value["LineBreakPassPreferenceMinTargetXGain"].GetDouble();
    }
    if ( value.HasMember( "LineBreakPassPreferenceMaxReceiverMarkDist" ) )
    {
        mLineBreakPassPreferenceMaxReceiverMarkDist
            = value["LineBreakPassPreferenceMaxReceiverMarkDist"].GetDouble();
    }
    if ( value.HasMember( "LineBreakPassPreferenceAllowHalfSpace" ) )
    {
        mLineBreakPassPreferenceAllowHalfSpace
            = value["LineBreakPassPreferenceAllowHalfSpace"].GetBool();
    }
    if ( value.HasMember( "LineBreakPassPreferenceAllowCenter" ) )
    {
        mLineBreakPassPreferenceAllowCenter
            = value["LineBreakPassPreferenceAllowCenter"].GetBool();
    }
    if ( value.HasMember( "LineBreakPassPreferenceDryRun" ) )
    {
        mLineBreakPassPreferenceDryRun
            = value["LineBreakPassPreferenceDryRun"].GetBool();
    }
    if ( value.HasMember( "UsePenaltyKickQuickWin" ) )
    {
        mUsePenaltyKickQuickWin = value["UsePenaltyKickQuickWin"].GetBool();
    }
    if ( value.HasMember( "UseCenterInsideSelectionPreference" ) )
    {
        mUseCenterInsideSelectionPreference
            = value["UseCenterInsideSelectionPreference"].GetBool();
    }
    if ( value.HasMember( "CenterInsideSelectionPreferenceScoreMargin" ) )
    {
        mCenterInsideSelectionPreferenceScoreMargin
            = value["CenterInsideSelectionPreferenceScoreMargin"].GetDouble();
    }
    if ( value.HasMember( "CenterInsideSelectionPreferenceMaxInsideRank" ) )
    {
        mCenterInsideSelectionPreferenceMaxInsideRank
            = value["CenterInsideSelectionPreferenceMaxInsideRank"].GetInt();
    }
    if ( value.HasMember( "UseProgressivePassTierBonus" ) )
    {
        mUseProgressivePassTierBonus
            = value["UseProgressivePassTierBonus"].GetBool();
    }
    if ( value.HasMember( "ProgressivePassTier2Bonus" ) )
    {
        mProgressivePassTier2Bonus
            = value["ProgressivePassTier2Bonus"].GetDouble();
    }
    if ( value.HasMember( "ProgressivePassTier3Bonus" ) )
    {
        mProgressivePassTier3Bonus
            = value["ProgressivePassTier3Bonus"].GetDouble();
    }
    if ( value.HasMember( "ProgressivePassTier4Bonus" ) )
    {
        mProgressivePassTier4Bonus
            = value["ProgressivePassTier4Bonus"].GetDouble();
    }
    if ( value.HasMember( "ProgressivePassBonusApplyOnlyWhenSelectedTierLow" ) )
    {
        mProgressivePassBonusApplyOnlyWhenSelectedTierLow
            = value["ProgressivePassBonusApplyOnlyWhenSelectedTierLow"].GetBool();
    }
    if ( value.HasMember( "ProgressivePassBonusMinInterceptMargin" ) )
    {
        mProgressivePassBonusMinInterceptMargin
            = value["ProgressivePassBonusMinInterceptMargin"].GetDouble();
    }
    if ( value.HasMember( "ProgressivePassBonusMaxScoreGap" ) )
    {
        mProgressivePassBonusMaxScoreGap
            = value["ProgressivePassBonusMaxScoreGap"].GetDouble();
    }
    if ( value.HasMember( "ProgressivePassBonusAllowMediumRisk" ) )
    {
        mProgressivePassBonusAllowMediumRisk
            = value["ProgressivePassBonusAllowMediumRisk"].GetBool();
    }
    if ( value.HasMember( "ProgressivePassBonusAllowHighRisk" ) )
    {
        mProgressivePassBonusAllowHighRisk
            = value["ProgressivePassBonusAllowHighRisk"].GetBool();
    }
    if ( value.HasMember( "UseGoalTerminalRescore" ) )
    {
        mUseGoalTerminalRescore = value["UseGoalTerminalRescore"].GetBool();
    }
    if ( value.HasMember( "GoalTerminalBaseScore" ) )
    {
        mGoalTerminalBaseScore = value["GoalTerminalBaseScore"].GetDouble();
    }
    if ( value.HasMember( "GoalTerminalOpenAngleMultiplier" ) )
    {
        mGoalTerminalOpenAngleMultiplier
            = value["GoalTerminalOpenAngleMultiplier"].GetDouble();
    }
    if ( value.HasMember( "GoalTerminalMinBallX" ) )
    {
        mGoalTerminalMinBallX = value["GoalTerminalMinBallX"].GetDouble();
    }
    if ( value.HasMember( "GoalTerminalMaxAbsY" ) )
    {
        mGoalTerminalMaxAbsY = value["GoalTerminalMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "GoalTerminalApplyOnlyWhenRawBelow" ) )
    {
        mGoalTerminalApplyOnlyWhenRawBelow
            = value["GoalTerminalApplyOnlyWhenRawBelow"].GetDouble();
    }
    if ( value.HasMember( "UseChainPlannedSecondStepShoot" ) )
    {
        mUseChainPlannedSecondStepShoot
            = value["UseChainPlannedSecondStepShoot"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootMaxWaitCycles" ) )
    {
        mChainPlannedShootMaxWaitCycles
            = value["ChainPlannedShootMaxWaitCycles"].GetInt();
    }
    if ( value.HasMember( "ChainPlannedShootRequireKickable" ) )
    {
        mChainPlannedShootRequireKickable
            = value["ChainPlannedShootRequireKickable"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootRequireSmartShootValid" ) )
    {
        mChainPlannedShootRequireSmartShootValid
            = value["ChainPlannedShootRequireSmartShootValid"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootRequireCoursesPushed" ) )
    {
        mChainPlannedShootRequireCoursesPushed
            = value["ChainPlannedShootRequireCoursesPushed"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootReleaseOnCoursesZero" ) )
    {
        mChainPlannedShootReleaseOnCoursesZero
            = value["ChainPlannedShootReleaseOnCoursesZero"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootKeepAliveOnCoursesZero" ) )
    {
        mChainPlannedShootKeepAliveOnCoursesZero
            = value["ChainPlannedShootKeepAliveOnCoursesZero"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootMaxCoursesZeroCycles" ) )
    {
        mChainPlannedShootMaxCoursesZeroCycles
            = value["ChainPlannedShootMaxCoursesZeroCycles"].GetInt();
    }
    if ( value.HasMember( "ChainPlannedShootReleaseIfDistIncreasesBy" ) )
    {
        mChainPlannedShootReleaseIfDistIncreasesBy
            = value["ChainPlannedShootReleaseIfDistIncreasesBy"].GetDouble();
    }
    if ( value.HasMember( "ChainPlannedShootReleaseIfLostKickable" ) )
    {
        mChainPlannedShootReleaseIfLostKickable
            = value["ChainPlannedShootReleaseIfLostKickable"].GetBool();
    }
    if ( value.HasMember( "ChainPlannedShootReleaseIfPlayModeNotPlayOn" ) )
    {
        mChainPlannedShootReleaseIfPlayModeNotPlayOn
            = value["ChainPlannedShootReleaseIfPlayModeNotPlayOn"].GetBool();
    }
    if ( value.HasMember( "UseFinalApproachCutInDribble" ) )
    {
        mUseFinalApproachCutInDribble
            = value["UseFinalApproachCutInDribble"].GetBool();
    }
    if ( value.HasMember( "FinalApproachCutInOnlyForUnum9" ) )
    {
        mFinalApproachCutInOnlyForUnum9
            = value["FinalApproachCutInOnlyForUnum9"].GetBool();
    }
    if ( value.HasMember( "FinalApproachCutInMinDistToGoal" ) )
    {
        mFinalApproachCutInMinDistToGoal
            = value["FinalApproachCutInMinDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInMaxDistToGoal" ) )
    {
        mFinalApproachCutInMaxDistToGoal
            = value["FinalApproachCutInMaxDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInMinAbsY" ) )
    {
        mFinalApproachCutInMinAbsY
            = value["FinalApproachCutInMinAbsY"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInMaxAbsY" ) )
    {
        mFinalApproachCutInMaxAbsY
            = value["FinalApproachCutInMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInCenterStep" ) )
    {
        mFinalApproachCutInCenterStep
            = value["FinalApproachCutInCenterStep"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInGoalStep" ) )
    {
        mFinalApproachCutInGoalStep
            = value["FinalApproachCutInGoalStep"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInRequireNoCourses" ) )
    {
        mFinalApproachCutInRequireNoCourses
            = value["FinalApproachCutInRequireNoCourses"].GetBool();
    }
    if ( value.HasMember( "FinalApproachCutInRequireFinalThird" ) )
    {
        mFinalApproachCutInRequireFinalThird
            = value["FinalApproachCutInRequireFinalThird"].GetBool();
    }
    if ( value.HasMember( "FinalApproachCutInMaxNearestOpponentDist" ) )
    {
        mFinalApproachCutInMaxNearestOpponentDist
            = value["FinalApproachCutInMaxNearestOpponentDist"].GetDouble();
    }
    if ( value.HasMember( "FinalApproachCutInMaxCyclesPerPossession" ) )
    {
        mFinalApproachCutInMaxCyclesPerPossession
            = value["FinalApproachCutInMaxCyclesPerPossession"].GetInt();
    }
    if ( value.HasMember( "FinalApproachCutInDryRun" ) )
    {
        mFinalApproachCutInDryRun
            = value["FinalApproachCutInDryRun"].GetBool();
    }
    if ( value.HasMember( "UseBlockedWingInsideDribblePreference" ) )
    {
        mUseBlockedWingInsideDribblePreference
            = value["UseBlockedWingInsideDribblePreference"].GetBool();
    }
    if ( value.HasMember( "BlockedWingInsideOnlyForUnum9" ) )
    {
        mBlockedWingInsideOnlyForUnum9
            = value["BlockedWingInsideOnlyForUnum9"].GetBool();
    }
    if ( value.HasMember( "BlockedWingInsideMinDistToGoal" ) )
    {
        mBlockedWingInsideMinDistToGoal
            = value["BlockedWingInsideMinDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideMaxDistToGoal" ) )
    {
        mBlockedWingInsideMaxDistToGoal
            = value["BlockedWingInsideMaxDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideMinAbsY" ) )
    {
        mBlockedWingInsideMinAbsY
            = value["BlockedWingInsideMinAbsY"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideRequireWing" ) )
    {
        mBlockedWingInsideRequireWing
            = value["BlockedWingInsideRequireWing"].GetBool();
    }
    if ( value.HasMember( "BlockedWingInsideRequireProgressivePassBlocked" ) )
    {
        mBlockedWingInsideRequireProgressivePassBlocked
            = value["BlockedWingInsideRequireProgressivePassBlocked"].GetBool();
    }
    if ( value.HasMember( "BlockedWingInsideRequireInsideCandidate" ) )
    {
        mBlockedWingInsideRequireInsideCandidate
            = value["BlockedWingInsideRequireInsideCandidate"].GetBool();
    }
    if ( value.HasMember( "BlockedWingInsideMaxScoreGap" ) )
    {
        mBlockedWingInsideMaxScoreGap
            = value["BlockedWingInsideMaxScoreGap"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideRequireTargetReducesAbsY" ) )
    {
        mBlockedWingInsideRequireTargetReducesAbsY
            = value["BlockedWingInsideRequireTargetReducesAbsY"].GetBool();
    }
    if ( value.HasMember( "BlockedWingInsideMinAbsYReduction" ) )
    {
        mBlockedWingInsideMinAbsYReduction
            = value["BlockedWingInsideMinAbsYReduction"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideAllowSmallDistWorsen" ) )
    {
        mBlockedWingInsideAllowSmallDistWorsen
            = value["BlockedWingInsideAllowSmallDistWorsen"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideMinNearestOpponentDist" ) )
    {
        mBlockedWingInsideMinNearestOpponentDist
            = value["BlockedWingInsideMinNearestOpponentDist"].GetDouble();
    }
    if ( value.HasMember( "BlockedWingInsideMaxPerPossession" ) )
    {
        mBlockedWingInsideMaxPerPossession
            = value["BlockedWingInsideMaxPerPossession"].GetInt();
    }
    if ( value.HasMember( "UsePassTo9TrapRiskPenalty" ) )
    {
        mUsePassTo9TrapRiskPenalty = value["UsePassTo9TrapRiskPenalty"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyValue" ) )
    {
        mPassTo9TrapRiskPenaltyValue
            = value["PassTo9TrapRiskPenaltyValue"].GetDouble();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyMinDistToGoal" ) )
    {
        mPassTo9TrapRiskPenaltyMinDistToGoal
            = value["PassTo9TrapRiskPenaltyMinDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyMaxDistToGoal" ) )
    {
        mPassTo9TrapRiskPenaltyMaxDistToGoal
            = value["PassTo9TrapRiskPenaltyMaxDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyRequireWing" ) )
    {
        mPassTo9TrapRiskPenaltyRequireWing
            = value["PassTo9TrapRiskPenaltyRequireWing"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyRequireSafeAlternative" ) )
    {
        mPassTo9TrapRiskPenaltyRequireSafeAlternative
            = value["PassTo9TrapRiskPenaltyRequireSafeAlternative"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyRequireTrapRisk" ) )
    {
        mPassTo9TrapRiskPenaltyRequireTrapRisk
            = value["PassTo9TrapRiskPenaltyRequireTrapRisk"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyMinTrapRiskScore" ) )
    {
        mPassTo9TrapRiskPenaltyMinTrapRiskScore
            = value["PassTo9TrapRiskPenaltyMinTrapRiskScore"].GetDouble();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyOnlyPlayOn" ) )
    {
        mPassTo9TrapRiskPenaltyOnlyPlayOn
            = value["PassTo9TrapRiskPenaltyOnlyPlayOn"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyOnlyReceiver9" ) )
    {
        mPassTo9TrapRiskPenaltyOnlyReceiver9
            = value["PassTo9TrapRiskPenaltyOnlyReceiver9"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyMaxPerPossession" ) )
    {
        mPassTo9TrapRiskPenaltyMaxPerPossession
            = value["PassTo9TrapRiskPenaltyMaxPerPossession"].GetInt();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyRequirePasserUnum" ) )
    {
        mPassTo9TrapRiskPenaltyRequirePasserUnum
            = value["PassTo9TrapRiskPenaltyRequirePasserUnum"].GetBool();
    }
    if ( value.HasMember( "PassTo9TrapRiskPenaltyPasserUnum" ) )
    {
        mPassTo9TrapRiskPenaltyPasserUnum
            = value["PassTo9TrapRiskPenaltyPasserUnum"].GetInt();
    }
    if ( value.HasMember( "UseP9WingTrapDribblePenalty" ) )
    {
        mUseP9WingTrapDribblePenalty = value["UseP9WingTrapDribblePenalty"].GetBool();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyValue" ) )
    {
        mP9WingTrapDribblePenaltyValue = value["P9WingTrapDribblePenaltyValue"].GetDouble();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyMaxValue" ) )
    {
        mP9WingTrapDribblePenaltyMaxValue = value["P9WingTrapDribblePenaltyMaxValue"].GetDouble();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyMinX" ) )
    {
        mP9WingTrapDribblePenaltyMinX = value["P9WingTrapDribblePenaltyMinX"].GetDouble();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyMaxX" ) )
    {
        mP9WingTrapDribblePenaltyMaxX = value["P9WingTrapDribblePenaltyMaxX"].GetDouble();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyMinAbsY" ) )
    {
        mP9WingTrapDribblePenaltyMinAbsY = value["P9WingTrapDribblePenaltyMinAbsY"].GetDouble();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyRequireP9" ) )
    {
        mP9WingTrapDribblePenaltyRequireP9 = value["P9WingTrapDribblePenaltyRequireP9"].GetBool();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyRequireWing" ) )
    {
        mP9WingTrapDribblePenaltyRequireWing = value["P9WingTrapDribblePenaltyRequireWing"].GetBool();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyRequireNoTerminalShoot" ) )
    {
        mP9WingTrapDribblePenaltyRequireNoTerminalShoot
            = value["P9WingTrapDribblePenaltyRequireNoTerminalShoot"].GetBool();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyRequireNoSafeForwardSupport" ) )
    {
        mP9WingTrapDribblePenaltyRequireNoSafeForwardSupport
            = value["P9WingTrapDribblePenaltyRequireNoSafeForwardSupport"].GetBool();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyRequireTrapRisk" ) )
    {
        mP9WingTrapDribblePenaltyRequireTrapRisk
            = value["P9WingTrapDribblePenaltyRequireTrapRisk"].GetBool();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyRepeatedDribbleBonus" ) )
    {
        mP9WingTrapDribblePenaltyRepeatedDribbleBonus
            = value["P9WingTrapDribblePenaltyRepeatedDribbleBonus"].GetDouble();
    }
    if ( value.HasMember( "P9WingTrapDribblePenaltyPressureBonus" ) )
    {
        mP9WingTrapDribblePenaltyPressureBonus
            = value["P9WingTrapDribblePenaltyPressureBonus"].GetDouble();
    }
    if ( value.HasMember( "UseP9ExplicitWingCutInDribbleCandidates" ) )
    {
        mUseP9ExplicitWingCutInDribbleCandidates
            = value["UseP9ExplicitWingCutInDribbleCandidates"].GetBool();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMinX" ) )
    {
        mP9ExplicitWingCutInMinX = value["P9ExplicitWingCutInMinX"].GetDouble();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMaxX" ) )
    {
        mP9ExplicitWingCutInMaxX = value["P9ExplicitWingCutInMaxX"].GetDouble();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMinAbsY" ) )
    {
        mP9ExplicitWingCutInMinAbsY = value["P9ExplicitWingCutInMinAbsY"].GetDouble();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMaxCandidates" ) )
    {
        mP9ExplicitWingCutInMaxCandidates = value["P9ExplicitWingCutInMaxCandidates"].GetInt();
    }
    if ( value.HasMember( "P9ExplicitWingCutInRequireP9" ) )
    {
        mP9ExplicitWingCutInRequireP9 = value["P9ExplicitWingCutInRequireP9"].GetBool();
    }
    if ( value.HasMember( "P9ExplicitWingCutInRequireWing" ) )
    {
        mP9ExplicitWingCutInRequireWing = value["P9ExplicitWingCutInRequireWing"].GetBool();
    }
    if ( value.HasMember( "P9ExplicitWingCutInRequireNoTerminalShoot" ) )
    {
        mP9ExplicitWingCutInRequireNoTerminalShoot
            = value["P9ExplicitWingCutInRequireNoTerminalShoot"].GetBool();
    }
    if ( value.HasMember( "P9ExplicitWingCutInRequireSafety" ) )
    {
        mP9ExplicitWingCutInRequireSafety = value["P9ExplicitWingCutInRequireSafety"].GetBool();
    }
    if ( value.HasMember( "P9ExplicitWingCutInRequireReduceAbsY" ) )
    {
        mP9ExplicitWingCutInRequireReduceAbsY
            = value["P9ExplicitWingCutInRequireReduceAbsY"].GetBool();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMinAbsYReduction" ) )
    {
        mP9ExplicitWingCutInMinAbsYReduction
            = value["P9ExplicitWingCutInMinAbsYReduction"].GetDouble();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMaxRiskOppDist" ) )
    {
        mP9ExplicitWingCutInMaxRiskOppDist
            = value["P9ExplicitWingCutInMaxRiskOppDist"].GetDouble();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMinForwardDx" ) )
    {
        mP9ExplicitWingCutInMinForwardDx = value["P9ExplicitWingCutInMinForwardDx"].GetDouble();
    }
    if ( value.HasMember( "P9ExplicitWingCutInMaxForwardDx" ) )
    {
        mP9ExplicitWingCutInMaxForwardDx = value["P9ExplicitWingCutInMaxForwardDx"].GetDouble();
    }
}

GameAnalysisSetting::GameAnalysisSetting( Value & value )
{
    if ( value.HasMember( "EnableGameAnalysisLog" ) )
    {
        mEnableGameAnalysisLog = value["EnableGameAnalysisLog"].GetBool();
    }
    if ( value.HasMember( "GameAnalysisLogDir" ) )
    {
        mGameAnalysisLogDir = value["GameAnalysisLogDir"].GetString();
    }
    if ( value.HasMember( "GameAnalysisLogFullMode" ) )
    {
        mGameAnalysisLogFullMode = value["GameAnalysisLogFullMode"].GetBool();
    }
    if ( value.HasMember( "GameAnalysisSnapshotInterval" ) )
    {
        mGameAnalysisSnapshotInterval = value["GameAnalysisSnapshotInterval"].GetInt();
    }
    if ( value.HasMember( "GameAnalysisTopNCandidates" ) )
    {
        mGameAnalysisTopNCandidates = value["GameAnalysisTopNCandidates"].GetInt();
    }
    if ( value.HasMember( "P9U10PassExecutionAudit" ) )
    {
        mP9U10PassExecutionAudit = value["P9U10PassExecutionAudit"].GetBool();
    }
    if ( value.HasMember( "EnableU10SecondLineRunnerProbe" ) )
    {
        mEnableU10SecondLineRunnerProbe = value["EnableU10SecondLineRunnerProbe"].GetBool();
    }
    if ( value.HasMember( "LogAdvancedSupportActuation" ) )
    {
        mLogAdvancedSupportActuation = value["LogAdvancedSupportActuation"].GetBool();
    }
    if ( value.HasMember( "LogAdvancedSupportV222WorldModelShadow" ) )
    {
        mLogAdvancedSupportV222WorldModelShadow
            = value["LogAdvancedSupportV222WorldModelShadow"].GetBool();
    }
    if ( value.HasMember( "LogC3HybridShadow" )
         && value["LogC3HybridShadow"].IsBool() )
    {
        mLogC3HybridShadow = value["LogC3HybridShadow"].GetBool();
    }
    if ( value.HasMember( "LogP9PressureReliefTouchK0Shadow" )
         && value["LogP9PressureReliefTouchK0Shadow"].IsBool() )
    {
        mLogP9PressureReliefTouchK0Shadow
            = value["LogP9PressureReliefTouchK0Shadow"].GetBool();
    }
    if ( value.HasMember( "LogP9PressureReliefTouchK0V21Shadow" )
         && value["LogP9PressureReliefTouchK0V21Shadow"].IsBool() )
    {
        mLogP9PressureReliefTouchK0V21Shadow
            = value["LogP9PressureReliefTouchK0V21Shadow"].GetBool();
    }
    if ( value.HasMember( "LogP9PressureReliefTouchK0V212Shadow" )
         && value["LogP9PressureReliefTouchK0V212Shadow"].IsBool() )
    {
        mLogP9PressureReliefTouchK0V212Shadow
            = value["LogP9PressureReliefTouchK0V212Shadow"].GetBool();
    }
    if ( value.HasMember( "LogP9PressureReliefTouchK0Actuation" )
         && value["LogP9PressureReliefTouchK0Actuation"].IsBool() )
    {
        mLogP9PressureReliefTouchK0Actuation
            = value["LogP9PressureReliefTouchK0Actuation"].GetBool();
    }
    if ( value.HasMember( "LogP9PressureReliefTouchK0V212Actuation" )
         && value["LogP9PressureReliefTouchK0V212Actuation"].IsBool() )
    {
        mLogP9PressureReliefTouchK0V212Actuation
            = value["LogP9PressureReliefTouchK0V212Actuation"].GetBool();
    }
    if ( value.HasMember( "LogV222PossessionTrial" )
         && value["LogV222PossessionTrial"].IsBool() )
    {
        mLogV222PossessionTrial = value["LogV222PossessionTrial"].GetBool();
    }
    if ( value.HasMember( "LogFinalistsAttackInspiredProbe" )
         && value["LogFinalistsAttackInspiredProbe"].IsBool() )
    {
        mLogFinalistsAttackInspiredProbe
            = value["LogFinalistsAttackInspiredProbe"].GetBool();
    }
    if ( value.HasMember( "LogP9PassVsDribbleParetoShadow" )
         && value["LogP9PassVsDribbleParetoShadow"].IsBool() )
    {
        mLogP9PassVsDribbleParetoShadow
            = value["LogP9PassVsDribbleParetoShadow"].GetBool();
    }
    if ( value.HasMember( "V222PossessionTrialPlanPath" )
         && value["V222PossessionTrialPlanPath"].IsString() )
    {
        mV222PossessionTrialPlanPath
            = value["V222PossessionTrialPlanPath"].GetString();
    }
    if ( value.HasMember( "V222PossessionTrialLedgerPath" )
         && value["V222PossessionTrialLedgerPath"].IsString() )
    {
        mV222PossessionTrialLedgerPath
            = value["V222PossessionTrialLedgerPath"].GetString();
    }
    if ( value.HasMember( "V222PossessionTrialRunId" )
         && value["V222PossessionTrialRunId"].IsString() )
    {
        mV222PossessionTrialRunId
            = value["V222PossessionTrialRunId"].GetString();
    }
    if ( value.HasMember( "K0V212PilotPlanPath" )
         && value["K0V212PilotPlanPath"].IsString() )
    {
        mK0V212PilotPlanPath = value["K0V212PilotPlanPath"].GetString();
    }
    if ( value.HasMember( "K0V212PilotLedgerPath" )
         && value["K0V212PilotLedgerPath"].IsString() )
    {
        mK0V212PilotLedgerPath = value["K0V212PilotLedgerPath"].GetString();
    }
    if ( value.HasMember( "K0V212PilotRunId" )
         && value["K0V212PilotRunId"].IsString() )
    {
        mK0V212PilotRunId = value["K0V212PilotRunId"].GetString();
    }
}

StrategySetting::StrategySetting(Value & value){
    if(value.HasMember("Formation")){
        mFormation = value["Formation"].GetString();
    }
    if(value.HasMember("TeamTactic")){
        mTeamTactic = value["TeamTactic"].GetString();
    }
    if(value.HasMember("MoveBeforeSetPlay")){
        mMoveBeforeSetPlay = value["MoveBeforeSetPlay"].GetBool();
    }
}

NeckSetting::NeckSetting(Value &value)
{
    if(value.HasMember("PredictionDNNPath"))
        mPredictionDNNPath = value["PredictionDNNPath"].GetString();
    if (value.HasMember("UsePredictionDNN"))
        mUsePredictionDNN = value["UsePredictionDNN"].GetBool();
    if (value.HasMember("UsePPIfChain"))
        mUsePPIfChain = value["UsePPIfChain"].GetBool();
    if (value.HasMember("IgnoreChainPass"))
        mIgnoreChainPass = value["IgnoreChainPass"].GetBool();
    if (value.HasMember("IgnoreChainPassByDist"))
        mIgnoreChainPassByDist = value["IgnoreChainPassByDist"].GetBool();
    if (value.HasMember("LogNextPassPredictionDNNShadow"))
        mLogNextPassPredictionDNNShadow = value["LogNextPassPredictionDNNShadow"].GetBool();
    if (value.HasMember("LogNextPassDNNNeckMechanism"))
        mLogNextPassDNNNeckMechanism = value["LogNextPassDNNNeckMechanism"].GetBool();
    if (value.HasMember("UseNextPassDNNNeckActuationSanity"))
        mUseNextPassDNNNeckActuationSanity = value["UseNextPassDNNNeckActuationSanity"].GetBool();
    if (value.HasMember("LogNextPassDNNNeckActuation"))
        mLogNextPassDNNNeckActuation = value["LogNextPassDNNNeckActuation"].GetBool();
    if (value.HasMember("UseNextPassDNNNeckRandomizedPilot"))
        mUseNextPassDNNNeckRandomizedPilot = value["UseNextPassDNNNeckRandomizedPilot"].GetBool();
    if (value.HasMember("LogNextPassDNNNeckRandomizedPilot"))
        mLogNextPassDNNNeckRandomizedPilot = value["LogNextPassDNNNeckRandomizedPilot"].GetBool();
}

OffensiveMoveSetting::OffensiveMoveSetting(Value &value)
{
    if(value.HasMember("Is9BrokeOffside"))
    {
        mIs9BrokeOffside = value["Is9BrokeOffside"].GetBool();
    }
    if ( value.HasMember( "UseAdvancedOffensiveSupport" ) )
    {
        mUseAdvancedOffensiveSupport
            = value["UseAdvancedOffensiveSupport"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportCarrierMinX" ) )
    {
        mAdvancedSupportCarrierMinX
            = value["AdvancedSupportCarrierMinX"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportMinForwardOptions" ) )
    {
        mAdvancedSupportMinForwardOptions
            = value["AdvancedSupportMinForwardOptions"].GetInt();
    }
    if ( value.HasMember( "AdvancedSupportMaxCentralAhead" ) )
    {
        mAdvancedSupportMaxCentralAhead
            = value["AdvancedSupportMaxCentralAhead"].GetInt();
    }
    if ( value.HasMember( "AdvancedSupportTargetXOffset" ) )
    {
        mAdvancedSupportTargetXOffset
            = value["AdvancedSupportTargetXOffset"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportMaxTargetX" ) )
    {
        mAdvancedSupportMaxTargetX
            = value["AdvancedSupportMaxTargetX"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportHalfSpaceY" ) )
    {
        mAdvancedSupportHalfSpaceY
            = value["AdvancedSupportHalfSpaceY"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportCenterY" ) )
    {
        mAdvancedSupportCenterY
            = value["AdvancedSupportCenterY"].GetDouble();
    }
    if ( value.HasMember( "UseAdvancedOffensiveSupportV2" ) )
    {
        mUseAdvancedOffensiveSupportV2
            = value["UseAdvancedOffensiveSupportV2"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV2CarrierMinX" ) )
    {
        mAdvancedSupportV2CarrierMinX
            = value["AdvancedSupportV2CarrierMinX"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2SmallForwardMargin" ) )
    {
        mAdvancedSupportV2SmallForwardMargin
            = value["AdvancedSupportV2SmallForwardMargin"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2ForwardOffset" ) )
    {
        mAdvancedSupportV2ForwardOffset
            = value["AdvancedSupportV2ForwardOffset"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2MaxSafeX" ) )
    {
        mAdvancedSupportV2MaxSafeX
            = value["AdvancedSupportV2MaxSafeX"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2HalfSpaceY" ) )
    {
        mAdvancedSupportV2HalfSpaceY
            = value["AdvancedSupportV2HalfSpaceY"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2CenterY" ) )
    {
        mAdvancedSupportV2CenterY
            = value["AdvancedSupportV2CenterY"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2MinSafeForwardOptions" ) )
    {
        mAdvancedSupportV2MinSafeForwardOptions
            = value["AdvancedSupportV2MinSafeForwardOptions"].GetInt();
    }
    if ( value.HasMember( "AdvancedSupportV2MaxCentralAheadOptions" ) )
    {
        mAdvancedSupportV2MaxCentralAheadOptions
            = value["AdvancedSupportV2MaxCentralAheadOptions"].GetInt();
    }
    if ( value.HasMember( "AdvancedSupportV2MinOpponentDistToSlot" ) )
    {
        mAdvancedSupportV2MinOpponentDistToSlot
            = value["AdvancedSupportV2MinOpponentDistToSlot"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2HoldCycles" ) )
    {
        mAdvancedSupportV2HoldCycles
            = value["AdvancedSupportV2HoldCycles"].GetInt();
    }
    if ( value.HasMember( "AdvancedSupportV2MaxAssignmentDistance" ) )
    {
        mAdvancedSupportV2MaxAssignmentDistance
            = value["AdvancedSupportV2MaxAssignmentDistance"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV2ReleaseIfKickable" ) )
    {
        mAdvancedSupportV2ReleaseIfKickable
            = value["AdvancedSupportV2ReleaseIfKickable"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV2ReleaseIfUnsafe" ) )
    {
        mAdvancedSupportV2ReleaseIfUnsafe
            = value["AdvancedSupportV2ReleaseIfUnsafe"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV2ReleaseIfOffsideRisk" ) )
    {
        mAdvancedSupportV2ReleaseIfOffsideRisk
            = value["AdvancedSupportV2ReleaseIfOffsideRisk"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV2UseThirdRunner" ) )
    {
        mAdvancedSupportV2UseThirdRunner
            = value["AdvancedSupportV2UseThirdRunner"].GetBool();
    }
    if ( value.HasMember( "UseAdvancedOffensiveSupportV22" ) )
    {
        mUseAdvancedOffensiveSupportV22
            = value["UseAdvancedOffensiveSupportV22"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV22CarrierMinX" ) )
    {
        mAdvancedSupportV22CarrierMinX
            = value["AdvancedSupportV22CarrierMinX"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22HoldCycles" ) )
    {
        mAdvancedSupportV22HoldCycles
            = value["AdvancedSupportV22HoldCycles"].GetInt();
    }
    if ( value.HasMember( "AdvancedSupportV22MaxAssignmentDistance" ) )
    {
        mAdvancedSupportV22MaxAssignmentDistance
            = value["AdvancedSupportV22MaxAssignmentDistance"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22ForwardOffset" ) )
    {
        mAdvancedSupportV22ForwardOffset
            = value["AdvancedSupportV22ForwardOffset"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22SmallForwardMargin" ) )
    {
        mAdvancedSupportV22SmallForwardMargin
            = value["AdvancedSupportV22SmallForwardMargin"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22HalfSpaceY" ) )
    {
        mAdvancedSupportV22HalfSpaceY
            = value["AdvancedSupportV22HalfSpaceY"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22CenterY" ) )
    {
        mAdvancedSupportV22CenterY
            = value["AdvancedSupportV22CenterY"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22MaxSafeX" ) )
    {
        mAdvancedSupportV22MaxSafeX
            = value["AdvancedSupportV22MaxSafeX"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22MinOpponentDistToSlot" ) )
    {
        mAdvancedSupportV22MinOpponentDistToSlot
            = value["AdvancedSupportV22MinOpponentDistToSlot"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22UseThirdRunner" ) )
    {
        mAdvancedSupportV22UseThirdRunner
            = value["AdvancedSupportV22UseThirdRunner"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV22EnableReachablePocket" ) )
    {
        mAdvancedSupportV22EnableReachablePocket
            = value["AdvancedSupportV22EnableReachablePocket"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV22MaxRunnerCarrierDistance" ) )
    {
        mAdvancedSupportV22MaxRunnerCarrierDistance
            = value["AdvancedSupportV22MaxRunnerCarrierDistance"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22PocketMaxAssignmentDistance" ) )
    {
        mAdvancedSupportV22PocketMaxAssignmentDistance
            = value["AdvancedSupportV22PocketMaxAssignmentDistance"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22PocketForwardStep" ) )
    {
        mAdvancedSupportV22PocketForwardStep
            = value["AdvancedSupportV22PocketForwardStep"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22PocketCenterBlend" ) )
    {
        mAdvancedSupportV22PocketCenterBlend
            = value["AdvancedSupportV22PocketCenterBlend"].GetDouble();
    }
    if ( value.HasMember( "AdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate" ) )
    {
        mAdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate
            = value["AdvancedSupportV22LogRejectedIdealOnlyWhenPocketCandidate"].GetBool();
    }
    if ( value.HasMember( "UseAdvancedOffensiveSupportV221PocketSearch" )
         && value["UseAdvancedOffensiveSupportV221PocketSearch"].IsBool() )
    {
        mUseAdvancedOffensiveSupportV221PocketSearch
            = value["UseAdvancedOffensiveSupportV221PocketSearch"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV221PocketSearchMaxCandidates" )
         && value["AdvancedSupportV221PocketSearchMaxCandidates"].IsNumber() )
    {
        mAdvancedSupportV221PocketSearchMaxCandidates
            = value["AdvancedSupportV221PocketSearchMaxCandidates"].GetInt();
        if ( mAdvancedSupportV221PocketSearchMaxCandidates < 1 )
        {
            mAdvancedSupportV221PocketSearchMaxCandidates = 1;
        }
        if ( mAdvancedSupportV221PocketSearchMaxCandidates > 15 )
        {
            mAdvancedSupportV221PocketSearchMaxCandidates = 15;
        }
    }
    if ( value.HasMember( "UseAdvancedOffensiveSupportV222RegionPocket" )
         && value["UseAdvancedOffensiveSupportV222RegionPocket"].IsBool() )
    {
        mUseAdvancedOffensiveSupportV222RegionPocket
            = value["UseAdvancedOffensiveSupportV222RegionPocket"].GetBool();
    }
    if ( value.HasMember( "AdvancedSupportV222RegionPocketMaxCandidates" )
         && value["AdvancedSupportV222RegionPocketMaxCandidates"].IsNumber() )
    {
        mAdvancedSupportV222RegionPocketMaxCandidates
            = value["AdvancedSupportV222RegionPocketMaxCandidates"].GetInt();
        if ( mAdvancedSupportV222RegionPocketMaxCandidates < 1 )
        {
            mAdvancedSupportV222RegionPocketMaxCandidates = 1;
        }
        if ( mAdvancedSupportV222RegionPocketMaxCandidates > 24 )
        {
            mAdvancedSupportV222RegionPocketMaxCandidates = 24;
        }
    }
    if ( value.HasMember( "UseV222PossessionRandomizedTrial" )
         && value["UseV222PossessionRandomizedTrial"].IsBool() )
    {
        mUseV222PossessionRandomizedTrial
            = value["UseV222PossessionRandomizedTrial"].GetBool();
    }
    if ( value.HasMember( "EnableC3HybridShadowEvaluation" )
         && value["EnableC3HybridShadowEvaluation"].IsBool() )
    {
        mEnableC3HybridShadowEvaluation
            = value["EnableC3HybridShadowEvaluation"].GetBool();
    }
    if ( value.HasMember( "UseP9PressureReliefTouchK0" )
         && value["UseP9PressureReliefTouchK0"].IsBool() )
    {
        mUseP9PressureReliefTouchK0
            = value["UseP9PressureReliefTouchK0"].GetBool();
    }
    if ( value.HasMember( "UseP9PressureReliefTouchK0V21" )
         && value["UseP9PressureReliefTouchK0V21"].IsBool() )
    {
        mUseP9PressureReliefTouchK0V21
            = value["UseP9PressureReliefTouchK0V21"].GetBool();
    }
    if ( value.HasMember( "UseP9PressureReliefTouchK0V212" )
         && value["UseP9PressureReliefTouchK0V212"].IsBool() )
    {
        mUseP9PressureReliefTouchK0V212
            = value["UseP9PressureReliefTouchK0V212"].GetBool();
    }
    if ( value.HasMember( "UseP9PressureReliefTouchK0V212RandomizedPilot" )
         && value["UseP9PressureReliefTouchK0V212RandomizedPilot"].IsBool() )
    {
        mUseP9PressureReliefTouchK0V212RandomizedPilot
            = value["UseP9PressureReliefTouchK0V212RandomizedPilot"].GetBool();
    }
    // Mutual exclusion: never allow conflicting apply flags.
    if ( mUseP9PressureReliefTouchK0 && mUseP9PressureReliefTouchK0V21 )
    {
        mUseP9PressureReliefTouchK0 = false;
        mUseP9PressureReliefTouchK0V21 = false;
    }
    if ( ( mUseP9PressureReliefTouchK0 && mUseP9PressureReliefTouchK0V212 )
         || ( mUseP9PressureReliefTouchK0V21 && mUseP9PressureReliefTouchK0V212 ) )
    {
        mUseP9PressureReliefTouchK0 = false;
        mUseP9PressureReliefTouchK0V21 = false;
        mUseP9PressureReliefTouchK0V212 = false;
    }
    // Pilot and unconditional V212 apply must not both be true.
    if ( mUseP9PressureReliefTouchK0V212RandomizedPilot
         && mUseP9PressureReliefTouchK0V212 )
    {
        mUseP9PressureReliefTouchK0V212 = false;
    }
    if ( value.HasMember( "UseP9HalfSpaceSupport" ) )
    {
        mUseP9HalfSpaceSupport = value["UseP9HalfSpaceSupport"].GetBool();
    }
    if ( value.HasMember( "UseP9HalfSpaceSupportPreSupportU10" ) )
    {
        mUseP9HalfSpaceSupportPreSupportU10
            = value["UseP9HalfSpaceSupportPreSupportU10"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportPreSupportU10Only" ) )
    {
        mP9HalfSpaceSupportPreSupportU10Only
            = value["P9HalfSpaceSupportPreSupportU10Only"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportEnableU10" ) )
    {
        mP9HalfSpaceSupportEnableU10 = value["P9HalfSpaceSupportEnableU10"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportEnableU11" ) )
    {
        mP9HalfSpaceSupportEnableU11 = value["P9HalfSpaceSupportEnableU11"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportHoldCycles" ) )
    {
        mP9HalfSpaceSupportHoldCycles = value["P9HalfSpaceSupportHoldCycles"].GetInt();
    }
    if ( value.HasMember( "P9HalfSpaceSupportTriggerBallWingProgression" ) )
    {
        mP9HalfSpaceSupportTriggerBallWingProgression
            = value["P9HalfSpaceSupportTriggerBallWingProgression"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportReleaseOnP9LeftWing" ) )
    {
        mP9HalfSpaceSupportReleaseOnP9LeftWing
            = value["P9HalfSpaceSupportReleaseOnP9LeftWing"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportReleaseOnPossessionLost" ) )
    {
        mP9HalfSpaceSupportReleaseOnPossessionLost
            = value["P9HalfSpaceSupportReleaseOnPossessionLost"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportReleaseOnTargetMarked" ) )
    {
        mP9HalfSpaceSupportReleaseOnTargetMarked
            = value["P9HalfSpaceSupportReleaseOnTargetMarked"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportReleaseOnReachedAndSafePass" ) )
    {
        mP9HalfSpaceSupportReleaseOnReachedAndSafePass
            = value["P9HalfSpaceSupportReleaseOnReachedAndSafePass"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportExtendOnP9Carrier" ) )
    {
        mP9HalfSpaceSupportExtendOnP9Carrier
            = value["P9HalfSpaceSupportExtendOnP9Carrier"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportExtendCyclesAfterP9Carrier" ) )
    {
        mP9HalfSpaceSupportExtendCyclesAfterP9Carrier
            = value["P9HalfSpaceSupportExtendCyclesAfterP9Carrier"].GetInt();
    }
    if ( value.HasMember( "P9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier" ) )
    {
        mP9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier
            = value["P9HalfSpaceSupportRelaxP9LeftWingReleaseBeforeCarrier"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportP9LeftWingReleaseToleranceCycles" ) )
    {
        mP9HalfSpaceSupportP9LeftWingReleaseToleranceCycles
            = value["P9HalfSpaceSupportP9LeftWingReleaseToleranceCycles"].GetInt();
    }
    if ( value.HasMember( "P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff" ) )
    {
        mP9HalfSpaceSupportRelaxTargetMarkedDuringHandoff
            = value["P9HalfSpaceSupportRelaxTargetMarkedDuringHandoff"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportHeavyMarkDist" ) )
    {
        mP9HalfSpaceSupportHeavyMarkDist = value["P9HalfSpaceSupportHeavyMarkDist"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportU10SlotDx" ) )
    {
        mP9HalfSpaceSupportU10SlotDx = value["P9HalfSpaceSupportU10SlotDx"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportU10SlotInward" ) )
    {
        mP9HalfSpaceSupportU10SlotInward = value["P9HalfSpaceSupportU10SlotInward"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportMinDistToGoal" ) )
    {
        mP9HalfSpaceSupportMinDistToGoal = value["P9HalfSpaceSupportMinDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportMaxDistToGoal" ) )
    {
        mP9HalfSpaceSupportMaxDistToGoal = value["P9HalfSpaceSupportMaxDistToGoal"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportRequireP9CarrierOrKickable" ) )
    {
        mP9HalfSpaceSupportRequireP9CarrierOrKickable
            = value["P9HalfSpaceSupportRequireP9CarrierOrKickable"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportRequireWing" ) )
    {
        mP9HalfSpaceSupportRequireWing = value["P9HalfSpaceSupportRequireWing"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceSupportMaxAssignmentDistance" ) )
    {
        mP9HalfSpaceSupportMaxAssignmentDistance
            = value["P9HalfSpaceSupportMaxAssignmentDistance"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportMinOpponentDist" ) )
    {
        mP9HalfSpaceSupportMinOpponentDist
            = value["P9HalfSpaceSupportMinOpponentDist"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceSupportDebugLog" ) )
    {
        mP9HalfSpaceSupportDebugLog = value["P9HalfSpaceSupportDebugLog"].GetBool();
    }
    if ( value.HasMember( "UseP9U11ShortEscapeSupport" ) )
    {
        mUseP9U11ShortEscapeSupport = value["UseP9U11ShortEscapeSupport"].GetBool();
    }
    if ( value.HasMember( "UseP9U11ShortEscapeUnmarkAssist" ) )
    {
        mUseP9U11ShortEscapeUnmarkAssist = value["UseP9U11ShortEscapeUnmarkAssist"].GetBool();
    }
    if ( value.HasMember( "UseP9U11ShortEscapeSlotGeometryV1" ) )
    {
        mUseP9U11ShortEscapeSlotGeometryV1
            = value["UseP9U11ShortEscapeSlotGeometryV1"].GetBool();
    }
    if ( value.HasMember( "UseP9U11ShortEscapeSlotGeometryV2" ) )
    {
        mUseP9U11ShortEscapeSlotGeometryV2
            = value["UseP9U11ShortEscapeSlotGeometryV2"].GetBool();
    }
    if ( value.HasMember( "UseP9U11ShortEscapeSlotGeometryV3" ) )
    {
        mUseP9U11ShortEscapeSlotGeometryV3
            = value["UseP9U11ShortEscapeSlotGeometryV3"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3MaxInwardPreferred" ) )
    {
        mP9U11ShortEscapeV3MaxInwardPreferred
            = value["P9U11ShortEscapeV3MaxInwardPreferred"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3DeepInwardPenalty" ) )
    {
        mP9U11ShortEscapeV3DeepInwardPenalty
            = value["P9U11ShortEscapeV3DeepInwardPenalty"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3MaxReachAtHandoff" ) )
    {
        mP9U11ShortEscapeV3MaxReachAtHandoff
            = value["P9U11ShortEscapeV3MaxReachAtHandoff"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3BodyDistancePenaltyStart" ) )
    {
        mP9U11ShortEscapeV3BodyDistancePenaltyStart
            = value["P9U11ShortEscapeV3BodyDistancePenaltyStart"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3ForwardDxMin" ) )
    {
        mP9U11ShortEscapeV3ForwardDxMin
            = value["P9U11ShortEscapeV3ForwardDxMin"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3LateralBadRatio" ) )
    {
        mP9U11ShortEscapeV3LateralBadRatio
            = value["P9U11ShortEscapeV3LateralBadRatio"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3PreferDx3In8" ) )
    {
        mP9U11ShortEscapeV3PreferDx3In8
            = value["P9U11ShortEscapeV3PreferDx3In8"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3PreferDx3In10" ) )
    {
        mP9U11ShortEscapeV3PreferDx3In10
            = value["P9U11ShortEscapeV3PreferDx3In10"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeV3PreferDx4In8" ) )
    {
        mP9U11ShortEscapeV3PreferDx4In8
            = value["P9U11ShortEscapeV3PreferDx4In8"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeHandoffFreezeCycles" ) )
    {
        mP9U11ShortEscapeHandoffFreezeCycles
            = value["P9U11ShortEscapeHandoffFreezeCycles"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeRetargetMaxMoveWithoutHeavyMark" ) )
    {
        mP9U11ShortEscapeRetargetMaxMoveWithoutHeavyMark
            = value["P9U11ShortEscapeRetargetMaxMoveWithoutHeavyMark"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeReachSoftGateCycles" ) )
    {
        mP9U11ShortEscapeReachSoftGateCycles
            = value["P9U11ShortEscapeReachSoftGateCycles"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeDx4In10Penalty" ) )
    {
        mP9U11ShortEscapeDx4In10Penalty
            = value["P9U11ShortEscapeDx4In10Penalty"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeAllowRetargetIfHeavilyMarked" ) )
    {
        mP9U11ShortEscapeAllowRetargetIfHeavilyMarked
            = value["P9U11ShortEscapeAllowRetargetIfHeavilyMarked"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeDx" ) )
    {
        mP9U11ShortEscapeDx = value["P9U11ShortEscapeDx"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeInward" ) )
    {
        mP9U11ShortEscapeInward = value["P9U11ShortEscapeInward"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeHoldCycles" ) )
    {
        mP9U11ShortEscapeHoldCycles = value["P9U11ShortEscapeHoldCycles"].GetInt();
    }
    if ( value.HasMember( "P9U11ShortEscapeExtendOnP9Carrier" ) )
    {
        mP9U11ShortEscapeExtendOnP9Carrier
            = value["P9U11ShortEscapeExtendOnP9Carrier"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeExtendCyclesAfterP9Carrier" ) )
    {
        mP9U11ShortEscapeExtendCyclesAfterP9Carrier
            = value["P9U11ShortEscapeExtendCyclesAfterP9Carrier"].GetInt();
    }
    if ( value.HasMember( "P9U11ShortEscapeRelaxTargetMarkedDuringHandoff" ) )
    {
        mP9U11ShortEscapeRelaxTargetMarkedDuringHandoff
            = value["P9U11ShortEscapeRelaxTargetMarkedDuringHandoff"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeHeavyMarkDist" ) )
    {
        mP9U11ShortEscapeHeavyMarkDist = value["P9U11ShortEscapeHeavyMarkDist"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMinP9X" ) )
    {
        mP9U11ShortEscapeMinP9DistToGoal = value["P9U11ShortEscapeMinP9X"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMaxP9X" ) )
    {
        mP9U11ShortEscapeMaxP9DistToGoal = value["P9U11ShortEscapeMaxP9X"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMinP9DistToGoal" ) )
    {
        mP9U11ShortEscapeMinP9DistToGoal = value["P9U11ShortEscapeMinP9DistToGoal"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMaxP9DistToGoal" ) )
    {
        mP9U11ShortEscapeMaxP9DistToGoal = value["P9U11ShortEscapeMaxP9DistToGoal"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeReleaseOnPossessionLost" ) )
    {
        mP9U11ShortEscapeReleaseOnPossessionLost
            = value["P9U11ShortEscapeReleaseOnPossessionLost"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeReleaseOnP9LeftWing" ) )
    {
        mP9U11ShortEscapeReleaseOnP9LeftWing
            = value["P9U11ShortEscapeReleaseOnP9LeftWing"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeReleaseOnTargetMarked" ) )
    {
        mP9U11ShortEscapeReleaseOnTargetMarked
            = value["P9U11ShortEscapeReleaseOnTargetMarked"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeReleaseOnReachedAndSafePass" ) )
    {
        mP9U11ShortEscapeReleaseOnReachedAndSafePass
            = value["P9U11ShortEscapeReleaseOnReachedAndSafePass"].GetBool();
    }
    if ( value.HasMember( "P9U11ShortEscapeMinDistP9ToTarget" ) )
    {
        mP9U11ShortEscapeMinDistP9ToTarget
            = value["P9U11ShortEscapeMinDistP9ToTarget"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMaxDistP9ToTarget" ) )
    {
        mP9U11ShortEscapeMaxDistP9ToTarget
            = value["P9U11ShortEscapeMaxDistP9ToTarget"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMaxAssignmentDistance" ) )
    {
        mP9U11ShortEscapeMaxAssignmentDistance
            = value["P9U11ShortEscapeMaxAssignmentDistance"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeMinOpponentDist" ) )
    {
        mP9U11ShortEscapeMinOpponentDist
            = value["P9U11ShortEscapeMinOpponentDist"].GetDouble();
    }
    if ( value.HasMember( "P9U11ShortEscapeP9LeftWingToleranceCycles" ) )
    {
        mP9U11ShortEscapeP9LeftWingToleranceCycles
            = value["P9U11ShortEscapeP9LeftWingToleranceCycles"].GetInt();
    }
    if ( value.HasMember( "UseP9U10WingEscapePreference" ) )
    {
        mUseP9U10WingEscapePreference = value["UseP9U10WingEscapePreference"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMaxBonus" ) )
    {
        mP9U10WingEscapePreferenceMaxBonus
            = value["P9U10WingEscapePreferenceMaxBonus"].GetDouble();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMaxGap" ) )
    {
        mP9U10WingEscapePreferenceMaxGap
            = value["P9U10WingEscapePreferenceMaxGap"].GetDouble();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMinU10MarkDist" ) )
    {
        mP9U10WingEscapePreferenceMinU10MarkDist
            = value["P9U10WingEscapePreferenceMinU10MarkDist"].GetDouble();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceRequireSafe" ) )
    {
        mP9U10WingEscapePreferenceRequireSafe
            = value["P9U10WingEscapePreferenceRequireSafe"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceRequireSelectedWingDribble" ) )
    {
        mP9U10WingEscapePreferenceRequireSelectedWingDribble
            = value["P9U10WingEscapePreferenceRequireSelectedWingDribble"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceRequirePresupportOrIsolation" ) )
    {
        mP9U10WingEscapePreferenceRequirePresupportOrIsolation
            = value["P9U10WingEscapePreferenceRequirePresupportOrIsolation"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter" ) )
    {
        mP9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter
            = value["P9U10WingEscapePreferenceRequireTargetHalfSpaceOrCenter"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceBlockBackwardPass" ) )
    {
        mP9U10WingEscapePreferenceBlockBackwardPass
            = value["P9U10WingEscapePreferenceBlockBackwardPass"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMinForwardDx" ) )
    {
        mP9U10WingEscapePreferenceMinForwardDx
            = value["P9U10WingEscapePreferenceMinForwardDx"].GetDouble();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceRequireBallTowardTarget" ) )
    {
        mP9U10WingEscapePreferenceRequireBallTowardTarget
            = value["P9U10WingEscapePreferenceRequireBallTowardTarget"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceRequireSmartKickSuccess" ) )
    {
        mP9U10WingEscapePreferenceRequireSmartKickSuccess
            = value["P9U10WingEscapePreferenceRequireSmartKickSuccess"].GetBool();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMaxReceiverCycle" ) )
    {
        mP9U10WingEscapePreferenceMaxReceiverCycle
            = value["P9U10WingEscapePreferenceMaxReceiverCycle"].GetInt();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMaxPassAngleAbs" ) )
    {
        mP9U10WingEscapePreferenceMaxPassAngleAbs
            = value["P9U10WingEscapePreferenceMaxPassAngleAbs"].GetDouble();
    }
    if ( value.HasMember( "P9U10WingEscapePreferenceMinCarrierOpponentDist" ) )
    {
        mP9U10WingEscapePreferenceMinCarrierOpponentDist
            = value["P9U10WingEscapePreferenceMinCarrierOpponentDist"].GetDouble();
    }
    if ( value.HasMember( "UseP9U10MacroHalfSpaceSupport" ) )
    {
        mUseP9U10MacroHalfSpaceSupport = value["UseP9U10MacroHalfSpaceSupport"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMinBallX" ) )
    {
        mP9U10MacroHalfSpaceMinBallX = value["P9U10MacroHalfSpaceMinBallX"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMaxBallX" ) )
    {
        mP9U10MacroHalfSpaceMaxBallX = value["P9U10MacroHalfSpaceMaxBallX"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMinAbsBallY" ) )
    {
        mP9U10MacroHalfSpaceMinAbsBallY = value["P9U10MacroHalfSpaceMinAbsBallY"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceRequirePossession" ) )
    {
        mP9U10MacroHalfSpaceRequirePossession
            = value["P9U10MacroHalfSpaceRequirePossession"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceRequireP9Wide" ) )
    {
        mP9U10MacroHalfSpaceRequireP9Wide
            = value["P9U10MacroHalfSpaceRequireP9Wide"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceRequireOffensiveThirdOrBuild" ) )
    {
        mP9U10MacroHalfSpaceRequireOffensiveThirdOrBuild
            = value["P9U10MacroHalfSpaceRequireOffensiveThirdOrBuild"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMaxMoveDist" ) )
    {
        mP9U10MacroHalfSpaceMaxMoveDist
            = value["P9U10MacroHalfSpaceMaxMoveDist"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTargetDx" ) )
    {
        mP9U10MacroHalfSpaceTargetDx = value["P9U10MacroHalfSpaceTargetDx"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTargetInward" ) )
    {
        mP9U10MacroHalfSpaceTargetInward
            = value["P9U10MacroHalfSpaceTargetInward"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMaxAbsY" ) )
    {
        mP9U10MacroHalfSpaceMaxAbsY = value["P9U10MacroHalfSpaceMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMinMarkDist" ) )
    {
        mP9U10MacroHalfSpaceMinMarkDist
            = value["P9U10MacroHalfSpaceMinMarkDist"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceReleaseWhenBallCentral" ) )
    {
        mP9U10MacroHalfSpaceReleaseWhenBallCentral
            = value["P9U10MacroHalfSpaceReleaseWhenBallCentral"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceReleaseWhenDefense" ) )
    {
        mP9U10MacroHalfSpaceReleaseWhenDefense
            = value["P9U10MacroHalfSpaceReleaseWhenDefense"].GetBool();
    }
    if ( value.HasMember( "UseP9U10MacroHalfSpaceSupportReachStable" ) )
    {
        mUseP9U10MacroHalfSpaceSupportReachStable
            = value["UseP9U10MacroHalfSpaceSupportReachStable"].GetBool();
    }
    if ( value.HasMember( "UseP9U10MacroHalfSpaceSupportLeadPocket" ) )
    {
        mUseP9U10MacroHalfSpaceSupportLeadPocket
            = value["UseP9U10MacroHalfSpaceSupportLeadPocket"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceHoldMinCycles" ) )
    {
        mP9U10MacroHalfSpaceHoldMinCycles
            = value["P9U10MacroHalfSpaceHoldMinCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceFreezeTargetDuringHold" ) )
    {
        mP9U10MacroHalfSpaceFreezeTargetDuringHold
            = value["P9U10MacroHalfSpaceFreezeTargetDuringHold"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpacePossessionGraceCycles" ) )
    {
        mP9U10MacroHalfSpacePossessionGraceCycles
            = value["P9U10MacroHalfSpacePossessionGraceCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceBallXGraceCycles" ) )
    {
        mP9U10MacroHalfSpaceBallXGraceCycles
            = value["P9U10MacroHalfSpaceBallXGraceCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceEarlyBuildMinBallX" ) )
    {
        mP9U10MacroHalfSpaceEarlyBuildMinBallX
            = value["P9U10MacroHalfSpaceEarlyBuildMinBallX"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceEarlyBuildRequireP9Wide" ) )
    {
        mP9U10MacroHalfSpaceEarlyBuildRequireP9Wide
            = value["P9U10MacroHalfSpaceEarlyBuildRequireP9Wide"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceEarlyBuildRequireBallSide" ) )
    {
        mP9U10MacroHalfSpaceEarlyBuildRequireBallSide
            = value["P9U10MacroHalfSpaceEarlyBuildRequireBallSide"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceKeepWhileReducingDistance" ) )
    {
        mP9U10MacroHalfSpaceKeepWhileReducingDistance
            = value["P9U10MacroHalfSpaceKeepWhileReducingDistance"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceReleaseOnlyAfterHold" ) )
    {
        mP9U10MacroHalfSpaceReleaseOnlyAfterHold
            = value["P9U10MacroHalfSpaceReleaseOnlyAfterHold"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceMaxHoldCycles" ) )
    {
        mP9U10MacroHalfSpaceMaxHoldCycles
            = value["P9U10MacroHalfSpaceMaxHoldCycles"].GetInt();
    }
    if ( value.HasMember( "UseP9U10MacroHalfSpaceSupportTimingSync" ) )
    {
        mUseP9U10MacroHalfSpaceSupportTimingSync
            = value["UseP9U10MacroHalfSpaceSupportTimingSync"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncHoldMinCycles" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncHoldMinCycles
            = value["P9U10MacroHalfSpaceTimingSyncHoldMinCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncMaxHoldCycles" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncMaxHoldCycles
            = value["P9U10MacroHalfSpaceTimingSyncMaxHoldCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncFreezeCycles" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncFreezeCycles
            = value["P9U10MacroHalfSpaceTimingSyncFreezeCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncEarlyBuildMinBallX" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncEarlyBuildMinBallX
            = value["P9U10MacroHalfSpaceTimingSyncEarlyBuildMinBallX"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncEarlyBuildPreferredBallX" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncEarlyBuildPreferredBallX
            = value["P9U10MacroHalfSpaceTimingSyncEarlyBuildPreferredBallX"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncPossessionGraceCycles" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncPossessionGraceCycles
            = value["P9U10MacroHalfSpaceTimingSyncPossessionGraceCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncBallSideGraceCycles" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncBallSideGraceCycles
            = value["P9U10MacroHalfSpaceTimingSyncBallSideGraceCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncUseTwoStageTarget" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncUseTwoStageTarget
            = value["P9U10MacroHalfSpaceTimingSyncUseTwoStageTarget"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncEarlyUseBallRef" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncEarlyUseBallRef
            = value["P9U10MacroHalfSpaceTimingSyncEarlyUseBallRef"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenP9Wide" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenP9Wide
            = value["P9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenP9Wide"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenPassTo9Candidate" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenPassTo9Candidate
            = value["P9U10MacroHalfSpaceTimingSyncSwitchToP9RefWhenPassTo9Candidate"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncMaxLeadDx" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncMaxLeadDx
            = value["P9U10MacroHalfSpaceTimingSyncMaxLeadDx"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncMinPocketDx" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncMinPocketDx
            = value["P9U10MacroHalfSpaceTimingSyncMinPocketDx"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceTimingSyncMaxTargetMovePerCycle" ) )
    {
        mP9U10MacroHalfSpaceTimingSyncMaxTargetMovePerCycle
            = value["P9U10MacroHalfSpaceTimingSyncMaxTargetMovePerCycle"].GetDouble();
    }
    if ( value.HasMember( "UseP9U10MacroHalfSpaceSupportStageLock" ) )
    {
        mUseP9U10MacroHalfSpaceSupportStageLock
            = value["UseP9U10MacroHalfSpaceSupportStageLock"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockMinBallRefCycles" ) )
    {
        mP9U10MacroHalfSpaceStageLockMinBallRefCycles
            = value["P9U10MacroHalfSpaceStageLockMinBallRefCycles"].GetInt();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockRequireBodyProgress" ) )
    {
        mP9U10MacroHalfSpaceStageLockRequireBodyProgress
            = value["P9U10MacroHalfSpaceStageLockRequireBodyProgress"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockSwitchOnlyAfterReachOrAge" ) )
    {
        mP9U10MacroHalfSpaceStageLockSwitchOnlyAfterReachOrAge
            = value["P9U10MacroHalfSpaceStageLockSwitchOnlyAfterReachOrAge"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockReachDist" ) )
    {
        mP9U10MacroHalfSpaceStageLockReachDist
            = value["P9U10MacroHalfSpaceStageLockReachDist"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockMaxSwitchTargetJump" ) )
    {
        mP9U10MacroHalfSpaceStageLockMaxSwitchTargetJump
            = value["P9U10MacroHalfSpaceStageLockMaxSwitchTargetJump"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockSwitchSmoothing" ) )
    {
        mP9U10MacroHalfSpaceStageLockSwitchSmoothing
            = value["P9U10MacroHalfSpaceStageLockSwitchSmoothing"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockUseAlignedOnlyBeforeReach" ) )
    {
        mP9U10MacroHalfSpaceStageLockUseAlignedOnlyBeforeReach
            = value["P9U10MacroHalfSpaceStageLockUseAlignedOnlyBeforeReach"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach" ) )
    {
        mP9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach
            = value["P9U10MacroHalfSpaceStageLockMaxLeadDxBeforeReach"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach" ) )
    {
        mP9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach
            = value["P9U10MacroHalfSpaceStageLockMaxLeadDxAfterReach"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockKeepBallRefIfP9RunsAway" ) )
    {
        mP9U10MacroHalfSpaceStageLockKeepBallRefIfP9RunsAway
            = value["P9U10MacroHalfSpaceStageLockKeepBallRefIfP9RunsAway"].GetBool();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockP9RunAwayDist" ) )
    {
        mP9U10MacroHalfSpaceStageLockP9RunAwayDist
            = value["P9U10MacroHalfSpaceStageLockP9RunAwayDist"].GetDouble();
    }
    if ( value.HasMember( "P9U10MacroHalfSpaceStageLockBodyPocketTargetDist" ) )
    {
        mP9U10MacroHalfSpaceStageLockBodyPocketTargetDist
            = value["P9U10MacroHalfSpaceStageLockBodyPocketTargetDist"].GetDouble();
    }
    if ( value.HasMember( "UseP9HalfSpaceReceivePocket" ) )
    {
        mUseP9HalfSpaceReceivePocket = value["UseP9HalfSpaceReceivePocket"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMinBallX" ) )
    {
        mP9HalfSpaceReceivePocketMinBallX = value["P9HalfSpaceReceivePocketMinBallX"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMaxBallX" ) )
    {
        mP9HalfSpaceReceivePocketMaxBallX = value["P9HalfSpaceReceivePocketMaxBallX"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMinP9X" ) )
    {
        mP9HalfSpaceReceivePocketMinP9X = value["P9HalfSpaceReceivePocketMinP9X"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMaxP9X" ) )
    {
        mP9HalfSpaceReceivePocketMaxP9X = value["P9HalfSpaceReceivePocketMaxP9X"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMinAbsY" ) )
    {
        mP9HalfSpaceReceivePocketMinAbsY = value["P9HalfSpaceReceivePocketMinAbsY"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMaxAbsY" ) )
    {
        mP9HalfSpaceReceivePocketMaxAbsY = value["P9HalfSpaceReceivePocketMaxAbsY"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketTargetAbsY" ) )
    {
        mP9HalfSpaceReceivePocketTargetAbsY = value["P9HalfSpaceReceivePocketTargetAbsY"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMaxMoveFromHome" ) )
    {
        mP9HalfSpaceReceivePocketMaxMoveFromHome
            = value["P9HalfSpaceReceivePocketMaxMoveFromHome"].GetDouble();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketRequirePossession" ) )
    {
        mP9HalfSpaceReceivePocketRequirePossession
            = value["P9HalfSpaceReceivePocketRequirePossession"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketRequireOffBall" ) )
    {
        mP9HalfSpaceReceivePocketRequireOffBall
            = value["P9HalfSpaceReceivePocketRequireOffBall"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketReleaseWhenCarrier" ) )
    {
        mP9HalfSpaceReceivePocketReleaseWhenCarrier
            = value["P9HalfSpaceReceivePocketReleaseWhenCarrier"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketReleaseWhenDefense" ) )
    {
        mP9HalfSpaceReceivePocketReleaseWhenDefense
            = value["P9HalfSpaceReceivePocketReleaseWhenDefense"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMinHoldCycles" ) )
    {
        mP9HalfSpaceReceivePocketMinHoldCycles
            = value["P9HalfSpaceReceivePocketMinHoldCycles"].GetInt();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketMaxHoldCycles" ) )
    {
        mP9HalfSpaceReceivePocketMaxHoldCycles
            = value["P9HalfSpaceReceivePocketMaxHoldCycles"].GetInt();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketPossessionGraceCycles" ) )
    {
        mP9HalfSpaceReceivePocketPossessionGraceCycles
            = value["P9HalfSpaceReceivePocketPossessionGraceCycles"].GetInt();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketAllowProbablePossession" ) )
    {
        mP9HalfSpaceReceivePocketAllowProbablePossession
            = value["P9HalfSpaceReceivePocketAllowProbablePossession"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketAllowRecentPossession" ) )
    {
        mP9HalfSpaceReceivePocketAllowRecentPossession
            = value["P9HalfSpaceReceivePocketAllowRecentPossession"].GetBool();
    }
    if ( value.HasMember( "P9HalfSpaceReceivePocketRecentPossessionCycles" ) )
    {
        mP9HalfSpaceReceivePocketRecentPossessionCycles
            = value["P9HalfSpaceReceivePocketRecentPossessionCycles"].GetInt();
    }
    if(value.HasMember("UnmarkingAlgorithms"))
    {
        for (SizeType i = 0; i < value["UnmarkingAlgorithms"].GetArray().Size(); i++){
            mUnmarkingAlgorithms.emplace_back(value["UnmarkingAlgorithms"].GetArray()[i].GetString());
        }
    }
    if(value.HasMember("MainUnmarkPassPredictionDNN")){
        mMainUnmarkPassPredictionDNN = value["MainUnmarkPassPredictionDNN"].GetString();
        if(value.HasMember("UseUnmarkPassPredictionDNN")){
            mUseUnmarkPassPredictionDNN = value["UseUnmarkPassPredictionDNN"].GetBool();
        }
    }
    if(value.HasMember("UseThPassSimInVoroScape")){
        mUseThPassSimInVoroScape = value["UseThPassSimInVoroScape"].GetBool();
    }
}

DefenseMoveSetting::DefenseMoveSetting(Value & value){
    if(value.HasMember("BackBlockMaxXToDefHPosX")){
        mBackBlockMaxXToDefHPosX = value["BackBlockMaxXToDefHPosX"].GetDouble();
    }
    if(value.HasMember("BlockGoToOppPos")){
        mBlockGoToOppPos = value["BlockGoToOppPos"].GetBool();
    }
    if(value.HasMember("GoToDefendX")){
        mGoToDefendX = value["GoToDefendX"].GetBool();
    }
    if(value.HasMember("FixThMarkY")){
        mFixThMarkY = value["FixThMarkY"].GetBool();
    }
    if(value.HasMember("PassBlock")){
        mUsePassBlock = value["PassBlock"].GetBool();
    }
    if(value.HasMember("StartMidMark")){
        mStartMidMark = value["StartMidMark"].GetDouble();
    }
    if(value.HasMember("StaticOffensiveOpp")){
        for (SizeType i = 0; i < value["StaticOffensiveOpp"].GetArray().Size(); i++){
            mStaticOffensiveOpp.push_back(value["StaticOffensiveOpp"].GetArray()[i].GetInt());
        }
    }else{
        mStaticOffensiveOpp.push_back(9);
        mStaticOffensiveOpp.push_back(10);
        mStaticOffensiveOpp.push_back(11);
    }
    if(value.HasMember("MidTh_PosFinderHPosXNegativeTerm")){
        mMidTh_PosFinderHPosXNegativeTerm = value["MidTh_PosFinderHPosXNegativeTerm"].GetDouble();
    }
    if(value.HasMember("MidTh_PosFinderBackDistXPlusTerm")){
        mMidTh_PosFinderBackDistXPlusTerm = value["MidTh_PosFinderBackDistXPlusTerm"].GetDouble();
    }
    if(value.HasMember("BlockZ_CB_Next")){
        mBlockZ_CB_Next = value["BlockZ_CB_Next"].GetDouble();
    }
    if(value.HasMember("BlockZ_CB_Forward")){
        mBlockZ_CB_Forward = value["BlockZ_CB_Forward"].GetDouble();
    }
    if(value.HasMember("BlockZ_LB_RB_Forward")){
        mBlockZ_LB_RB_Forward = value["BlockZ_LB_RB_Forward"].GetDouble();
    }
    if(value.HasMember("MidTh_BackInMark")){
        mMidTh_BackInMark = value["MidTh_BackInMark"].GetBool();
    }
    if(value.HasMember("MidTh_BackInBlock")){
        mMidTh_BackInBlock = value["MidTh_BackInBlock"].GetBool();
    }
    if(value.HasMember("MidTh_HalfInMark")){
        mMidTh_HalfInMark = value["MidTh_HalfInMark"].GetBool();
    }
    if(value.HasMember("MidTh_HalfInBlock")){
        mMidTh_HalfInBlock = value["MidTh_HalfInBlock"].GetBool();
    }
    if(value.HasMember("MidTh_ForwardInMark")){
        mMidTh_ForwardInMark = value["MidTh_ForwardInMark"].GetBool();
    }
    if(value.HasMember("MidTh_ForwardInBlock")){
        mMidTh_ForwardInBlock = value["MidTh_ForwardInBlock"].GetBool();
    }
    if(value.HasMember("MidTh_RemoveNearOpps")){
        mMidTh_RemoveNearOpps = value["MidTh_RemoveNearOpps"].GetBool();
    }
    if(value.HasMember("MidTh_DistanceNearOpps")){
        mMidTh_DistanceNearOpps = value["MidTh_DistanceNearOpps"].GetDouble();
    }
    if(value.HasMember("MidTh_XNearOpps")){
        mMidTh_XNearOpps = value["MidTh_XNearOpps"].GetDouble();
    }
    if(value.HasMember("MidTh_PosDistZ")){
        mMidTh_PosDistZ = value["MidTh_PosDistZ"].GetDouble();
    }
    if(value.HasMember("MidTh_HPosDistZ")){
        mMidTh_HPosDistZ = value["MidTh_HPosDistZ"].GetDouble();
    }
    if(value.HasMember("MidTh_PosMaxDistMark")){
        mMidTh_PosMaxDistMark = value["MidTh_PosMaxDistMark"].GetDouble();
    }
    if(value.HasMember("MidTh_HPosMaxDistMark")){
        mMidTh_HPosMaxDistMark = value["MidTh_HPosMaxDistMark"].GetDouble();
    }
    if(value.HasMember("MidTh_HPosYMaxDistMark")){
        mMidTh_HPosYMaxDistMark = value["MidTh_HPosYMaxDistMark"].GetDouble();
    }
    if(value.HasMember("MidTh_PosMaxDistBlock")){
        mMidTh_PosMaxDistBlock = value["MidTh_PosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("MidTh_HPosMaxDistBlock")){
        mMidTh_HPosMaxDistBlock = value["MidTh_HPosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("MidTh_HPosYMaxDistBlock")){
        mMidTh_HPosYMaxDistBlock = value["MidTh_HPosYMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("MidProj_HPosMaxDistBlock")){
        mMidProj_HPosMaxDistBlock = value["MidProj_HPosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("MidProj_HPosMaxDistBlock")){
        mMidProj_HPosMaxDistBlock = value["MidProj_HPosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("MidNear_StartX")){
        mMidNear_StartX = value["MidNear_StartX"].GetDouble();
    }
    if(value.HasMember("MidNear_BackInMark")){
        mMidNear_BackInMark = value["MidNear_BackInMark"].GetBool();
    }
    if(value.HasMember("MidNear_BackInBlock")){
        mMidNear_BackInBlock = value["MidNear_BackInBlock"].GetBool();
    }
    if(value.HasMember("MidNear_HalfInMark")){
        mMidNear_HalfInMark = value["MidNear_HalfInMark"].GetBool();
    }
    if(value.HasMember("MidNear_HalfInBlock")){
        mMidNear_HalfInBlock = value["MidNear_HalfInBlock"].GetBool();
    }
    if(value.HasMember("MidNear_ForwardInMark")){
        mMidNear_ForwardInMark = value["MidNear_ForwardInMark"].GetBool();
    }
    if(value.HasMember("MidNear_ForwardInBlock")){
        mMidNear_ForwardInBlock = value["MidNear_ForwardInBlock"].GetBool();
    }
    if(value.HasMember("MidNear_OppsDistXToBall")){
        mMidNear_OppsDistXToBall = value["MidNear_OppsDistXToBall"].GetDouble();
    }
    if(value.HasMember("MidNear_OppsDistXToHPos2X")){
        mMidNear_OppsDistXToHPos2X = value["MidNear_OppsDistXToHPos2X"].GetDouble();
    }
    if(value.HasMember("MidNear_PosMaxDistMark")){
        mMidNear_PosMaxDistMark = value["MidNear_PosMaxDistMark"].GetDouble();
    }
    if(value.HasMember("MidNear_HPosMaxDistBlock")){
        mMidNear_HPosMaxDistBlock = value["MidNear_HPosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("MidNear_PosMaxDistMark")){
        mMidNear_PosMaxDistMark = value["MidNear_PosMaxDistMark"].GetDouble();
    }
    if(value.HasMember("MidNear_HPosMaxDistBlock")){
        mMidNear_HPosMaxDistBlock = value["MidNear_HPosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("Goal_ForwardInMark")){
        mGoal_ForwardInMark = value["Goal_ForwardInMark"].GetBool();
    }
    if(value.HasMember("Goal_ForwardInBlock")){
        mGoal_ForwardInBlock = value["Goal_ForwardInBlock"].GetBool();
    }
    if(value.HasMember("Goal_PosMaxDistMark")){
        mGoal_PosMaxDistMark = value["Goal_PosMaxDistMark"].GetDouble();
    }
    if(value.HasMember("Goal_HPosMaxDistMark")){
        mGoal_HPosMaxDistMark = value["Goal_HPosMaxDistMark"].GetDouble();
    }
    if(value.HasMember("Goal_OffsideMaxDistMark")){
        mGoal_OffsideMaxDistMark = value["Goal_OffsideMaxDistMark"].GetDouble();
    }
    if(value.HasMember("Goal_PosMaxDistBlock")){
        mGoal_PosMaxDistBlock = value["Goal_PosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("Goal_HPosMaxDistBlock")){
        mGoal_HPosMaxDistBlock = value["Goal_HPosMaxDistBlock"].GetDouble();
    }
    if(value.HasMember("Goal_OffsideMaxDistBlock")){
        mGoal_OffsideMaxDistBlock = value["Goal_OffsideMaxDistBlock"].GetDouble();
    }
}

void Setting::SetTeamName(string ourTeamName, string theirTeamName){
    if((ourTeamName.length() == 0 && theirTeamName.length() == 0) || mSeted)
        return;
    mSeted = true;
    FILE* fp = fopen("./data/settings/teams.conf", "r");
    if(!fp) return;
    char readBuffer[65536];
    FileReadStream is(fp, readBuffer, sizeof(readBuffer));
    Document d;
    d.ParseStream(is);
    fclose(fp);
    for(auto & t: d.GetObject()){
        if(t.value.IsString())
            mTeamsConfig[t.name.GetString()] = t.value.GetString();
    }
    // Load our team config first (Pimentao_Verde base behaviour)
    if(ourTeamName.length() > 0 && mTeamsConfig.find(ourTeamName) != mTeamsConfig.end()){
        mJsonPath = mTeamsConfig[ourTeamName];
        ReadJson();
    }
    // Override with opponent-specific config if present
    if(theirTeamName.length() > 0 && mTeamsConfig.find(theirTeamName) != mTeamsConfig.end()){
        mJsonPath = mTeamsConfig[theirTeamName];
        ReadJson();
    }
}

void Setting::ReadJson(){
    if(mJsonPath.length() == 0)
        return;
    std::cout<<"Read Setting: "<<mJsonPath.c_str()<<std::endl;
    FILE* fp = fopen(mJsonPath.c_str(), "r");
    char readBuffer[65536];
    FileReadStream is(fp, readBuffer, sizeof(readBuffer));
    Document d;
    d.ParseStream(is);
    fclose(fp);
    if(d.HasMember("Strategy")){
        delete mStrategySetting;
        mStrategySetting = new StrategySetting(d["Strategy"]);
    }
    if(d.HasMember("ChainAction")){
        delete mChainAction;
        mChainAction = new ChainActionSetting(d["ChainAction"]);
    }
    if(d.HasMember("Neck")){
        delete mNeck;
        mNeck = new NeckSetting(d["Neck"]);
    }
    if(d.HasMember("OffensiveMove")){
        delete mOffensiveMove;
        mOffensiveMove = new OffensiveMoveSetting(d["OffensiveMove"]);
    }
    if(d.HasMember("DefenseMove")){
        delete mDefenseMove;
        mDefenseMove = new DefenseMoveSetting(d["DefenseMove"]);
    }
    if ( d.HasMember( "GameAnalysis" ) )
    {
        delete mGameAnalysis;
        mGameAnalysis = new GameAnalysisSetting( d["GameAnalysis"] );
    }
}
