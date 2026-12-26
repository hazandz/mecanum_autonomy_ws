#include <gtest/gtest.h>
#include <functional>
#include <limits>
#include <vector>

#include "mecanum_sim_backend/receipt_gate.hpp"

using namespace mecanum_sim_backend;
namespace
{
GateBinding Binding()
{
  GateBinding b; b.session_id = "run-1"; b.config_hash = std::string(64, 'a');
  b.final_publisher_instance_id = 81; b.safe_stop_source_instance_id = 9;
  b.policy_source_instance_id = 10; b.next_safe_stop_sequence = 1;
  b.barrier_stamp_ns = 1'000; b.episode_generation = 2; b.reset_epoch = 3;
  b.runtime_generation = 4; b.expected_step_index = 1; b.next_policy_sequence = 1;
  b.expected_transition_id = "policy-uuid-1"; return b;
}
ReceiptFacts Anchor()
{
  ReceiptFacts r; r.session_id = "run-1"; r.config_hash = std::string(64, 'a');
  r.key = {81, 100}; r.episode_generation = 2; r.reset_epoch = 3;
  r.runtime_generation = 4; r.source = 4; r.sequence = 1;
  r.source_instance_id = 9; r.stamp_ns = 1'001; r.frame_id = "base_link";
  return r;
}
ReceiptFacts Policy()
{
  auto r = Anchor(); r.key.publish_sequence = 101; r.stamp_ns = 1'002; r.step_index = 1;
  r.transition_id = "policy-uuid-1"; r.source = 1; r.sequence = 1;
  r.source_instance_id = 10; r.twist = {0.25, -0.20, 0.0, 0.0, 0.0, 0.80};
  return r;
}
void AcceptAnchor(ReceiptGate &gate)
{
  ASSERT_TRUE(gate.Enqueue(Anchor(), 2'000));
  EXPECT_EQ(gate.ConsumeNext(2'000, 2'000).disposition, GateDisposition::Anchored);
}
}

TEST(ReceiptGate, RequiresBoundPostBarrierSafeStopAnchorAndNextPolicy)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  ASSERT_TRUE(gate.Enqueue(Policy(), 2'100));
  const auto accepted = gate.ConsumeNext(2'100, 2'100);
  EXPECT_EQ(accepted.disposition, GateDisposition::Applied);
  EXPECT_TRUE(accepted.refresh_watchdog);
  EXPECT_EQ(gate.Watermark(), 101U);
}

TEST(ReceiptGate, SamplesSteadyClockAtConsumptionBoundary)
{
  ReceiptGate gate(Binding());
  ASSERT_TRUE(gate.Enqueue(Anchor(), 2'100));
  std::int64_t observed_steady_ns = 2'000;  // Snapshot predates the queued receipt.
  bool clock_read = false;
  const auto consumed = gate.ConsumeNextAtCurrentTime(2'000, [&]() {
    clock_read = true;
    observed_steady_ns = 2'200;  // Fresh sample at the consumption boundary.
    return observed_steady_ns;
  });
  EXPECT_TRUE(clock_read);
  EXPECT_EQ(consumed.steady_now_ns, 2'200);
  EXPECT_EQ(consumed.result.disposition, GateDisposition::Anchored);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), 2'100);
}

TEST(ReceiptGate, ExactDuplicateDoesNotRefreshWatchdog)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate); auto r = Policy();
  ASSERT_TRUE(gate.Enqueue(r, 2'100)); EXPECT_EQ(gate.ConsumeNext(2'100, 2'100).disposition, GateDisposition::Applied);
  ASSERT_TRUE(gate.Enqueue(r, 3'000));
  const auto duplicate = gate.ConsumeNext(3'000, 3'000);
  EXPECT_EQ(duplicate.disposition, GateDisposition::Duplicate);
  EXPECT_FALSE(duplicate.refresh_watchdog);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), 2'100);
}

TEST(ReceiptGate, SameKeyChangedPayloadFaults)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate); auto r = Policy();
  ASSERT_TRUE(gate.Enqueue(r, 2'100)); (void)gate.ConsumeNext(2'100, 2'100);
  r.twist[1] = 0.1; ASSERT_TRUE(gate.Enqueue(r, 2'200));
  EXPECT_EQ(gate.ConsumeNext(2'200, 2'200).reason, "publication_key_content_conflict");
}

TEST(ReceiptGate, NativeMutatedTransitionIdentityFailsClosed)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto received = Policy();
  const auto published_transition_id = received.transition_id;
  received.transition_id += ".b23-injected-mismatch";
  ASSERT_TRUE(gate.Enqueue(received, 2'100));
  const auto result = gate.ConsumeNext(2'100, 2'100);
  EXPECT_EQ(result.disposition, GateDisposition::Faulted);
  EXPECT_EQ(result.reason, "policy_issuance_binding_mismatch");
  EXPECT_EQ(gate.Watermark(), 100U);
  EXPECT_NE(published_transition_id, received.transition_id);
}

TEST(ReceiptGate, RejectsReplayAndFaultsSequenceGap)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate); auto r = Policy();
  ASSERT_TRUE(gate.Enqueue(r, 2'100)); (void)gate.ConsumeNext(2'100, 2'100);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(2, 2, "policy-uuid-2"));
  auto current_timer = Policy(); current_timer.key.publish_sequence = 102;
  ASSERT_TRUE(gate.Enqueue(current_timer, 2'125));
  EXPECT_EQ(gate.ConsumeNext(2'125, 2'125).disposition,
            GateDisposition::Applied);
  auto second = Policy(); second.key.publish_sequence = 102;
  second.key.publish_sequence = 103;
  second.step_index = 2; second.sequence = 2; second.transition_id = "policy-uuid-2";
  ASSERT_TRUE(gate.Enqueue(second, 2'150));
  EXPECT_EQ(gate.ConsumeNext(2'150, 2'150).disposition,
            GateDisposition::Applied);
  ASSERT_TRUE(gate.Enqueue(r, 2'200));
  EXPECT_EQ(gate.ConsumeNext(2'200, 2'200).disposition, GateDisposition::Rejected);
  r.key.publish_sequence = 104; r.stamp_ns = 1'003;
  ASSERT_TRUE(gate.Enqueue(r, 2'300));
  EXPECT_EQ(gate.ConsumeNext(2'300, 2'300).reason,
            "policy_issuance_binding_mismatch");
}

TEST(ReceiptGate, OlderSequenceReplayDoesNotFaultOnOlderSourceTimestamp)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto policy = Policy();
  ASSERT_TRUE(gate.Enqueue(policy, 2'100));
  ASSERT_EQ(gate.ConsumeNext(2'100, 2'100).disposition,
            GateDisposition::Applied);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(2, 2, "policy-uuid-2"));

  auto safe_stop = Anchor();
  safe_stop.key.publish_sequence = 102;
  safe_stop.sequence = 2;
  safe_stop.stamp_ns = 1'003;
  ASSERT_TRUE(gate.Enqueue(safe_stop, 2'200));
  ASSERT_EQ(gate.ConsumeNext(2'200, 2'200).disposition,
            GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 102U);

  // A delayed copy of a publication older than the applied SAFE_STOP must
  // remain an inert replay. Its older source timestamp must not turn the
  // already-applied close into a new sticky gate fault.
  ASSERT_TRUE(gate.Enqueue(policy, 2'300));
  const auto replay = gate.ConsumeNext(2'300, 2'300);
  EXPECT_EQ(replay.disposition, GateDisposition::Rejected);
  EXPECT_EQ(replay.reason, "replay_or_old_sequence");
  EXPECT_FALSE(replay.refresh_watchdog);
  EXPECT_FALSE(gate.Faulted());
  EXPECT_EQ(gate.Watermark(), 102U);
}

TEST(ReceiptGate, SafeStopGapFaultsBeforeLatePolicyCanReopenAdmission)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto safe_stop = Anchor();
  safe_stop.key.publish_sequence = 102;  // POLICY key 101 was held outside the gate.
  safe_stop.sequence = 2;
  safe_stop.stamp_ns = 1'003;
  ASSERT_TRUE(gate.Enqueue(safe_stop, 2'200));
  const auto gap = gate.ConsumeNext(2'200, 2'200);
  EXPECT_EQ(gap.disposition, GateDisposition::Faulted);
  EXPECT_EQ(gap.reason, "final_publication_sequence_gap");
  EXPECT_EQ(gate.Watermark(), 100U);

  auto late_policy = Policy();
  EXPECT_FALSE(gate.Enqueue(late_policy, 2'300));
  EXPECT_EQ(gate.ConsumeNext(2'300, 2'300).disposition, GateDisposition::Faulted);
  EXPECT_EQ(gate.Watermark(), 100U);
}

TEST(ReceiptGate, PendingBarrierKeepsCurrentAndSafeStopLiveUntilPromotion)
{
  ReceiptGate gate(Binding());
  AcceptAnchor(gate);
  auto first = Policy();
  ASSERT_TRUE(gate.Enqueue(first, 2'100));
  ASSERT_EQ(gate.ConsumeNext(2'100, 2'100).disposition,
            GateDisposition::Applied);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(2, 2, "policy-uuid-2", 1'100));

  auto current_timer = first;
  current_timer.key.publish_sequence = 102;
  current_timer.stamp_ns = 1'050;
  ASSERT_TRUE(gate.Enqueue(current_timer, 2'110));
  EXPECT_EQ(gate.ConsumeNext(2'110, 2'110).disposition,
            GateDisposition::Applied);

  auto early_pending = Policy();
  early_pending.key.publish_sequence = 103;
  early_pending.stamp_ns = 1'099;
  early_pending.step_index = 2;
  early_pending.sequence = 2;
  early_pending.transition_id = "policy-uuid-2";
  ASSERT_TRUE(gate.Enqueue(early_pending, 2'120));
  EXPECT_EQ(gate.ConsumeNext(2'120, 2'120).disposition,
            GateDisposition::Rejected);
  EXPECT_EQ(gate.Watermark(), 102u);

  auto safe_stop = Anchor();
  safe_stop.key.publish_sequence = 103;
  safe_stop.stamp_ns = 1'060;
  safe_stop.sequence = 2;
  ASSERT_TRUE(gate.Enqueue(safe_stop, 2'130));
  EXPECT_EQ(gate.ConsumeNext(2'130, 2'130).disposition,
            GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 103u);

  auto equal_pending = early_pending;
  equal_pending.key.publish_sequence = 104;
  equal_pending.stamp_ns = 1'100;
  ASSERT_TRUE(gate.Enqueue(equal_pending, 2'140));
  EXPECT_EQ(gate.ConsumeNext(2'140, 2'140).disposition,
            GateDisposition::Rejected);
  EXPECT_EQ(gate.Watermark(), 103u);

  auto pending = early_pending;
  pending.key.publish_sequence = 104;
  pending.stamp_ns = 1'101;
  ASSERT_TRUE(gate.Enqueue(pending, 2'150));
  EXPECT_EQ(gate.ConsumeNext(2'150, 2'150).disposition,
            GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 104u);

  auto old_identity = first;
  old_identity.key.publish_sequence = 105;
  old_identity.stamp_ns = 1'102;
  ASSERT_TRUE(gate.Enqueue(old_identity, 2'160));
  EXPECT_EQ(gate.ConsumeNext(2'160, 2'160).disposition,
            GateDisposition::Faulted);
  EXPECT_EQ(gate.Watermark(), 104u);
}

TEST(ReceiptGate, PolicyPublicationGapFaultsAndCannotReopenSegment)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto skipped = Policy(); skipped.key.publish_sequence = 103;
  ASSERT_TRUE(gate.Enqueue(skipped, 2'100));
  const auto result = gate.ConsumeNext(2'100, 2'100);
  EXPECT_EQ(result.disposition, GateDisposition::Faulted);
  EXPECT_EQ(result.reason, "final_publication_sequence_gap");
  EXPECT_FALSE(result.accepted.has_value());
  EXPECT_EQ(gate.Watermark(), 100u);
  auto late = Policy(); late.key.publish_sequence = 101;
  ASSERT_FALSE(gate.Enqueue(late, 2'101));
  EXPECT_EQ(gate.ConsumeNext(2'102, 2'102).disposition, GateDisposition::Faulted);
  EXPECT_EQ(gate.Watermark(), 100u);
}

TEST(ReceiptGate, ContiguousPolicyStillRequiresExactPolicyBinding)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto wrong_step = Policy();
  wrong_step.key.publish_sequence = 101;
  wrong_step.step_index = 2;
  ASSERT_TRUE(gate.Enqueue(wrong_step, 2'100));
  const auto result = gate.ConsumeNext(2'100, 2'100);
  EXPECT_EQ(result.disposition, GateDisposition::Faulted);
  EXPECT_EQ(result.reason, "policy_issuance_binding_mismatch");
  EXPECT_FALSE(result.accepted.has_value());
  EXPECT_EQ(gate.Watermark(), 100u);
}

TEST(ReceiptGate, SafeStopPublicationGapFaultsWithoutAdvancingEitherSequence)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto safe_stop = Anchor();
  safe_stop.key.publish_sequence = 104;
  safe_stop.sequence = 5;
  safe_stop.stamp_ns = 1'010;
  ASSERT_TRUE(gate.Enqueue(safe_stop, 2'100));

  const auto result = gate.ConsumeNext(2'100, 2'100);
  EXPECT_EQ(result.disposition, GateDisposition::Faulted);
  EXPECT_EQ(result.reason, "final_publication_sequence_gap");
  EXPECT_FALSE(result.accepted.has_value());
  EXPECT_EQ(gate.Watermark(), 100u);
  EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2u);
}

TEST(ReceiptGate, RejectsWrongIdentityFrameBarrierAndNonPlanarPayload)
{
  for (const auto &mutate : std::vector<std::function<void(ReceiptFacts &)>>{
      [](auto &r){r.session_id="other";}, [](auto &r){r.frame_id="odom";},
      [](auto &r){r.stamp_ns=1'000;}, [](auto &r){r.twist[2]=0.01;},
      [](auto &r){r.twist[0]=std::numeric_limits<double>::quiet_NaN();}})
  {
    ReceiptGate gate(Binding()); auto r = Anchor(); mutate(r);
    ASSERT_TRUE(gate.Enqueue(r, 2'000)); EXPECT_EQ(gate.ConsumeNext(2'000, 2'000).disposition, GateDisposition::Faulted);
  }
}

TEST(ReceiptGate, WatchdogUsesSteadyClockStrictlyBeyondOneHundredMilliseconds)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  EXPECT_FALSE(gate.WatchdogExpired(100'002'000));
  EXPECT_TRUE(gate.WatchdogExpired(100'002'001));
}

TEST(ReceiptGate, StartupRemainsInhibitedUntilValidAnchorArrives)
{
  ReceiptGate gate(Binding());
  EXPECT_FALSE(gate.WatchdogExpired(1'000'000'000));
  EXPECT_EQ(gate.ConsumeNext(1'000'000'000, 1'000'000'000).disposition,
            GateDisposition::Inhibited);
}

TEST(ReceiptGate, FutureDatedZeroSafeStopWaitsForCurrentSimClock)
{
  ReceiptGate gate(Binding());
  auto anchor = Anchor();
  anchor.stamp_ns = 1'010;
  ASSERT_TRUE(gate.Enqueue(anchor, 2'000));
  const auto waiting = gate.ConsumeNext(1'009, 2'001);
  EXPECT_EQ(waiting.disposition, GateDisposition::Pending);
  EXPECT_EQ(waiting.reason, "safe_stop_waiting_for_sim_clock");
  EXPECT_FALSE(waiting.accepted);
  EXPECT_FALSE(gate.Faulted());
  EXPECT_EQ(gate.Watermark(), 0u);
  const auto anchored = gate.ConsumeNext(1'010, 2'002);
  EXPECT_EQ(anchored.disposition, GateDisposition::Anchored);
  EXPECT_EQ(gate.Watermark(), 100u);
}

TEST(ReceiptGate, FutureDatedZeroSafeStopAfterAnchorWaitsWithoutAdvancingWatermark)
{
  ReceiptGate gate(Binding());
  AcceptAnchor(gate);
  auto stop = Anchor();
  stop.key.publish_sequence = 101;
  stop.sequence = 2;
  stop.stamp_ns = 1'010;
  ASSERT_TRUE(gate.Enqueue(stop, 2'100));
  const auto waiting = gate.ConsumeNext(1'009, 2'101);
  EXPECT_EQ(waiting.disposition, GateDisposition::Pending);
  EXPECT_FALSE(waiting.accepted);
  EXPECT_FALSE(gate.Faulted());
  EXPECT_EQ(gate.Watermark(), 100u);
  const auto applied = gate.ConsumeNext(1'010, 2'102);
  EXPECT_EQ(applied.disposition, GateDisposition::Applied);
  ASSERT_TRUE(applied.accepted);
  EXPECT_EQ(applied.accepted->key.publish_sequence, 101u);
  EXPECT_EQ(gate.Watermark(), 101u);
}

TEST(ReceiptGate, FreshQueuedSafeStopsPreventFalseWatchdogDuringClockCatchup)
{
  ReceiptGate gate(Binding());
  AcceptAnchor(gate);

  auto first = Anchor();
  first.key.publish_sequence = 101;
  first.sequence = 2;
  first.stamp_ns = 1'010;
  auto second = first;
  second.key.publish_sequence = 102;
  second.sequence = 3;
  ASSERT_TRUE(gate.Enqueue(first, 20'000'000));
  ASSERT_TRUE(gate.Enqueue(second, 100'000'000));

  // The first zero is waiting for sim time. It is older than the actuator
  // watchdog by the time the clock catches up, but a later contiguous zero
  // receipt is already fresh in the same ordered queue.
  const auto waiting = gate.ConsumeNext(1'009, 120'002'001);
  ASSERT_EQ(waiting.disposition, GateDisposition::Pending);
  EXPECT_FALSE(gate.WatchdogExpired(120'002'001));

  const auto first_applied = gate.ConsumeNext(1'010, 120'002'002);
  ASSERT_EQ(first_applied.disposition, GateDisposition::Applied);
  EXPECT_FALSE(gate.WatchdogExpired(120'002'002));
  const auto second_applied = gate.ConsumeNext(1'010, 120'002'003);
  ASSERT_EQ(second_applied.disposition, GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 102u);
  EXPECT_FALSE(gate.WatchdogExpired(120'002'003));
}

TEST(ReceiptGate, WatchdogDeferralRejectsMalformedOrNonmonotonicSafeStops)
{
  const auto check = [](ReceiptFacts queued) {
    ReceiptGate gate(Binding());
    AcceptAnchor(gate);
    ASSERT_TRUE(gate.Enqueue(queued, 100'000'000));
    EXPECT_TRUE(gate.WatchdogExpired(120'002'001));
  };

  auto wrong_identity = Anchor();
  wrong_identity.key.publish_sequence = 101;
  wrong_identity.sequence = 2;
  wrong_identity.stamp_ns = 1'010;
  wrong_identity.source_instance_id = 999;
  check(wrong_identity);

  auto nonzero = Anchor();
  nonzero.key.publish_sequence = 101;
  nonzero.sequence = 2;
  nonzero.stamp_ns = 1'010;
  nonzero.twist[0] = 0.01;
  check(nonzero);

  auto source_sequence_replay = Anchor();
  source_sequence_replay.key.publish_sequence = 102;
  source_sequence_replay.sequence = 1;
  source_sequence_replay.stamp_ns = 1'010;
  check(source_sequence_replay);
}

TEST(ReceiptGate, SafeStopGapCannotSuppressWatchdogDuringClockCatchup)
{
  for (const bool future_stamp : {false, true})
  {
    ReceiptGate gate(Binding());
    AcceptAnchor(gate);
    auto safe_stop = Anchor();
    safe_stop.key.publish_sequence = 104;
    safe_stop.sequence = 2;  // source sequence is exact; only final sequence gaps.
    safe_stop.stamp_ns = future_stamp ? 1'010 : 1'009;
    ASSERT_TRUE(gate.Enqueue(safe_stop, 120'002'000));

    EXPECT_TRUE(gate.WatchdogExpired(120'002'001));
    const auto result = gate.ConsumeNext(1'009, 120'002'001);
    EXPECT_EQ(result.disposition, GateDisposition::Faulted);
    EXPECT_TRUE(gate.WatchdogExpired(120'002'001));
    EXPECT_EQ(gate.FaultReason(), "final_publication_sequence_gap");
    EXPECT_EQ(gate.Watermark(), 100u);
    EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2u);

    EXPECT_EQ(gate.ConsumeNext(1'010, 120'002'002).disposition,
              GateDisposition::Faulted);
    EXPECT_EQ(gate.Watermark(), 100u);
    EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2u);
  }
}

TEST(ReceiptGate, LaterWatchdogInvalidationPreservesTheFirstSequenceFault)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto gap = Anchor();
  gap.key.publish_sequence = 104;
  gap.sequence = 2;
  gap.stamp_ns = 1'010;  // future relative to sim, exact SAFE_STOP source counter
  ASSERT_TRUE(gate.Enqueue(gap, 120'002'000));
  const auto result = gate.ConsumeNext(1'009, 120'002'001);
  ASSERT_EQ(result.disposition, GateDisposition::Faulted);
  ASSERT_EQ(result.reason, "final_publication_sequence_gap");
  ASSERT_TRUE(gate.WatchdogExpired(120'002'001));

  gate.Invalidate("actuator_watchdog_expired");
  EXPECT_EQ(gate.FaultReason(), "final_publication_sequence_gap");
  EXPECT_FALSE(gate.Enqueue(Anchor(), 120'002'002));
  EXPECT_EQ(gate.Watermark(), 100U);
  EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2U);
}

TEST(ReceiptGate, SafeStopSourceGapFaultsEvenWhenFinalPublicationIsContiguous)
{
  for (const auto future_stamp : {false, true})
  {
    ReceiptGate gate(Binding());
    AcceptAnchor(gate);
    auto safe_stop = Anchor();
    safe_stop.key.publish_sequence = 101;
    safe_stop.sequence = 3;
    safe_stop.stamp_ns = future_stamp ? 1'010 : 1'009;
    ASSERT_TRUE(gate.Enqueue(safe_stop, 120'002'000));

    const auto result = gate.ConsumeNext(1'009, 120'002'001);
    EXPECT_EQ(result.disposition, GateDisposition::Faulted);
    EXPECT_TRUE(gate.WatchdogExpired(120'002'001));
    EXPECT_EQ(gate.Watermark(), 100u);
    EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2u);
    EXPECT_EQ(gate.ConsumeNext(1'010, 120'002'002).disposition,
              GateDisposition::Faulted);
  }
}

TEST(ReceiptGate, SafeStopWithBothSequencesGappedFaultsWithoutAdvancing)
{
  for (const bool future_stamp : {false, true})
  {
    ReceiptGate gate(Binding());
    AcceptAnchor(gate);
    auto safe_stop = Anchor();
    safe_stop.key.publish_sequence = 104;
    safe_stop.sequence = 5;
    safe_stop.stamp_ns = future_stamp ? 1'010 : 1'009;
    ASSERT_TRUE(gate.Enqueue(safe_stop, 120'002'000));

    const auto result = gate.ConsumeNext(1'009, 120'002'001);
    EXPECT_EQ(result.disposition, GateDisposition::Faulted);
    EXPECT_TRUE(gate.WatchdogExpired(120'002'001));
    EXPECT_EQ(gate.Watermark(), 100u);
    EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2u);
  }
}

TEST(ReceiptGate, FutureDatedPolicyAndMalformedSafeStopStillFault)
{
  {
    ReceiptGate gate(Binding());
    AcceptAnchor(gate);
    auto policy = Policy(); policy.stamp_ns = 1'003;
    ASSERT_TRUE(gate.Enqueue(policy, 2'100));
    const auto result = gate.ConsumeNext(1'002, 2'101);
    EXPECT_EQ(result.disposition, GateDisposition::Faulted);
    EXPECT_EQ(result.reason, "future_timestamp");
  }
  {
    ReceiptGate gate(Binding());
    auto stop = Anchor(); stop.stamp_ns = 1'003; stop.source_instance_id++;
    ASSERT_TRUE(gate.Enqueue(stop, 2'000));
    const auto result = gate.ConsumeNext(1'002, 2'001);
    EXPECT_EQ(result.disposition, GateDisposition::Faulted);
    EXPECT_EQ(result.reason, "future_timestamp");
  }
}

TEST(ReceiptGate, QueueOverflowIsStickyFault)
{
  ReceiptGate gate(Binding());
  for (std::size_t i=0; i<ReceiptGate::kQueueCapacity; ++i)
    ASSERT_TRUE(gate.Enqueue(Anchor(), static_cast<std::int64_t>(i)));
  EXPECT_FALSE(gate.Enqueue(Anchor(), 129)); EXPECT_TRUE(gate.Faulted());
  EXPECT_EQ(gate.ConsumeNext(200, 200).disposition, GateDisposition::Faulted);
}

TEST(ReceiptGate, SourceTimestampRollbackClosesAdmission)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto first = Policy();
  ASSERT_TRUE(gate.Enqueue(first, 2'100));
  ASSERT_EQ(gate.ConsumeNext(2'100, 2'100).disposition, GateDisposition::Applied);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(2, 2, "policy-uuid-2"));
  auto next = Policy();
  next.key.publish_sequence = 102; next.stamp_ns = 1'001;
  next.step_index = 2; next.sequence = 2; next.transition_id = "policy-uuid-2";
  ASSERT_TRUE(gate.Enqueue(next, 2'200));
  EXPECT_EQ(gate.ConsumeNext(2'200, 2'200).disposition, GateDisposition::Faulted);
  EXPECT_EQ(gate.FaultReason(), "source_timestamp_rollback");
}

TEST(ReceiptGate, ResetContextPreservesPublicationWatermarkAndRequiresNewAnchor)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  auto policy = Policy();
  ASSERT_TRUE(gate.Enqueue(policy, 2'100));
  ASSERT_EQ(gate.ConsumeNext(2'100, 2'100).disposition,
            GateDisposition::Applied);
  const auto watermark = gate.Watermark();
  gate.Invalidate("reset_pending");
  ASSERT_TRUE(gate.BindResetContext(2'000, 3, 4, 5, 2));
  EXPECT_EQ(gate.Watermark(), watermark);
  auto next = Anchor();
  next.key.publish_sequence = watermark + 1;
  next.stamp_ns = 2'001;
  next.episode_generation = 3;
  next.reset_epoch = 4;
  next.runtime_generation = 5;
  next.sequence = 2;
  ASSERT_TRUE(gate.Enqueue(next, 2'200));
  EXPECT_EQ(gate.ConsumeNext(2'200, 2'200).disposition,
            GateDisposition::Anchored);
  EXPECT_EQ(gate.Watermark(), watermark + 1);
  EXPECT_FALSE(gate.BindResetContext(1'999, 4, 5, 6, 2));
}

namespace
{
AdmissionToken Token(std::uint8_t value)
{
  AdmissionToken token{};
  token.fill(value);
  return token;
}
GateBinding AdmissionBinding()
{
  auto binding = Binding();
  binding.require_policy_admission = true;
  binding.expected_step_index = 0;
  binding.next_policy_sequence = 0;
  binding.expected_transition_id.clear();
  return binding;
}
void BindFirstAdmission(ReceiptGate &gate)
{
  AcceptAnchor(gate);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(1, 1, "policy-uuid-1", 1'100,
                                        Token(1), 1'100, 2'000));
}
ReceiptFacts AdmissionPolicy()
{
  auto policy = Policy();
  policy.stamp_ns = 1'200;
  return policy;
}
}

TEST(ReceiptAdmission, ReceiptFirstDoesNotPromoteOrRefreshUntilMatchingSample)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 3'000));
  const auto waiting = gate.ConsumeNext(1'300, 3'000);
  EXPECT_EQ(waiting.disposition, GateDisposition::Inhibited);
  EXPECT_EQ(waiting.reason, "waiting_for_matching_admission");
  EXPECT_FALSE(waiting.refresh_watchdog);
  EXPECT_EQ(gate.Watermark(), 100u);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), 2'000);
  EXPECT_TRUE(gate.HasPendingPolicyStep());
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, 3'001));
  const auto applied = gate.ConsumeNext(1'400, 3'002);
  ASSERT_EQ(applied.disposition, GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 101u);
  EXPECT_FALSE(gate.HasPendingPolicyStep());
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 4'000));
  EXPECT_EQ(gate.ConsumeNext(1'500, 4'000).disposition, GateDisposition::Duplicate);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), 3'000);
}

TEST(ReceiptAdmission, AdmissionFirstRejectsWrongEmptyAndPreBindSamples)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(0), 1'201, 3'001));
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(2), 1'201, 3'001));
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(1), 1'100, 3'001));
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(1), 1'201, 1'999));
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, 2'001));
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 3'000));
  EXPECT_EQ(gate.ConsumeNext(1'400, 3'000).disposition, GateDisposition::Applied);
}

TEST(ReceiptAdmission, PreBindSafeStopConsumedAfterBindPreservesPendingStep)
{
  ReceiptGate gate(AdmissionBinding());
  AcceptAnchor(gate);

  auto stop = Anchor();
  stop.key.publish_sequence = 101;
  stop.sequence = 2;
  stop.stamp_ns = 1'100;
  ASSERT_TRUE(gate.Enqueue(stop, 2'100));

  // PreUpdate binds control before draining receipt callbacks. This zero
  // entered the queue before the pending step existed, even though it is
  // consumed after the bind operation.
  ASSERT_TRUE(gate.SetExpectedPolicyStep(1, 1, "policy-uuid-1", 1'100,
                                        Token(1), 1'100, 2'200));
  const auto stopped = gate.ConsumeNext(1'200, 2'300);
  ASSERT_EQ(stopped.disposition, GateDisposition::Applied) << stopped.reason;
  ASSERT_TRUE(gate.HasPendingPolicyStep());

  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, 2'301));
  auto policy = AdmissionPolicy();
  policy.key.publish_sequence = 102;
  policy.stamp_ns = 1'201;
  ASSERT_TRUE(gate.Enqueue(policy, 2'302));
  const auto applied = gate.ConsumeNext(1'300, 2'303);
  EXPECT_EQ(applied.disposition, GateDisposition::Applied) << applied.reason;
  EXPECT_EQ(gate.Watermark(), 102u);
  EXPECT_FALSE(gate.HasPendingPolicyStep());
}

TEST(ReceiptAdmission, PostBindSafeStopRevokesPendingStep)
{
  ReceiptGate gate(AdmissionBinding());
  AcceptAnchor(gate);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(1, 1, "policy-uuid-1", 1'100,
                                        Token(1), 1'100, 2'200));

  auto stop = Anchor();
  stop.key.publish_sequence = 101;
  stop.sequence = 2;
  stop.stamp_ns = 1'100;
  ASSERT_TRUE(gate.Enqueue(stop, 2'201));
  const auto stopped = gate.ConsumeNext(1'200, 2'300);
  ASSERT_EQ(stopped.disposition, GateDisposition::Applied) << stopped.reason;
  EXPECT_FALSE(gate.HasPendingPolicyStep());
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(1), 1'201, 2'301));

  auto policy = AdmissionPolicy();
  policy.key.publish_sequence = 102;
  policy.stamp_ns = 1'201;
  ASSERT_TRUE(gate.Enqueue(policy, 2'302));
  const auto rejected = gate.ConsumeNext(1'300, 2'303);
  EXPECT_EQ(rejected.disposition, GateDisposition::Faulted) << rejected.reason;
  EXPECT_EQ(gate.Watermark(), 101u);
}

TEST(ReceiptAdmission, ReceiptWaitExpiresWithoutApplyAtFortyMilliseconds)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 3'000));
  EXPECT_EQ(gate.ConsumeNext(1'300, 40'002'999).disposition, GateDisposition::Inhibited);
  const auto expired = gate.ConsumeNext(1'400, 40'003'000);
  EXPECT_EQ(expired.disposition, GateDisposition::Faulted);
  EXPECT_EQ(expired.reason, "policy_admission_wait_expired");
  EXPECT_EQ(gate.Watermark(), 100u);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), 2'000);
}

TEST(ReceiptAdmission, SafeStopBehindWaitingPolicyClosesBeforeAnyPolicyApply)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 3'000));
  auto stop = Anchor();
  stop.key.publish_sequence = 102;
  stop.sequence = 2;
  stop.stamp_ns = 1'300;
  ASSERT_TRUE(gate.Enqueue(stop, 3'001));
  const auto closed = gate.ConsumeNext(1'400, 3'002);
  EXPECT_EQ(closed.disposition, GateDisposition::Faulted);
  EXPECT_EQ(closed.reason, "safe_stop_cancelled_queued_policy_before_apply");
  EXPECT_EQ(gate.Watermark(), 100u);
  EXPECT_FALSE(closed.accepted);
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(1), 1'400, 3'003));
}

TEST(ReceiptAdmission, SafeStopRevokesPreviouslyOpenTokenAndLatePolicy)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, 2'001));
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 3'000));
  ASSERT_EQ(gate.ConsumeNext(1'400, 3'000).disposition, GateDisposition::Applied);
  auto stop = Anchor();
  stop.key.publish_sequence = 102;
  stop.sequence = 2;
  stop.stamp_ns = 1'400;
  ASSERT_TRUE(gate.Enqueue(stop, 3'001));
  const auto closed = gate.ConsumeNext(1'500, 3'002);
  ASSERT_EQ(closed.disposition, GateDisposition::Applied);
  ASSERT_TRUE(closed.accepted);
  EXPECT_EQ(closed.accepted->source, 4);
  EXPECT_FALSE(gate.RecordPolicyAdmission(Token(1), 1'500, 3'003));
  auto late = AdmissionPolicy(); late.key.publish_sequence = 103; late.stamp_ns = 1'600;
  ASSERT_TRUE(gate.Enqueue(late, 3'004));
  EXPECT_EQ(gate.ConsumeNext(1'700, 3'005).reason, "policy_admission_revoked");
  EXPECT_EQ(gate.Watermark(), 102u);
}

TEST(ReceiptAdmission, CurrentTokenCannotPromoteNewPendingSlot)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, 2'001));
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), 3'000));
  ASSERT_EQ(gate.ConsumeNext(1'400, 3'000).disposition, GateDisposition::Applied);
  ASSERT_TRUE(gate.SetExpectedPolicyStep(2, 2, "policy-uuid-2", 1'400,
                                        Token(2), 1'400, 3'001));
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'501, 3'002));
  auto next = AdmissionPolicy(); next.key.publish_sequence = 102;
  next.step_index = next.sequence = 2; next.transition_id = "policy-uuid-2"; next.stamp_ns = 1'500;
  ASSERT_TRUE(gate.Enqueue(next, 3'003));
  EXPECT_EQ(gate.ConsumeNext(1'600, 3'004).disposition, GateDisposition::Inhibited);
  EXPECT_EQ(gate.Watermark(), 101u);
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(2), 1'501, 3'004));
  EXPECT_EQ(gate.ConsumeNext(1'600, 3'005).disposition, GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 102u);
}

TEST(ReceiptResetFence, DuplicateAcrossResetDoesNotRefreshAndConflictsFault)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  ASSERT_TRUE(gate.PinResetFence(100));
  ASSERT_TRUE(gate.Enqueue(Anchor(), 3'000));
  EXPECT_EQ(gate.ConsumeNext(2'000, 3'000).disposition, GateDisposition::Duplicate);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), 2'000);
  ASSERT_TRUE(gate.BindResetContext(2'000, 3, 4, 5, 2));
  ASSERT_TRUE(gate.Enqueue(Anchor(), 4'000));
  EXPECT_EQ(gate.ConsumeNext(2'100, 4'000).disposition, GateDisposition::Duplicate);
  EXPECT_EQ(gate.Watermark(), 100u);
  auto conflict = Anchor(); conflict.twist[0] = 0.1;
  ASSERT_TRUE(gate.Enqueue(conflict, 4'001));
  EXPECT_EQ(gate.ConsumeNext(2'100, 4'001).reason, "publication_key_content_conflict");
}

TEST(ReceiptResetFence, ReceiptBeyondPinnedWatermarkFaultsWithoutApply)
{
  ReceiptGate gate(Binding()); AcceptAnchor(gate);
  ASSERT_TRUE(gate.PinResetFence(100));
  EXPECT_FALSE(gate.Enqueue(Policy(), 3'000));
  EXPECT_TRUE(gate.Faulted());
  EXPECT_EQ(gate.FaultReason(), "receipt_beyond_reset_fence");
  EXPECT_EQ(gate.Watermark(), 100u);
}

TEST(ReceiptGateM1, SafetySourceMustContinueAfterTwoObservationZeroReceipts)
{
  ReceiptGate gate(Binding());
  AcceptAnchor(gate);
  auto second = Anchor();
  second.key.publish_sequence = 101;
  second.sequence = 2;
  second.stamp_ns = 1'100;
  ASSERT_TRUE(gate.Enqueue(second, 2'100));
  ASSERT_EQ(gate.ConsumeNext(1'100, 2'100).disposition, GateDisposition::Applied);
  auto third = second;
  third.key.publish_sequence = 102;
  third.sequence = 3;
  third.stamp_ns = 1'200;
  ASSERT_TRUE(gate.Enqueue(third, 2'200));
  EXPECT_EQ(gate.ConsumeNext(1'200, 2'200).disposition, GateDisposition::Applied);
  EXPECT_EQ(gate.Watermark(), 102u);
}

TEST(ReceiptGateM1, ResetSafetySourceAfterObservationZeroFailsClosed)
{
  ReceiptGate gate(Binding());
  AcceptAnchor(gate);
  auto second = Anchor();
  second.key.publish_sequence = 101;
  second.sequence = 2;
  second.stamp_ns = 1'100;
  ASSERT_TRUE(gate.Enqueue(second, 2'100));
  ASSERT_EQ(gate.ConsumeNext(1'100, 2'100).disposition, GateDisposition::Applied);
  auto reset_source = second;
  reset_source.key.publish_sequence = 102;
  reset_source.sequence = 1;
  reset_source.stamp_ns = 1'200;
  ASSERT_TRUE(gate.Enqueue(reset_source, 2'200));
  const auto result = gate.ConsumeNext(1'200, 2'200);
  EXPECT_EQ(result.disposition, GateDisposition::Faulted);
  EXPECT_EQ(result.reason, "safe_stop_source_sequence_gap");
  EXPECT_EQ(gate.Watermark(), 101u);
}

namespace
{
// Hai slot thật qua API gate. Phân biệt thu hồi current và giữ pending.
void CheckStopBindEdge(std::int64_t skew, bool keep)
{
  ReceiptGate g(AdmissionBinding());
  BindFirstAdmission(g);
  ASSERT_TRUE(g.RecordPolicyAdmission(Token(1), 1'150, 2'050));
  ASSERT_TRUE(g.Enqueue(AdmissionPolicy(), 2'100));
  ASSERT_EQ(g.ConsumeNext(1'250, 2'150).disposition, GateDisposition::Applied);
  auto stop = Anchor();
  stop.sequence = 2;
  stop.key.publish_sequence = 102;
  stop.stamp_ns = 1'300;
  const auto bind = [&]() {
    return g.SetExpectedPolicyStep(2, 2, "next", 1'300, Token(2), 1'300, 3'000);
  };
  if (skew > 0) ASSERT_TRUE(bind());
  ASSERT_TRUE(g.Enqueue(stop, 3'000 + skew));
  if (skew <= 0) ASSERT_TRUE(bind());
  ASSERT_TRUE(g.HasPendingPolicyStep());
  auto result = g.ConsumeNext(1'310, 3'010);
  ASSERT_EQ(result.disposition, GateDisposition::Applied);
  EXPECT_EQ(g.Watermark(), 102u);
  EXPECT_EQ(g.LastAcceptedSteadyNs(), 3'000 + skew);
  EXPECT_EQ(g.ExpectedSafeStopSequence(), 3u);
  EXPECT_EQ(g.HasPendingPolicyStep(), keep);
  const bool current = g.RecordPolicyAdmission(Token(1), 1'320, 3'020);
  const bool pending = g.RecordPolicyAdmission(Token(2), 1'320, 3'021);
  EXPECT_FALSE(current);
  EXPECT_EQ(pending, keep);
  auto p = AdmissionPolicy();
  p.key.publish_sequence = 103;
  p.stamp_ns = 1'330;
  p.step_index = p.sequence = 2;
  p.transition_id = "next";
  ASSERT_TRUE(g.Enqueue(p, 3'030));
  auto next = g.ConsumeNext(1'340, 3'040);
  std::cout << "NC|bind skew=" << skew << " current=" << current
            << " pending=" << pending << " wm=" << g.Watermark()
            << " next=" << next.reason << std::endl;
  EXPECT_EQ(next.disposition, keep ? GateDisposition::Applied : GateDisposition::Faulted);
  EXPECT_EQ(bool(next.accepted), keep);
  EXPECT_EQ(g.Watermark(), keep ? 103u : 102u);
  EXPECT_FALSE(g.HasPendingPolicyStep());
}

void CheckActionBarrier(std::int64_t stamp)
{
  ReceiptGate g(AdmissionBinding());
  BindFirstAdmission(g);
  ASSERT_TRUE(g.RecordPolicyAdmission(Token(1), 1'110, 2'100));
  auto p = AdmissionPolicy();
  p.stamp_ns = stamp;
  auto stop = Anchor();
  stop.key.publish_sequence = 102;
  stop.sequence = 2;
  stop.stamp_ns = 1'130;
  ASSERT_TRUE(g.Enqueue(p, 2'110));
  ASSERT_TRUE(g.Enqueue(stop, 2'120));
  auto first = g.ConsumeNext(1'150, 2'140);
  EXPECT_EQ(first.reason, "not_strictly_post_action_barrier");
  EXPECT_EQ(first.disposition, GateDisposition::Rejected);
  EXPECT_FALSE(first.accepted || first.refresh_watchdog);
  EXPECT_EQ(g.Watermark(), 100u);
  ASSERT_FALSE(g.QueueEmpty());
  auto second = g.ConsumeNext(1'160, 2'150);
  EXPECT_EQ(second.reason, "final_publication_sequence_gap");
  EXPECT_EQ(second.disposition, GateDisposition::Faulted);
  EXPECT_EQ(g.LastAcceptedSteadyNs(), 2'000);
  EXPECT_EQ(g.Watermark(), 100u);
}
}  // namespace

TEST(NC01Gate, BeforeBind) { CheckStopBindEdge(-1, true); }
// Ghi nhận phép so sánh <= của bản ghim. Dấu bằng còn chờ phân xử.
TEST(NC01Gate, EqualBind) { CheckStopBindEdge(0, true); }
TEST(NC01Gate, AfterBind) { CheckStopBindEdge(1, false); }
TEST(NC01Gate, BarrierEqual) { CheckActionBarrier(1'100); }
TEST(NC01Gate, BarrierMinus) { CheckActionBarrier(1'099); }

TEST(NC01Gate, ReplayVsDuplicate)
{
  ReceiptGate g(AdmissionBinding());
  BindFirstAdmission(g);
  ASSERT_TRUE(g.RecordPolicyAdmission(Token(1), 1'150, 2'050));
  ASSERT_TRUE(g.Enqueue(AdmissionPolicy(), 2'100));
  ASSERT_EQ(g.ConsumeNext(1'250, 2'150).disposition, GateDisposition::Applied);
  ASSERT_TRUE(g.Enqueue(Anchor(), 2'200));
  EXPECT_EQ(g.ConsumeNext(1'260, 2'201).reason, "replay_or_old_sequence");
  ASSERT_TRUE(g.Enqueue(AdmissionPolicy(), 2'210));
  EXPECT_EQ(g.ConsumeNext(1'270, 2'211).reason, "exact_duplicate");
  auto changed = Anchor();
  ++changed.stamp_ns;
  ASSERT_TRUE(g.Enqueue(changed, 2'220));
  EXPECT_EQ(g.ConsumeNext(1'280, 2'221).reason, "publication_key_content_conflict");
  EXPECT_TRUE(g.Faulted());
  EXPECT_EQ(g.Watermark(), 101u);
  EXPECT_EQ(g.LastAcceptedSteadyNs(), 2'100);
}

TEST(NC01Gate, InvalidStopCannotDefer)
{
  for (int i = 0; i < 8; ++i)
  {
    SCOPED_TRACE(i);
    ReceiptGate g(AdmissionBinding());
    AcceptAnchor(g);
    auto r = Anchor();
    r.key.publish_sequence = 101;
    r.sequence = 2;
    r.stamp_ns = 1'200;
    switch (i)
    {
      case 0: ++r.source_instance_id; break;
      case 1: ++r.sequence; break;
      case 2: ++r.key.publish_sequence; break;
      case 3: r.twist[5] = 0.1; break;
      case 4: r.step_index = 1; break;
      case 5: r.transition_id = "unexpected"; break;
      case 6: r.frame_id = "bad_frame"; break;
      case 7: ++r.reset_epoch; break;
    }
    ASSERT_TRUE(g.Enqueue(r, 99'000'000));
    EXPECT_TRUE(g.WatchdogExpired(101'000'000));
    const auto decision = g.ConsumeNext(1'300, 101'000'000);
    EXPECT_EQ(decision.disposition, GateDisposition::Faulted);
    EXPECT_FALSE(decision.accepted || decision.refresh_watchdog);
    EXPECT_EQ(g.Watermark(), 100u);
    EXPECT_EQ(g.LastAcceptedSteadyNs(), 2'000);
    EXPECT_EQ(g.ExpectedSafeStopSequence(), 2u);
  }
}

TEST(NC01Gate, RepeatedZeroOriginalAge)
{
  for (const bool changed : {false, true})
  {
    ReceiptGate g(AdmissionBinding());
    AcceptAnchor(g);
    auto stop = Anchor();
    stop.key.publish_sequence = 101;
    stop.sequence = 2;
    stop.stamp_ns = 1'010;
    ASSERT_TRUE(g.Enqueue(stop, 90'000'000));
    if (changed) ++stop.stamp_ns;
    ASSERT_TRUE(g.Enqueue(stop, 95'000'000));
    EXPECT_EQ(g.ConsumeNext(1'009, 101'000'000).disposition, GateDisposition::Pending);
    EXPECT_EQ(g.WatchdogExpired(101'000'000), changed);
    EXPECT_EQ(g.WatchdogExpired(190'000'000), changed);
    EXPECT_TRUE(g.WatchdogExpired(190'000'001));
    EXPECT_EQ(g.LastAcceptedSteadyNs(), 2'000);
    EXPECT_EQ(g.Watermark(), 100u);
  }
}

#include <iostream>
#include <tuple>

namespace mecanum_sim_backend
{
class ReceiptGateTestPeer
{
public:
  using Row = std::pair<std::uint64_t, std::int64_t>;
  static std::vector<Row> Rows(const ReceiptGate &g)
  {
    std::vector<Row> rows;
    for (const auto &q : g.queue_)
      rows.emplace_back(q.facts.key.publish_sequence, q.receive_steady_ns);
    return rows;
  }
};
}

namespace
{
using GD = GateDisposition;
using Rows = std::vector<ReceiptGateTestPeer::Row>;
constexpr std::int64_t M = 1000000;
constexpr std::int64_t check = 120002002;

ReceiptFacts ZeroR1(std::uint64_t id)
{
  auto r = Anchor();
  r.key.publish_sequence = id;
  r.sequence = id - 99;
  r.stamp_ns = 1010;
  return r;
}

struct GateR1
{
  ReceiptGate gate{Binding()};
  bool timed;
  explicit GateR1(bool t) : timed(t) {}

  GateResult Take(std::int64_t ros, std::int64_t steady, GD expected)
  {
    auto result = timed ? gate.ConsumeNextAtCurrentTime(ros, [steady] { return steady; }).result :
                          gate.ConsumeNext(ros, steady);
    EXPECT_EQ(result.disposition, expected) << result.reason;
    const bool applied = expected == GD::Applied || expected == GD::Anchored;
    EXPECT_EQ(result.refresh_watchdog, applied);
    EXPECT_EQ(result.accepted.has_value(), applied);
    return result;
  }

  void Start()
  {
    ASSERT_TRUE(gate.Enqueue(Anchor(), 2000));
    Take(1008, 2000, GD::Anchored);
    EXPECT_EQ(gate.Watermark(), 100u);
    EXPECT_EQ(gate.LastAcceptedSteadyNs(), 2000);
    EXPECT_EQ(gate.ExpectedSafeStopSequence(), 2u);
  }

  void Inspect(std::int64_t now, std::uint64_t key, std::int64_t last,
               const Rows &rows, bool expired)
  {
    auto snapshot = [&] {
      return std::make_tuple(gate.Watermark(), gate.LastAcceptedSteadyNs(),
          gate.ExpectedSafeStopSequence(), gate.Faulted(), gate.FaultReason(),
          ReceiptGateTestPeer::Rows(gate));
    };
    const auto before = snapshot();
    const bool wd = gate.WatchdogExpired(now);
    std::cout << "R1_GATE timed=" << timed << " now=" << now << " wm=" << gate.Watermark()
              << " last=" << gate.LastAcceptedSteadyNs() << " next="
              << gate.ExpectedSafeStopSequence() << " wd=" << wd << " fault="
              << gate.FaultReason() << " fifo=";
    for (const auto &row : ReceiptGateTestPeer::Rows(gate))
      std::cout << row.first << "@" << row.second << ",";
    std::cout << std::endl;
    EXPECT_EQ(before, snapshot());
    EXPECT_EQ(wd, expired);
    EXPECT_EQ(gate.Watermark(), key);
    EXPECT_EQ(gate.ExpectedSafeStopSequence(), key - 98);
    EXPECT_EQ(gate.LastAcceptedSteadyNs(), last);
    EXPECT_FALSE(gate.Faulted());
    EXPECT_TRUE(gate.FaultReason().empty());
    EXPECT_EQ(ReceiptGateTestPeer::Rows(gate), rows);
  }
};

void ChainR1(bool timed, int copies, bool fresh, bool pending, bool late = false)
{
  SCOPED_TRACE(::testing::Message() << timed << "/" << copies << "/" << fresh << "/" << pending);
  GateR1 f(timed);
  ASSERT_NO_FATAL_FAILURE(f.Start());
  Rows q{{101, 20*M}};
  for (int i = 0; i < copies; ++i) q.emplace_back(101, 30*M+i);
  if (fresh) q.emplace_back(102, 100*M);
  for (const auto &r : q)
    if (!late || r.second == 20*M) ASSERT_TRUE(f.gate.Enqueue(ZeroR1(r.first), r.second));
  if (late)
  {
    f.Take(1010, 21*M, GD::Applied);
    f.Inspect(21*M, 101, 20*M, {}, false);
    for (std::size_t i = 1; i < q.size(); ++i)
      ASSERT_TRUE(f.gate.Enqueue(ZeroR1(q[i].first), q[i].second));
  }
  else
  {
    if (pending)
    {
      f.Take(1009, check-1, GD::Pending);
      f.Inspect(check-1, 100, 2000, q, !fresh);
      if (!fresh) return;
    }
    f.Take(1010, check, GD::Applied);
  }
  q.erase(q.begin());
  f.Inspect(check, 101, 20*M, q, !fresh);
  std::int64_t now = check;
  for (int i = 0; i < copies; ++i)
  {
    f.Take(1010, ++now, GD::Duplicate);
    q.erase(q.begin());
    if (timed && fresh) q = {{102, 100*M}};
    f.Inspect(now, 101, 20*M, q, !fresh);
    if (timed && fresh) break;
  }
  if (fresh)
  {
    f.Take(1010, ++now, GD::Applied);
    f.Inspect(now, 102, 100*M, {}, false);
  }
  EXPECT_TRUE(f.gate.QueueEmpty());
}

TEST(NC01R1Gate, Direct) { ChainR1(false, 1, true, true); }
TEST(NC01R1Gate, Timed) { ChainR1(true, 1, true, true); }
TEST(NC01R1Gate, NoDuplicate)
{
  for (bool t : {false, true}) ChainR1(t, 0, true, true);
}
TEST(NC01R1Gate, Missing102)
{
  for (bool t : {false, true})
    for (bool pending : {false, true})
      for (int n : {0, 1, 3}) ChainR1(t, n, false, pending);
}
TEST(NC01R1Gate, Prefix)
{
  for (bool t : {false, true})
  {
    ChainR1(t, 126, true, true);
    ChainR1(t, 2, true, false, true);
    ChainR1(t, 1, false, false, true);
  }
}
TEST(NC01R1Gate, Age101)
{
  for (int delta : {-1, 0, 1})
    for (bool fresh : {false, true})
    {
      GateR1 f(false);
      ASSERT_NO_FATAL_FAILURE(f.Start());
      Rows q{{101, 30*M}};
      ASSERT_TRUE(f.gate.Enqueue(ZeroR1(101), 20*M));
      ASSERT_TRUE(f.gate.Enqueue(ZeroR1(101), 30*M));
      if (fresh)
      {
        ASSERT_TRUE(f.gate.Enqueue(ZeroR1(102), 100*M));
        q.emplace_back(102, 100*M);
      }
      f.Take(1010, 120*M+delta, GD::Applied);
      f.Inspect(120*M+delta, 101, 20*M, q, delta > 0 && !fresh);
    }
}
TEST(NC01R1Gate, Age102)
{
  for (int delta : {-1, 0, 1})
    for (bool pending : {false, true})
      for (bool copy : {false, true})
      {
        GateR1 f(true);
        ASSERT_NO_FATAL_FAILURE(f.Start());
        Rows q{{101, 10*M}, {101, 11*M}, {102, 20*M-delta}};
        if (copy) q.emplace_back(102, 110*M);
        for (const auto &r : q) ASSERT_TRUE(f.gate.Enqueue(ZeroR1(r.first), r.second));
        f.Take(pending ? 1009 : 1010, 120*M, pending ? GD::Pending : GD::Applied);
        if (!pending) q.erase(q.begin());
        f.Inspect(120*M, pending ? 100 : 101, pending ? 2000 : 10*M, q, delta > 0);
      }
}
TEST(NC01R1Gate, TwoSteps)
{
  GateR1 f(true);
  ASSERT_NO_FATAL_FAILURE(f.Start());
  Rows q{{101, 10*M}, {101, 11*M}, {102, 12*M}, {102, 13*M}, {103, 100*M}, {103, 110*M}};
  for (const auto &r : q) ASSERT_TRUE(f.gate.Enqueue(ZeroR1(r.first), r.second));
  for (int i = 0; i < 6; ++i)
  {
    f.Take(1010, check+i, i%2 ? GD::Duplicate : GD::Applied);
    q.erase(q.begin());
    f.Inspect(check+i, 101+i/2, i < 2 ? 10*M : i < 4 ? 12*M : 100*M, q, false);
  }
  f.Inspect(200*M+1, 103, 100*M, {}, true);
}

TEST(NC01R1Gate, InvalidPrefix)
{
  const std::vector<std::string> reasons{
    "publication_key_content_conflict", "final_publisher_instance_mismatch",
    "safe_stop_identity_mismatch", "safe_stop_source_sequence_gap",
    "final_publication_sequence_gap", "safe_stop_identity_mismatch",
    "not_strictly_post_barrier", "source_timestamp_rollback",
    "replay_or_old_sequence", "frame_mismatch", "lifecycle_mismatch",
    "safe_stop_identity_mismatch", "safe_stop_identity_mismatch"};
  for (std::size_t i = 0; i < reasons.size(); ++i)
  {
    SCOPED_TRACE(i);
    GateR1 f(false);
    ASSERT_NO_FATAL_FAILURE(f.Start());
    auto bad = ZeroR1(102);
    switch (i)
    {
      case 0: bad = ZeroR1(101); ++bad.stamp_ns; break;
      case 1: ++bad.key.publisher_instance_id; break;
      case 2: ++bad.source_instance_id; break;
      case 3: ++bad.sequence; break;
      case 4: ++bad.key.publish_sequence; break;
      case 5: bad.twist[0] = 0.01; break;
      case 6: bad.stamp_ns = 999; break;
      case 7: bad.stamp_ns = 1009; break;
      case 8: bad = Anchor(); break;
      case 9: bad.frame_id = "other"; break;
      case 10: ++bad.reset_epoch; break;
      case 11: bad.step_index = 1; break;
      case 12: bad.transition_id = "x"; break;
    }
    ASSERT_TRUE(f.gate.Enqueue(ZeroR1(101), 10*M));
    ASSERT_TRUE(f.gate.Enqueue(ZeroR1(101), 11*M));
    ASSERT_TRUE(f.gate.Enqueue(bad, 100*M));
    const auto tail = (i == 0 || i == 8) ? 102u : 103u;
    ASSERT_TRUE(f.gate.Enqueue(ZeroR1(tail), 110*M));
    f.Take(1011, check, GD::Applied);
    f.Inspect(check, 101, 10*M, {{101, 11*M}, {bad.key.publish_sequence, 100*M}, {tail, 110*M}}, true);
    f.Take(1011, check+1, GD::Duplicate);
    const auto r = f.Take(1011, check+2, i == 8 ? GD::Rejected : GD::Faulted);
    EXPECT_EQ(r.reason, reasons[i]);
    EXPECT_EQ(f.gate.Faulted(), i != 8);
    EXPECT_EQ(f.gate.QueueEmpty(), i != 8);
    if (i != 8)
    {
      f.gate.Invalidate("actuator_watchdog_expired");
      EXPECT_EQ(f.gate.FaultReason(), reasons[i]);
    }
    EXPECT_EQ(f.gate.Watermark(), 101u);
    EXPECT_EQ(f.gate.LastAcceptedSteadyNs(), 10*M);
    EXPECT_EQ(f.gate.ExpectedSafeStopSequence(), 3u);
  }
}
TEST(NC01R1Gate, InvalidTime)
{
  for (int i : {0, 1, 2, 3})
  {
    GateR1 f(false);
    ASSERT_NO_FATAL_FAILURE(f.Start());
    ASSERT_TRUE(f.gate.Enqueue(ZeroR1(101), 10*M));
    if (i == 0)
      EXPECT_FALSE(f.gate.Enqueue(ZeroR1(101), -1));
    else if (i == 1)
      f.Take(1010, 510*M+1, GD::Faulted);
    else if (i == 2)
      f.Take(500*M+1011, 20*M, GD::Faulted);
    else
    {
      ASSERT_TRUE(f.gate.Enqueue(ZeroR1(101), 9*M));
      ASSERT_TRUE(f.gate.Enqueue(ZeroR1(102), 110*M));
      f.Take(1010, check, GD::Applied);
      f.Inspect(check, 101, 10*M, {{101, 9*M}, {102, 110*M}}, true);
      continue;
    }
    EXPECT_TRUE(f.gate.QueueEmpty());
    EXPECT_EQ(f.gate.FaultReason(), i ? "stale_receipt" : "invalid_receive_clock");
    EXPECT_EQ(f.gate.Watermark(), 100u);
    EXPECT_EQ(f.gate.LastAcceptedSteadyNs(), 2000);
    EXPECT_EQ(f.gate.ExpectedSafeStopSequence(), 2u);
  }
}
}

namespace
{
// P3 đã được chấp nhận ở H. P4 đến ở H+99 ms, thời điểm xử lý độc lập.
void CheckP4Watchdog(std::int64_t delay_ns, bool timely)
{
  constexpr std::int64_t h = 3'000;
  constexpr auto received = h + 99'000'000;
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, h - 1));
  auto p3 = AdmissionPolicy();
  ASSERT_TRUE(gate.Enqueue(p3, h));
  ASSERT_EQ(gate.ConsumeNext(1'300, h).disposition, GateDisposition::Applied);
  auto p4 = p3;
  ++p4.key.publish_sequence;
  p4.stamp_ns = 1'301;
  ASSERT_TRUE(gate.Enqueue(p4, received));
  ASSERT_EQ(gate.LastAcceptedSteadyNs(), h);
  ASSERT_EQ(gate.Watermark(), 101u);
  ASSERT_EQ(gate.WatchdogExpired(h + delay_ns), !timely);
  const auto result = gate.ConsumeNextAtCurrentTime(1'400, [=] { return h + delay_ns; });
  EXPECT_EQ(result.steady_now_ns, h + delay_ns);
  EXPECT_EQ(result.result.disposition, timely ? GateDisposition::Applied : GateDisposition::Faulted);
  EXPECT_EQ(result.result.refresh_watchdog, timely);
  EXPECT_EQ(result.result.accepted.has_value(), timely);
  EXPECT_EQ(gate.Faulted(), !timely);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), timely ? received : h);
  EXPECT_EQ(gate.Watermark(), timely ? 102u : 101u);
  EXPECT_EQ(gate.WatchdogExpired(h + delay_ns), !timely);
  EXPECT_TRUE(gate.QueueEmpty());
  if (!timely) EXPECT_EQ(gate.FaultReason(), "actuator_watchdog_expired");
  const auto next = gate.ConsumeNext(1'500, h + 111'000'000);
  EXPECT_FALSE(next.accepted);
  EXPECT_FALSE(next.refresh_watchdog);
  EXPECT_EQ(gate.WatchdogExpired(h + 111'000'000), !timely);
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), timely ? received : h);
  EXPECT_EQ(gate.Watermark(), timely ? 102u : 101u);
}
}

TEST(NC02Gate, At99ms) { CheckP4Watchdog(99'000'000, true); }
TEST(NC02Gate, Minus1ns) { CheckP4Watchdog(99'999'999, true); }
TEST(NC02Gate, Equal100ms) { CheckP4Watchdog(100'000'000, true); }
TEST(NC02Gate, Plus1ns) { CheckP4Watchdog(100'000'001, false); }
TEST(NC02Gate, At101ms) { CheckP4Watchdog(101'000'000, false); }

TEST(NC02Gate, LatePendingNoPromotion)
{
  ReceiptGate gate(AdmissionBinding());
  BindFirstAdmission(gate);
  constexpr std::int64_t h = 2'000;
  ASSERT_TRUE(gate.RecordPolicyAdmission(Token(1), 1'201, h + 1));
  ASSERT_TRUE(gate.Enqueue(AdmissionPolicy(), h + 99'000'000));
  ASSERT_TRUE(gate.HasPendingPolicyStep());
  const auto result = gate.ConsumeNext(1'300, h + 101'000'000);
  EXPECT_EQ(result.disposition, GateDisposition::Faulted);
  EXPECT_EQ(result.reason, "actuator_watchdog_expired");
  EXPECT_FALSE(result.refresh_watchdog);
  EXPECT_FALSE(result.accepted);
  EXPECT_TRUE(gate.HasPendingPolicyStep());
  EXPECT_EQ(gate.LastAcceptedSteadyNs(), h);
  EXPECT_EQ(gate.Watermark(), 100u);
}

TEST(ProductionStop, WireRequiresSixZeros)
{
  for (std::size_t index = 0; index < 6; ++index)
    for (bool initial : {true, false})
    {
      ReceiptGate gate(Binding());
      auto stop = Anchor();
      if (!initial)
      {
        AcceptAnchor(gate);
        ++stop.key.publish_sequence;
        ++stop.sequence;
        ++stop.stamp_ns;
      }
      stop.twist[index] = 0.001;
      ASSERT_TRUE(gate.Enqueue(stop, 2100));
      auto result = gate.ConsumeNext(2100, 2100);
      EXPECT_EQ(result.disposition, GateDisposition::Faulted);
      EXPECT_FALSE(result.accepted);
      EXPECT_FALSE(result.refresh_watchdog);
      EXPECT_EQ(gate.Watermark(), initial ? 0u : 100u);
    }
}
