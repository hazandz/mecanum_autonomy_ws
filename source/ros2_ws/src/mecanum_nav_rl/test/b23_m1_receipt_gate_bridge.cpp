#include "mecanum_sim_backend/receipt_gate.hpp"
#include <algorithm>
#include <cstdint>
#include <memory>
#include <string>
using namespace mecanum_sim_backend;
extern "C" {
int m1_gate_abi_version() { return 2; }
void *m1_gate_create() {
  GateBinding b;
  b.session_id = "b23-test"; b.config_hash = std::string(64, 'a');
  b.final_publisher_instance_id = 55; b.safe_stop_source_instance_id = 44;
  b.policy_source_instance_id = 33; b.next_safe_stop_sequence = 1;
  b.barrier_stamp_ns = 900000000; b.episode_generation = 1;
  b.reset_epoch = 2; b.runtime_generation = 3; b.require_policy_admission = true;
  try { return new ReceiptGate(b); } catch (...) { return nullptr; }
}
void m1_gate_destroy(void *ptr) { delete static_cast<ReceiptGate *>(ptr); }
int m1_gate_enqueue(void *ptr, const char *session, const char *config, const char *frame,
                    std::uint8_t source, std::uint64_t source_id, std::uint64_t source_seq,
                    std::uint64_t publisher_id, std::uint64_t final_seq,
                    std::uint32_t episode, std::uint32_t reset_epoch, std::uint32_t runtime,
                    std::int64_t ros_stamp, std::int64_t received, std::uint64_t step,
                    const char *transition, double vx, double vy, double vz,
                    double wx, double wy, double wz) {
  ReceiptFacts r;
  r.session_id = session ? session : ""; r.config_hash = config ? config : "";
  r.frame_id = frame ? frame : ""; r.key = {publisher_id, final_seq};
  r.episode_generation = episode; r.reset_epoch = reset_epoch; r.runtime_generation = runtime;
  r.source = source; r.sequence = source_seq; r.source_instance_id = source_id;
  r.step_index = step; r.transition_id = transition ? transition : "";
  r.stamp_ns = ros_stamp; r.twist = {vx, vy, vz, wx, wy, wz};
  return static_cast<ReceiptGate *>(ptr)->Enqueue(r, received);
}
int m1_gate_consume(void *ptr, std::int64_t ros_now, std::int64_t steady_now,
                    std::uint64_t *publication) {
  auto result = static_cast<ReceiptGate *>(ptr)->ConsumeNext(ros_now, steady_now);
  *publication = result.accepted ? result.accepted->key.publish_sequence : 0;
  return static_cast<int>(result.disposition);
}
int m1_gate_bind(void *ptr, std::uint64_t step, const char *transition,
                 std::int64_t barrier, std::int64_t ros, std::int64_t steady) {
  AdmissionToken token; token.fill(7);
  return static_cast<ReceiptGate *>(ptr)->SetExpectedPolicyStep(step, step, transition, barrier, token, ros, steady);
}
int m1_gate_admit(void *ptr, const std::uint8_t *bytes, std::int64_t ros, std::int64_t steady) {
  AdmissionToken token; std::copy(bytes, bytes + token.size(), token.begin());
  return static_cast<ReceiptGate *>(ptr)->RecordPolicyAdmission(token, ros, steady);
}
void m1_gate_inhibit(void *ptr) { static_cast<ReceiptGate *>(ptr)->Invalidate("m1_fake_control_inhibit"); }
int m1_gate_faulted(void *ptr) { return static_cast<ReceiptGate *>(ptr)->Faulted(); }
int m1_gate_empty(void *ptr) { return static_cast<ReceiptGate *>(ptr)->QueueEmpty(); }
int m1_gate_pending(void *ptr) { return static_cast<ReceiptGate *>(ptr)->HasPendingPolicyStep(); }
int m1_gate_watchdog(void *ptr, std::int64_t now) { return static_cast<ReceiptGate *>(ptr)->WatchdogExpired(now); }
const char *m1_gate_reason(void *ptr) { static thread_local std::string reason; reason = static_cast<ReceiptGate *>(ptr)->FaultReason(); return reason.c_str(); }
}

extern "C" int m2_gate_fence(void *ptr, std::uint64_t key)
{
  return static_cast<ReceiptGate *>(ptr)->PinResetFence(key);
}

extern "C" int m2_gate_reset(void *ptr, std::int64_t barrier, std::uint64_t episode,
                             std::uint32_t epoch, std::uint32_t runtime, std::uint64_t next)
{
  return static_cast<ReceiptGate *>(ptr)->BindResetContext(barrier, episode, epoch, runtime, next);
}

extern "C" void m2_gate_revoke(void *ptr)
{
  static_cast<ReceiptGate *>(ptr)->RevokePolicyAdmission();
}
