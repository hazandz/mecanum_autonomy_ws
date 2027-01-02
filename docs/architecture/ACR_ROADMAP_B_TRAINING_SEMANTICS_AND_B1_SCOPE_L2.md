# ACR — Roadmap B Training Semantics and B1 Scope (L2)

**Decision ID:** `ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2`
**Status:** `OWNER_AUTHORIZED_L2_AMENDMENT_FOR_ROADMAP_B`
**Authority:** Lead Robotics Architect approval under Owner delegation dated 2026-10-27; Owner execution instruction dated 2026-10-29.
**Implementation scope:** B1 pure core and the separately scoped B2.1 configuration/interface candidate (offline only).

## 1. Relationship to frozen Architecture

This ACR records approved Roadmap B amendments. These semantics are not
represented as pre-existing text in `MECANUM_NAV_DRL_Architecture.docx`, which
remains the highest architecture authority outside the explicit amendments
below. No Architecture DOCX bytes, Safety limit, global configuration hash
algorithm, or current resolved configuration is changed by the B1 historical
scope. For B2, §5 is the explicit L2 exception approved by the Owner for two
new public ROS message interfaces; this ACR amendment is not text that was
already present in the frozen Architecture DOCX. The amendment does not
authorize runtime, training, integration, HIL, or real robot activity.

## 2. Roadmap B profile and collection semantics

1. Training targets `sim_train` / `LOCAL_TRAINING`. Benchmark simulation uses
   `NAV2_BASELINE` or `HYBRID_AI_LOCAL`. Policy observation remains
   `float32[81] = LiDAR72 + LocalReference3 + measured twist3 + previous
   final-issued command3`; action remains normalized `float32[3]` in
   `[vx, vy, wz]`, preserving `vy`.
2. Gate 1's Roadmap B simulation evidence is objective contract and
   fault-injection coverage plus a bounded soak of 30 successful transactional
   resets and 1,000 issued commands, including forward, reverse, lateral,
   rotational and diagonal motion. Any invalid transition, silent stale/GT
   fallback, or unexpected infrastructure failure fails the gate; injected
   expected faults must be rejected or safe-stopped correctly. Counts do not
   decrease after a failure. B1 supplies pure tests; B2 owns substrate/soak;
   B3 proves Gym correctness before the first optimizer update. B1 does not run
   the soak or claim Gate 1 pass.
3. Collection runs continuously at nominal 0.10 s ROS period and uses actual
   simulation `dt` for reward. A complete rollout and bootstrap/returns are
   followed by safety stop/near-zero, pause, PPO update/checkpoint/validation,
   fresh transactional reset, and the next segment. Dedicated safety and
   steady TTL/watchdog remain effective; nonzero commands do not persist
   through optimizer gaps. Timer, TTL and receipt runtime mechanics belong to
   B2/B3.
4. A segment cutoff is orchestration metadata, not an MDP terminal or Gym
   transition. The last valid transition retains its reward, flags and next
   observation; bootstrap uses the last valid pre-stop state, never the reset
   observation. An unfinished episode is `COLLECTION_CUTOFF`,
   `episode_complete=false`, with elapsed time, length, return-to-date and
   censored exposure. It is not labeled success, collision, timeout, or
   `is_success=false` as a task result. Reset clears command history, contact,
   stuck and settle state. Partial rollout is not retained across
   infrastructure failure and private SB3 buffers are not modified. B1 adds
   no Gym, trainer or SB3 wrapper.
5. Evaluation runs each task to true terminal or a preregistered evaluation
   horizon, independent of `n_steps`, training budget or checkpoint cadence.
   Baseline and all three Hybrid models use the same horizon. Infrastructure
   timeout is not task timeout. B1 tests pure data only.
6. Roadmap B baseline is holonomic NavFn + DWB at canonical base with
   `max_vx=0.25`, `max_vy=0.20`, `max_wz=0.80`, and
   `max_speed_xy=0.32015621187164245`, under the common hard Safety envelope.
   This replaces MPPI Omni only for this Roadmap B experiment. Hybrid uses
   Nav2 Planner + PPO and does not run DWB/FollowPath in parallel. No Step-7
   launch/YAML or final-test tuning changes are authorized here.
7. `LOCAL_TRAINING` uses `LOCAL_TASK_GOAL` and noisy emulator odometry; Hybrid
   uses `GLOBAL_PATH`, localized odometry and localization health. B2 must
   version and bind those semantics into the global config/schema
   compatibility and create a new hash with the existing algorithm. B1
   creates no resolved `sim_train` artifact or replacement hash.

## 3. B1 immutable pure-core contracts

1. Receipt-v2 selection binds publisher instance, session and global config
   identity in ingress context. Receipt-v2 has no config-hash field. Final
   publication ordering uses `final_publish_sequence`; the publish stamp is
   taken after successful sequential `/cmd_vel` publication. At cutoff `t_C`,
   select the greatest publication sequence whose stamp is at or before `t_C`.
   Commit requires the adjacent next sequence with
   `t_C < stamp <= evaluation_ros_now`. Equal-stamp publications are ordered
   by final sequence. The adjacent trailing receipt proves the cutoff boundary
   only; its payload is not observation input. Missing adjacency is pending;
   mismatch, rollback or conflicting duplicates reject. No sleep, clock read,
   retry, or receipt request occurs in pure core. Only two adjacent receipts
   are required. A stop after cutoff cannot rewrite that snapshot.
2. The issued action key matches POLICY source instance/sequence and lifecycle.
   The selected command may be a subsequent valid SAFE_STOP. Normalize the
   actual final physical payload by per-axis scale and reject out-of-envelope
   values; do not clamp or synthesize zero. No receipt means no reset commit or
   transition. Receipt is publication evidence, not actuator acknowledgement.
3. `LOCAL_TRAINING` reference is computed from task goal metadata and one exact
   `VALID` noisy odometry snapshot. For `p_ref_base = R(-yaw_hat) * (goal -
   noisy_pose)`, output `float32([clip(norm/10,0,1), sin(bearing),
   cos(bearing)])`; distance zero maps to `(0,0,1)`. It carries the same exact
   timestamp/sequence as the noisy snapshot, and exact scan/noisy-odometry
   skew is zero. DELAYED, DROPPED, future or stale samples reject. No raw GT
   message/reference reaches observation code. No public odometry or TF is
   added.
4. LOCAL_TRAINING goal success uses true oracle distance `<=0.15 m`, planar
   body speed `<=0.03 m/s`, angular speed `<=0.05 rad/s`, and all required
   health continuously for 1.0 s ROS. Final yaw is not required. Health covers
   simulator/clock, reset/scenario/world/session/lifecycle/barrier, Safety,
   scan, noisy odometry/reference/twist, hidden oracle pose/twist, contact and
   selected receipt. It does not require AMCL, Nav2 or Hybrid state. Maximum
   ROS age and receive steady age use equal per-input budgets: scan 500 ms;
   noisy odometry 250 ms; oracle 250 ms; lifecycle 500 ms; receipt 500 ms.
   Future stamps reject; clock domains are never subtracted from each other.
   Existing step and reset steady deadlines remain 2 s and 15 s. Noise,
   estimate proximity or noisy goal arrival cannot establish oracle success.
5. One transition is prepared completely before committing observation, reward
   terms, terminal flags/reason, info, command history, reward baseline and
   contact pulse consumption. Failure before commit leaves all committed
   state unchanged. `ContactLatch` is pure: active contact OR pending pulse is
   collision; true sets both, explicit healthy empty clears only active,
   silence changes nothing, reset clears and rejects old lifecycle facts, and
   successful commit consumes a pulse once without clearing sustained active
   contact. Abort preserves the pulse.
6. Reward-v3-baseline is retained:
   `r_progress=clip(2*delta_d,-1,1)`, `r_time=-0.10*dt_sim`,
   `r_clearance=-0.20*max(0,(0.30-clearance)/0.30)*dt_sim/0.10`,
   `r_smooth=clip(-0.005*dot(u-u_prev,u-u_prev)/max(dt_sim,1e-6),-1,0)`,
   terminal `+15 goal | -15 collision | -3 stuck | 0 otherwise`; total is the
   sum within `1e-6`. Commands are normalized final-issued payloads. `dt_sim`
   must be finite and positive. Infrastructure failures produce no transition
   or task penalty.
7. `STUCK` requires an actually covered 10 s ROS history, planar spread
   `<0.10 m`, and true goal-distance reduction `<0.10 m`; missing-health gaps,
   reset and rollback cannot bridge the window. Termination precedence is
   collision > goal > out-of-bounds > stuck > 120 s simulation horizon.
   Task terminals set `(terminated=true,truncated=false)`; horizon sets
   `(false,true)`. A terminal event wins a simultaneous limit. Out-of-bounds
   requires an explicitly bound valid-area authority. Collection cutoff and
   infrastructure errors are not task termination.
8. V3 action decoding takes explicit typed physical scales, preserves `vy`,
   and rejects non-finite/out-of-range actions. A compatibility entry for old
   pure callers may remain; B1's V3 path does not fall back to V1 config.
9. Observation0 requires an actual post-reset-barrier published zero
   SAFE_STOP receipt and a post-rearm authoritative lifecycle identity. A
   generation is never guessed by incrementing an old value.

## 4. Evidence and implementation boundary

B1 is pure/offline implementation plus targeted pure tests. It does not add
environment, trainer, runtime adapters/producers, ROS interfaces, launch or
configuration changes. It does not run Gate 1 soak, simulation, evaluation,
training, optimizer updates, Gate 3/4, HIL or hardware. B1 evidence can reach
`IMPLEMENTED_OFFLINE_ONLY_PENDING_INDEPENDENT_AUDIT` only after its authorized
implementation, required offline checks and candidate delivery. Independent
audit and integration remain separate decisions. B2 owns simulator/runtime
substrate and soak; B3 owns Gym/PPO smoke and dependency freeze; B4–B8 remain
independent downstream Roadmap B work.

## 5. B2.1 mode-specific configuration and interface amendments (L2)

Owner execution instruction dated 2026-10-29 authorizes this continuation
under this same Decision ID. It does not create a new Decision ID or alter the
frozen Architecture. The Owner identifies B1 as `CLOSED` and integrated at
base `bbd5a3c68e6745b5d143688266e044fa25093390`; this is an explicit Owner
status statement, not an inference from commit ancestry and not an independent
audit or Gate 1 claim. B2.1 is an offline source candidate. B2 remains open;
B2.2/B2.3, runtime, Gate 1, integration, HIL, training, and real-robot
validation are not authorized by this amendment.

### 5.1 Typed schema 3.1 and compatibility boundary (D1)

`sim_train` is paired only with `LOCAL_TRAINING`, `use_sim_time=true`,
`INTERNAL_SIMULATED_ODOMETRY`, and `NOT_APPLICABLE_LOCAL_TRAINING`. Its goal
source is `LOCAL_TASK_GOAL`; this mode does not require AMCL, Nav2, or
FollowPath. `base_link` and `lidar_frame` remain the sensor frames, with the
actual static extrinsic to be bound to a future robot/sensor asset. The mode
declares no `map -> odom` or `odom -> base_link` authority. Its scenario/world
identity is separate from an occupancy-map artifact.

The canonical root remains the existing sixteen architecture sections plus
schema/provenance metadata. There is no `backend` or `gui` root. Schema 3.0
inputs keep their serialization/API behavior; optional 3.1 fields are omitted
when absent. Legacy profiles receive no default training fields. Hashing
remains the existing SHA-256/JCS implementation and projection. The existing
`sim_eval` hash remains
`501a661b1ebde9b846325cc589927823e101375a6a189fcf84cac9ac8bf0aabe`.

The seven canonical structural fragment positions remain unchanged. The new
`LOCAL_TRAINING` frames and topic/QoS fragments are independent of `sim_eval`;
they do not rewrite the shared `frames.yaml` or `topics.yaml`. Unresolved
asset/scenario requirements remain input-layer values. Production resolution
must reject a missing binding, `UNRESOLVED`, or `TEST_ONLY` binding before
hashing and return no partial resolved object. Test fixtures are never
production resolved artifacts.

### 5.2 Simulation command, safety, timing, and stopping descriptor

These values describe the approved simulation profile only: `vx=0.25 m/s`,
`vy=0.20 m/s`, `wz=0.80 rad/s`, planar norm
`0.32015621187164245 m/s`; normal acceleration `0.50 m/s²` on x/y and
`1.00 rad/s²` angular; normal jerk `2.0 m/s³` on x/y and `4.0 rad/s³`
angular. Safety period is 20 ms; POLICY TTL is 200 ms; accepted final-command
and native actuator-watchdog limits are each 100 ms steady. These are distinct
from B1 receipt admission limits of 500 ms ROS and receive-steady age. Scan
age is 500 ms in both clocks; noisy odometry and oracle age are 250 ms in both
clocks; lifecycle age is 500 ms in both clocks; backend/contact receive age
while running is 200 ms steady.

The proposed bounded simulation stopping calculation uses body radius 0.35 m,
clearance 0.05 m, geometry reserve 0.02 m, 0.50 s ROS scan budget, 0.10 s
steady post-decision pipeline budget, 2.0 permitted ROS/steady advance
factor, 0.01 s ROS physics step and clock reserve, proposed braking
`0.50 m/s²`, and braking jerk `2.0 m/s³`. The specified equation gives
`T_r=0.72 s ROS`, `A_plus=hypot(0.50,0.50)`,
`T_cancel=A_plus/2`, `T_brake=V/0.50+0.50/2`, and
`D_total=0.9062243132582557 m`; the proposed cap is `D_stop_max=0.92 m`.
This replaces the prior 0.583 m proposal. These assumptions are not runtime
measurements; ordinary acceleration limits do not prove braking capability.
If later assets or runtime checks cannot meet them, POLICY remains closed and
no threshold is relaxed by inference. Distance is evaluated after transforming
the scan into `base_link`. The bounding circle and stopping envelope are a
limited L2 simulation simplification, not a complete robot protective system
or functional-safety proof.

### 5.3 Local training interfaces and receipt-carrier boundary (D2, D3, D4)

`LocalTrainingSafetyInput` is a public safety-only noisy-twist/admission
interface. It is not `nav_msgs/Odometry`; it has no pose, goal, or raw Ground
Truth. `/mecanum/local_training/safety_input` has one session-bound ingress
publisher and is consumed by local Safety and backend admission. Its stamp is
the source noisy-odometry stamp in `base_link`; valid twist is `[vx,vy,wz]`
in SI units and exactly three finite values. DELAYED/DROPPED carries an empty
array. Config hash uses 64 lowercase hexadecimal characters. Consumers capture
steady receive time locally. QoS is RELIABLE/VOLATILE/KEEP_LAST(10).
`POLICY_OPEN` requires a valid observation0 receipt proof; other admission
states carry no fabricated proof.

B2 backend admission treats the unchanged receipt-v2 payload as the atomic
actuator carrier; `/cmd_vel` remains published only by
`FinalTwistPublisher` and is captured by the backend. No second bridge or
actuator may consume `/cmd_vel` to move the simulated robot. The publication
key is bound ingress `(session_id, config_hash, final_publisher_instance_id,
final_publish_sequence)`. Receipt-v2 has no session/config fields; the
implementation does not claim otherwise. Admission also binds lifecycle,
frame, source identity, barrier, freshness, and POLICY transition UUID.

One POLICY issuance belongs to each pending step; source sequence equals
one-based step index. Waiting for a snapshot does not create another issuance.
The next issuance follows committed transition; abort/retry in the same
identity never rewinds sequence. Session ID is Run ID and source instance is a
nonzero boot nonce. B1 `policy_transition_identity()` remains the identity
function. Safety retains POLICY identity across timer ticks. SAFE_STOP has an
independent source instance/counter. Final publication sequence advances for
each actual publication. The publisher emits `/cmd_vel` first, samples its
stamp after publication, then emits the receipt. POLICY receipt uses the bound
step/UUID; SAFE_STOP uses step zero and empty transition UUID.

Correct next sequence is validated and applied once. Exact duplicate is
ignored without refreshing watchdog; same key with changed content is a fault;
older sequence is replay and does not refresh watchdog; a gap or reordering
zeros and closes the admission segment. Missing receipt reaches the separate
100 ms steady actuator watchdog. A late receipt does not reopen a faulted
segment. Startup anchor is only a matching post-barrier SAFE_STOP zero while
inhibited. Backend or final-publisher restart invalidates the session. A
watchdog zero never creates a receipt or observation. Receipt remains evidence
of publication, not actuator acknowledgement. B1 previous-command observation
continues to represent the actual final-issued command.

The native backend independently owns zero/watchdog state; backend status
cannot fabricate a receipt. During local-zero override, applied receipt is
invalid and all applied publication key/stamp/iteration fields are zero.
`SimulationContactState` reports state, coverage and a receipt key only; it
cannot establish achieved velocity.

### 5.4 Contact coverage contract (D5)

The future native backend reads contact sensor data after each Physics update
and covers every collision in a bound asset manifest. The manifest may track
at most 64 collisions; an oversized asset is rejected. Unsupported contact
engine, missing component, iteration gap, or ingress queue overflow (capacity
128) is unhealthy, never healthy-empty. Only the exact wheel-floor pair from
the manifest may be ignored, and only for finite valid normal within 15 degrees
of vertical and finite depth in `[0,0.005] m`. Chassis-floor is not filtered.
Known robot-external contact is contact. A wheel-floor report without valid
normal/depth is unhealthy/inhibited and creates no invented collision
penalty. A confirmed contact pulse is retained even alongside a health fault.

Contact clear needs three consecutive healthy covered samples at iterations
`k,k+1,k+2` spanning at least 20 ms ROS. Silence and paused heartbeat do not
clear contact or advance coverage. An iteration gap cannot heal from one empty
sample; reset is required. Complete coverage requires the observed collision
mask to cover the manifest-required mask and no missing physics iteration.
These are future runtime obligations, not B2.1 test evidence.

### 5.5 Reset, admission, and clock contract (D6)

Future Jazzy/Harmonic services are
`/world/b2_training_arena/control` (`ros_gz_interfaces/srv/ControlWorld`) and
`/world/b2_training_arena/set_pose` (`ros_gz_interfaces/srv/SetEntityPose`).
The entity is the exact model name `mecanum_b2`; cached numeric entity IDs are
not reused. Reset order is: new identity request; actual zero receipt and
near-zero; confirmed pause; pose request/ACK; emulator seed and buffer reset;
resume while inhibited; pose/twist/contact measurement; one explicit rearm;
authoritative lifecycle/barrier; fresh exact scan/odometry pair plus reset-zero
cutoff proof; observation0 commit. Service ACK alone does not prove achieved
pose/twist. `motion_permitted` is not a prerequisite to explicit rearm.
Episode reset does not use `reset.all` or reset the simulation clock.

Total reset deadline is 15 s steady; stop/standstill phase is at most 5 s
steady and braking target at most 2 s ROS; each service timeout is 1 s; pause
and resume confirmation each have 2 s, all inside the total deadline. Pose
limits are XY 0.01 m, yaw 0.02 rad, roll/pitch 0.05 rad, and Z 0.02 m.
Standstill uses oracle/backend measurement: 3-D linear norm at most 0.01 m/s,
3-D angular norm at most 0.02 rad/s, continuously for 0.20 s ROS and at least
21 100 Hz samples with no missing iteration. Noisy twist need not be zero.
Contact must clear and footprint clearance includes 0.05 m expansion.

Unintended clock stall at 200 ms steady causes zero; 1 s causes infrastructure
abort. Rollback invalidates and aborts the session without guessing a new
generation. Expected pause creates no zero-dt transition while steady watchdogs
continue. POLICY opens only after observation0 commit; matching selected zero
receipt after barrier; backend application of that receipt without local
override; continuous contact coverage to cutoff; no contact pulse; and all
current health valid with no reset, pause, or fault. Contact after cutoff does
not rewrite observation0 and blocks the next actuator step. Rearm alone never
reopens POLICY.

### 5.6 Noise, world, scenario, and collection descriptors (D7, D8)

The simulation-only nominal profile is `B2_NOISE_N0_V1`: per-episode position
bias sigma 0.005 m per axis and yaw bias 0.010 rad; per-input-tick position
drift 0.0001 m per axis and yaw drift 0.0001 rad; linear velocity noise
0.003 m/s per axis and yaw-rate noise 0.005 rad/s; 100 Hz input, nominal
0.01 s ROS tick, zero delay and zero dropout. The existing
`SimulatedOdometryEmulator` Gaussian zero-mean algorithm stays unchanged;
drift advances on input tick, not action. Negative `B2_NOISE_DELAY_V1` uses
30 samples (nominal 300 ms), and `B2_NOISE_DROP_V1` uses dropout probability
1.0. Delayed/dropped input yields no vector and no synthetic current stamp;
validation does not clamp noisy measurement. World seed is 20261029; soak
seeds are `2026102900+i`, `i=0..29`; fault seeds are `2026103000+case_index`.

Future world descriptor is `b2_training_arena`, entity `mecanum_b2`, 0.01 s
ROS physics step, target real-time factor 1, 8 m by 8 m interior, 1 m wall
height and 0.20 m thickness, obstacle at `(2.5,0)` sized `(0.2,1,1) m`, and
a 0.10 m, 1 kg contact probe. Spawn proposal `(0,0,0.10)` with zero yaw must
be validated by assets/measurement. Sensor descriptor is
`B2_GENERIC_2D_V1`: LiDAR 10 Hz, 500 beams, `-pi..pi`, range 0.10..8 m in
`lidar_frame`; Ground Truth is 100 Hz. Scan/noisy-odometry stamps pair exactly;
1 ns mismatch rejects. Buffers are bounded at 64; no nearest match,
interpolation, or stamp relabeling.

Future scenarios are: `B2_SOAK_V1` start `(0,0,0)`, goal `(2,2)`;
`B2_GOAL_SETTLE_V1` start/goal `(0,0)` with zero command; and
`B2_CONTACT_V1` start `(0,0,0)`, goal `(2,2)`, with contact probe. Oracle and
scenario reference is `GT_ODOM_2D`; policy reference remains B1 noisy emulator
odometry. World-to-task XY/yaw identity mapping must be declared and bound,
without a fabricated map/odom TF. Candidate bounds are not a valid-area
authority and no out-of-bounds terminal is introduced without one.

Collection interval is nominal 0.10 s ROS; reward uses actual `dt`. A future
bounded collection target is 30 successful resets and 1,000 issued POLICY
commands, including the approved forward, reverse, lateral, rotational,
diagonal, and mixed motion coverage. The first 10 episodes use 34 steps and
the remaining 20 use 33 steps. Collection cutoff is not success, collision,
timeout, or truncation: `episode_complete=false` and exposure is censored for
unfinished episodes. Evaluation runs to the task horizon and is independent
of rollout/training budget. Nav2 DWB is a Roadmap B comparison only and does
not run in `LOCAL_TRAINING`.

### 5.7 Package ownership and GUI option (D8)

B2.2 is expected to own the native simulation backend and a body-motion
surrogate using the approved robot/config geometry. B2.1 creates no package,
backend, actuator, Safety runtime, reset service, ingress/coordinator,
FinalTwistPublisher change, or GUI process. The backend ownership boundary
must remain distinct from `mecanum_nav_rl` pure configuration and from robot
assets under `ROBOT_URDF_final_description`.

Future launcher design has one `gui` argument defaulting to false and accepts
only exact `true` or `false`; invalid values fail before any process starts.
False is server-only. True starts the same server plus GUI-only process, using
one world, robot, and backend. GUI startup does not itself issue simulation
control requests. The launcher contract does not wire GUI actions to play,
pause, reset, set-pose, or rearm; this describes intended launcher behavior,
not a security boundary imposed on GUI capabilities. Proposed commands are
`gz sim --force-version 8 -s --headless-rendering <world>` and
`gz sim --force-version 8 -g --gui-config <installed-config>`, with identical
GZ partition/network/resource binding. Server retains Sensors/ogre2/headless
EGL and SceneBroadcaster in either mode; disabling the window does not disable
sensor rendering. Renderer, sensor, rate, timestamps, and dependencies are
not changed. The dedicated GUI config contains MinimalScene,
GzSceneManager, and InteractiveViewControl, and does not load WorldControl,
TransformControl, Spawn, or Teleop by default. `default_exit_action=CLOSE_GUI`
and `dialog_on_exit=false`; GUI is not a read-only security boundary.

GUI startup failure is explicit and prevents collection; there is no silent
fallback. GUI close/crash after opening is recorded separately; neither
process auto-restarts and GUI exit alone does not change motion permission. A
sensor/clock health fault still follows the existing fail-stop path. GUI
interaction is not an authorized launcher control path for play, pause, reset,
set pose, or rearm. Existing evidence records requested and actual GUI state
and command. GUI adds no V3 root or config hash field, and no
bit-identical trajectory/performance claim is made. GUI launch, assets,
packaging, and runtime tests are deferred to B2.2/B2.3.

### 5.8 B2.2 backend-control service amendment (L2)

The Owner-approved B2.2 corrective adds `mecanum_nav_rl_interfaces/srv/LocalTrainingBackendControl` at `/mecanum/local_training/backend_control` and advances the interface package from 2.6.0 to 2.7.0. The eight existing messages remain byte-stable; the live inventory is eight messages plus one service. The service uses RELIABLE/VOLATILE and carries control, binding, and proof facts only. It has no Twist, action, goal, or Ground Truth fields. Receipt-v2 remains the sole atomic actuator carrier.

The schema is version 1 with operations `BIND_SESSION`, `BIND_PENDING_STEP`, `CONFIRM_OBSERVATION0`, `INHIBIT`, `VERIFY_CONTACT_CAPABILITY`, and `BIND_RESET_CONTEXT`; probe actions are `NONE`, `START`, `QUERY`, and `ABORT`. The service source and generated tests pin its complete field order, types, bounds, constants, and reason codes. Common metadata is schema/session/config/asset identity, coordinator and backend identities, request sequence, and expected binding revision. Hashes are 64 lowercase hexadecimal characters. Operation-specific fields are required only by their operation; every unused field must be zero/empty. In particular, `INHIBIT` does not require fabricated lifecycle or proof data, and QUERY/ABORT reference the exact START request.

The bringup supervisor creates a nonzero coordinator-ingress identity in an immutable run descriptor and supplies that identity to the backend and future B2.3 coordinator. The backend does not trust the first request or receipt as an identity source. This is a consistency/provenance boundary in a trusted simulation environment, not caller authentication or a security boundary. Missing identity/binding keeps actuator admission inhibited without preventing passive scene inspection.

The backend service callback validates and copies requests into an ordered queue of capacity 8; simulation updates alone apply binding changes. A mutation must apply or fail within 1 s steady time. There is at most one pending binding mutation; QUERY, ABORT, and INHIBIT remain serviceable, and INHIBIT/reset/fault cancels pending operations that could open admission. A 128-entry response cache returns exact duplicate state without reapplying or refreshing actuator watchdog. Same-sequence changed content faults; old uncached sequence replays reject; sequence gaps fault. A new ordered request consumes its sequence even when BUSY or revision mismatch is cached. Retrying BUSY requires a new request sequence. Foreign session/backend requests cannot replace the active binding.

`BIND_SESSION` is startup-only while inhibited and cannot replace source instances. `BIND_RESET_CONTEXT` accepts only a strictly newer authoritative lifecycle/barrier while inhibited, with no probe or admission-opening mutation active. It clears current/pending step and observation0 eligibility, while preserving request replay protection, source ownership, and global final-publication watermark. It does not reset/rearm, advance a generation, or create observation0. A reset context needs a matching strictly post-barrier SAFE_STOP-zero anchor; late receipts cannot repair a faulted segment. Backend or final-publisher restart invalidates the session.

`BIND_PENDING_STEP` uses B1 `policy_transition_identity()` semantics and requires source sequence equal to step index; it creates no issuance or UUID. The backend retains current and one pending POLICY identity. Timer publications for current remain valid until the first matching pending receipt switches slots; afterward the old identity rejects. SAFE_STOP has its own source/counter and does not consume the pending step. Identity is never reassigned by arrival time, and counters never rewind. Action barrier is checked strictly for the receipt to which it applies.

`CONFIRM_OBSERVATION0` is a B2.3 confirmation after its actual B1 commit, not a backend-generated commit. The selected evidence is the session-bound, post-reset-barrier SAFE_STOP-zero publication at or before cutoff, with retained application history matching key/iteration/stamp and no local override. The adjacent key is selected+1 from the same publisher, strictly after cutoff, no later than ROS now, and fresh. It proves only the boundary: it needs neither zero payload nor actuator application and cannot replace the pre-cutoff command. Missing/evicted history rejects. Confirmation enables zero-only eligibility; it does not rearm or open POLICY. POLICY additionally needs the current step, healthy Safety/input/contact and verified capability, no pause/reset/fault/inhibit, and the actual Safety/FinalTwistPublisher receipt path.

### 5.9 Controlled contact-capability probe amendment (L2)

Contact capability remains unknown until a backend-controlled infrastructure probe completes; no caller boolean can assert it. The fixture is the installed `b2_contact_probe` model named uniquely `b2_capability_probe`, separate from the robot collision mask and without changing `B2_CONTACT_V1`. It is a 0.10 m cube of mass 1 kg with source-validated inertia and a contact sensor on its exact collision.

The planned world services are `/world/b2_training_arena/create` (`SpawnEntity`, `gz.msgs.EntityFactory` to `gz.msgs.Boolean`), `/set_pose` (`SetEntityPose`, `gz.msgs.Pose` to `gz.msgs.Boolean`), and `/remove` (`DeleteEntity`, `gz.msgs.Entity` to `gz.msgs.Boolean`). Support must be verified from the installed bridge/API before build; the presence of ROS service declarations alone is insufficient. START requires a separately authorized call while bound/inhibited, before observation0 or pending POLICY; `gui=true` neither plays the world nor starts the probe.

START spawns at world pose `(-2,0,0.07)`, yaw zero, and must prove ownership and exact registry geometry. Name conflict fails without deleting an existing entity. The backend requires at least three consecutive post-Physics samples of the exact fixture-floor pair spanning 20 ms ROS with finite valid normal/depth. It raises the fixture to z=0.20, checks achieved separation from measurement, then requires three covered-empty consecutive samples spanning 20 ms. It removes only the owned fixture and verifies absence from ECM before capability becomes VERIFIED. ACK alone is not achieved pose.

The proposed total deadline is 5 s steady from START receipt, including queueing and cleanup; reserve the final 1 s for cleanup and do not start an operation that would exceed the budget. START reaches APPLIED or an error within 1 s; APPLIED means probe started, not verified. Exact duplicate START cannot spawn twice. QUERY uses a new sequence and references START. ABORT/timeout does not retry. Cleanup failure keeps inhibit and records possible fixture residue. The proof binds session/backend/asset/registry/world/engine identity and fingerprint, exact entities, physics iterations, and simulation stamps. It is invalidated by identity change, restart, clock rollback, or fault; it may survive normal episode reset only while those identities remain unchanged and no invalidating fault occurs. Robot coverage is still checked independently each physics step. Fixture contact is not an RL collision penalty; real robot contact is not cleared to pass the probe. Teardown precedes reset/buffer clearing, fresh sensors, and any later observation0 transaction.

This probe establishes only a bounded contact-capability property. It does not demonstrate contact operation in Gazebo, moving robot collision behavior, actuator behavior, braking, GUI readiness, or functional safety.

## 6. Candidate evidence disposition

The above D1–D8 amendments are Owner-approved design contracts. Candidate
source, tests, and interface declarations are separate evidence. B2.1 can
reach `IMPLEMENTED_OFFLINE_ONLY_PENDING_INDEPENDENT_AUDIT` only after its exact
offline checks and delivery are verified. This document does not assert those
checks, independent audit, integration, Gate 1, runtime, training, functional
safety, HIL, or `REAL_READY`.

## 7. B2.1 packaging and interface-regression correction scope

The Owner's 2026-10-29 continuation authorizes a bounded offline correction
within the existing B2.1 L2 decision. The candidate allowlist expands only to
include `mecanum_nav_rl/setup.py` and the historical WP-06 ROSIDL regression
test. Training configuration assets must be installed at their declared V3
share paths; the six old V3 message declarations remain exact, with the two
B2 messages added to the exact live inventory at interface package version
2.6.0. Historical WP-06 allowlist, receipt hashes, and evidence assertions
remain unchanged.

The install-closure regression must compare an explicit source/destination
inventory with `setup.py`, reject missing, misplaced, or duplicate entries,
and compare every installed V3 asset byte-for-byte under a fresh external
install prefix. Offline builds may select only `mecanum_nav_rl_interfaces`
and `mecanum_nav_rl`, using existing underlay dependencies and temporary
build/install/log directories outside the repository. These build and test
permissions add no runtime authority and do not change D1-D8, GUI, safety,
noise, reset, interface, or hash semantics. This correction remains a source
candidate until required offline checks, delivery, and independent exact-commit
audit; it does not assert package build, test, audit, integration, Gate, or
runtime results in advance.

## 8. B2.2 simulation substrate — Owner-authorized offline implementation

Under the existing L2 Decision ID, B2.2 owns the native `mecanum_sim_backend`
package, B2-only robot/world assets, body-motion surrogate, receipt admission
and independent zero watchdog, simulation measurements/contact coverage,
trusted ports and reset adapters, launch/bridge/GUI process ownership, and
asset-bound scenarios plus resolved training configurations. The implementation
must preserve the existing B1 and B2.1 contracts, use the receipt-v2 payload as
the sole atomic actuator carrier, keep backend admission inhibited by default,
and never synthesize a command publisher, lifecycle transition, receipt, or
observation0 owned by B2.3.

The body-motion controller is a simulation surrogate, not a physical mecanum
drive or validated braking model. Commands preserve body `vx`, `vy`, and `wz`;
measurements come from post-physics pose and velocity, with world/body conversion
using measured orientation. Missing or invalid measurements fail closed. Contact
coverage is bound to the installed asset manifest and actual physics iterations;
an unverified sensor component, incomplete coverage, queue overflow, or
unclassifiable wheel-floor contact is unhealthy. Reset adapters return service
acknowledgments and measured facts, but do not rearm or open POLICY.

The B2.2 offline implementation scope includes native and exact Python tests,
fresh external builds of only the five named packages, static asset closure,
scenario/manifest/config generation from source assets, and install-byte checks.
These activities do not authorize ROS graph execution, Gazebo, launch, GUI
observation, motion, reset against a live world, training, evaluation, soak,
HIL, hardware, Gate acceptance, or real-robot claims. GUI acknowledgment in
offline tests may use injected fakes; production acknowledgment remains an
explicit Owner action after the separately authorized first observation.

B2.2 remains within the Owner-approved L2 scope. Independent exact-commit
audit is required before any next step. B2.3 and runtime are separate scopes;
B2 remains open. This ACR section records approved contract and scope, not test,
build, audit, integration, Gate, or runtime results.


### 5.10 ROSIDL service constant naming correction

The request declares `SCHEMA_VERSION=1`; the response declares
`RESPONSE_SCHEMA_VERSION=1`. Both request and response retain their
`schema_version` field. The distinct generated constant name avoids a C
enumerator collision in the installed ROSIDL output while preserving the
service fields, values, and wire data. This does not establish service runtime
behavior.

## 9. B2.2 GUI observation acknowledgment change proposal — pending Owner approval

RUN001 was consumed and ended with `FAIL` on commit
`09a3304e217628a11c44f0b1380ad1a7d5ae533a`; its append-only runtime evidence is
preserved. A future RUN002 design proposes replacing the production requirement
for direct Owner scene acknowledgment and an Owner-supplied screenshot with a
Codex-operated, process-bound GUI capture and visual inspection checkpoint.
This is a proposed L2 acceptance change only. It is `PENDING_OWNER_APPROVAL`
and does not alter or supersede the prior approved requirement in §8.

If approved, the run would record `automated_observation_verdict` and
`owner_visual_review: NOT_PERFORMED` as distinct facts. It would not claim an
Owner acknowledgment, human visual acceptance, contact capability, physics or
braking validation, motion behavior, or functional safety. Owner authority
would remain the separate pre-run approval of exact packet pins and post-run
review of immutable evidence. No new runtime authorization is granted here.

The RUN002 design now specifies a bounded request/result file mailbox under the
new run's evidence root. The runner would publish a screenshot-bound review
request; Codex would inspect that exact image and atomically publish a
`reviewer_kind=CODEX` result; the runner would validate the request, packet,
session and screenshot hashes while health monitoring continues. The exchange
would not use Owner stdin/TTY or fabricate an Owner token. It remains a proposed
consistency/provenance mechanism, not authentication, and the acceptance change
remains `PENDING_OWNER_APPROVAL`.

The same design preserves the existing B2 identity types: `session_id` is a UUID
string; `coordinator_ingress_instance_id` is a nonzero `uint64`, generated once
and propagated unchanged through acquisition/descriptor/world and backend
producer/consumer binding. It does not propose an interface/schema change.
The proposed render-review checkpoint is capped at 15 s from window enumeration
through Codex image review and runner result validation. That tool round-trip
latency has not been measured; this is a disclosed feasibility risk for Owner
review, not permission to extend the current active/cleanup/total caps.

## 10. RUN002 Codex image-review acceptance decision (L2, 2026-11-02)

The Owner approved the RUN002 acceptance/design implementation by issuing
`PROMPT_CODEX_B22_RUN002_OFFLINE_IMPLEMENTATION`. Within RUN002 only, this
supersedes the pending proposal in §9 to replace direct Owner scene
acknowledgment with a Codex-operated image review. The reviewer is Codex; this
is not an Owner acknowledgment. Evidence must keep
`automated_observation_verdict: PASS|FAIL` separate from
`owner_visual_review: NOT_PERFORMED`. RUN001 history and its consumed/FAIL
outcome remain unchanged.

The approved review checkpoint is at most 60 seconds, beginning before X11
window enumeration and including process/window binding, capture, screenshot
persistence and hash, request publication, Codex image inspection, result
publisher completion, and runner validation. The active, cleanup, and total
caps remain 240, 60, and 300 seconds. The checkpoint is not refreshed. The
runner must reserve 121 seconds of active time before starting it, allowing at
most 60 seconds review, a one-second clock gate, and 60 seconds observation.

This decision authorizes offline RUN002 implementation and its specified checks
only. It grants no runtime authority. A separately audited exact packet/commit
and new Owner runtime authorization are required. It does not amend other B1/B2
contracts, add an interface or config root, alter RUN001, or authorize B2.3,
training, HIL, integration, or real-robot activity.

## 11. RUN003 inheritance of Codex GUI observation acceptance (L2, 2026-11-03)

The Owner's RUN003 preparation prompt approves carrying forward
the complete Codex-owned GUI observation acceptance in §10 to the separate
`B22_GUI_OBSERVATION_RUN003` packet, without changing its semantics. The
offline approval source is that Owner prompt, and RUN003 pins its production
source to starting commit `35f700538548e11df364013f0e94a746c809c95e`. The
review remains Codex inspection of a real, process-bound X11/XCB window image;
`automated_observation_verdict` and `owner_visual_review: NOT_PERFORMED` remain
distinct. Existing identity, mailbox, capture, health, timing, cleanup,
capacity-one, paused/inhibited-only, and no-retry criteria carry forward as
written in §10 and the audited RUN002 implementation.

This is approval for RUN003 offline packet preparation and offline checks only.
It grants no runtime authorization, Gate or milestone transition. A separately
audited exact RUN003 packet/commit and explicit Owner runtime authorization are
required. RUN001 and RUN002 remain consumed/FAIL with their evidence preserved;
their approval, guard, acquisition, and evidence are not reusable. This item
does not alter other B1/B2 contracts or authorize B2.3, training, HIL,
integration, or real-robot activity.

## 12. RUN004 inheritance and offline packet preparation (L2, 2026-11-03)

The Owner's RUN004 preparation prompt carries forward the Codex-owned GUI image
review acceptance in §§10–11 without changing its semantics. RUN004 binds its
production source pin to `10d112548f30f94d8beba50fb4fd925a7d645570`. Its
readiness path uses the audited canonical `RclpyReadiness` worker, with the
RUN004 adapter forwarding the evidence sink and checking the supervisor's
environment against the launch plan. RUN004 also records each received backend
status and clock sample before validation so a triggering sample is retained
with its processing and detection timestamps; receive time is not represented
as backend publication time.

This decision authorizes offline packet preparation and its specified offline
checks only. It grants no runtime authorization, capacity, Gate, milestone,
training, B2.3, or integration transition. RUN001, RUN002, and RUN003 remain
consumed/FAIL; their approval, guard, acquisition, mailbox, and evidence are
not reusable. A separately audited exact RUN004 packet/commit and explicit
Owner runtime authorization are required. This item does not alter other B1/B2
contracts or authorize HIL or real-robot activity.

## 13. RUN004 producer-contract clarification after consumed failure (L2, 2026-11-03)

The Owner approved this L2 clarification for offline implementation only.
Gazebo Sim 8.11.0's `sdf::Scene` to `gz::msgs::Scene` conversion does not
guarantee that `Scene.name` identifies the world. The raw scene label is
retained as evidence, but world identity is established jointly by querying
`/world/b2_training_arena/scene/info`, using the bound effective
`GZ_PARTITION`, matching the healthy inhibited backend status to the bound
world/session/configuration, and finding exactly one `mecanum_b2` in the
typed scene response, including nested models. An empty label is acceptable;
a nonempty label is not interpreted as a world name, and no expected identity
is synthesized from a request echo. This keeps the existing correct-world,
model-cardinality, run-binding, and health requirements intact.

The private readiness event protocol advances to
`mecanum_b2_scene_readiness_event/v2`; the request remains
`mecanum_b2_scene_readiness_request/v1`. This is an internal worker/parent
protocol change and does not change a ROS message or service.

For a future packet, orchestration must latch the first failure's reason,
source, phase, and steady-clock detection time immediately when detected,
before cleanup. Later errors remain separate secondary or cleanup failures
and cannot replace that primary failure. An owned-process exit requested by a
cleanup signal is a cleanup event; an unrequested exit during cleanup remains
a secondary failure. Implementations must not blanket-ignore exits merely
because cleanup is underway, and simultaneous operation/monitor completion
must not be attributed by the order in which `_wait_competing` checks branches.
Final evidence must preserve primary, secondary, and cleanup failures
separately.

Finding R004-02 is
`CONTRACT_SPECIFIED_PENDING_NEXT_PACKET_IMPLEMENTATION`. It can close only
after the next packet has a default-production-orchestration regression that
recreates timeout, cleanup signal, then server exit status 0, while retaining
the timeout as the primary failure. This clarification does not modify or
reinterpret the consumed/FAIL RUN004 journal or completion result, grant
runtime/RUN005/capacity authority, or change Gate or milestone status.

## 14. RUN005 first-failure attribution and offline packet preparation (L2, 2026-11-03)

The Owner authorizes offline implementation of the first-failure attribution
contract from §13 in a new RUN005 packet based on corrective source commit
`d6dc1c9cfe9d8820a37fa6aed290a13b7efe1336`. The runner must latch the first
failure's reason, source, phase, and monotonic detection timestamp in memory
before evidence writes or cleanup. The latch is immutable; later failures are
retained separately as secondary failures or cleanup errors. Readiness worker
failure detection is forwarded to this latch before readiness finalization and
supervisor rollback. Other failures are captured at their detection paths.

Cleanup records the verified owned-process identity and cleanup intent before
signaling. A matching exit after a requested cleanup signal is a cleanup
event; an unrequested process exit during cleanup remains a secondary failure.
Cleanup does not blanket-ignore process exits. When competing tasks complete
together, their branch inspection order is not the failure ordering authority.
Final evidence keeps `primary_failure`, `secondary_failures`, and
`cleanup_errors` distinct. Evidence, health, ownership, or cleanup failures
remain FAIL conditions.

RUN005 carries forward the approved Codex-owned GUI observation acceptance
without changing its semantics and consumes no runtime authority in this
offline preparation. RUN004 remains consumed/FAIL and its journal and other
evidence are not reinterpreted or reused. This amendment grants no runtime,
capacity, RUN006, Gate, training, B2.3, integration, HIL, or hardware
authority. Independent exact-commit audit and a separate explicit Owner runtime
authorization remain required before any runtime invocation.

## 15. RUN006 short-lived helper ownership and offline packet preparation (L0/L1, 2026-11-03)

The Owner authorizes an offline corrective for short-lived helper ownership and
preparation of a distinct RUN006 packet. RUN005 remains consumed/FAIL; its
approval, acquisition, journal and other evidence are immutable and are not
reused or reinterpreted. This section does not authorize runtime, capacity,
RUN006 execution, Gate progression, B2.3, training, integration, HIL or
hardware.

For the packet-scoped `window_helper`, `capture_helper` and file-only
`publisher`, a managed wrapper is spawned in a dedicated process session but
does not execute the target initially. The parent retains the process handle,
validates live PID/PGID/SID/start-ticks identity and performs the required
evidence callback before release. A private nonce/binding/deadline-bound
AF_UNIX framed-JSON control channel is separate from the target's stdout and
stderr. The protocol is two-stage: after identity/evidence acceptance the
parent sends `RELEASE`, the wrapper returns `RELEASE_ACCEPTED`, and only a
final nonce/binding/deadline-bound `EXEC_COMMIT` permits `execvpe`. Losing the
parent connection between those stages cannot execute the target. The wrapper
fails closed on control EOF, malformed or mismatched binding, timeout,+cancellation or pre-release evidence failure. `execvpe` preserves the
process/session identity; the planned argv and actual wrapper argv are
separate evidence facts. No shell command interpolation is used. Process
identity uncertainty remains FAIL/residue UNKNOWN, and bounded cleanup,
primary-failure attribution, dispatch outcome and secondary cleanup failures
retain the RUN005 audited contract.

RUN006 inherits the current Codex-owned GUI observation acceptance without
changing ROS, Safety, RL task/lifecycle or observation semantics. Its packet
uses a distinct run identity and canonical paths, retains the production source
pin `d6dc1c9cfe9d8820a37fa6aed290a13b7efe1336`, and may reference the already
pinned RUN005 install only after its current static fingerprints and origins
are verified. That shared install is not a reuse of RUN005 runtime evidence or
capacity. `runtime_authorization` remains `NOT_GRANTED`. Preparation and offline
tests are not runtime evidence, Gate PASS, or B2 closure. RUN001–RUN005 remain
consumed/FAIL; R003-02 remains UNKNOWN and RT002-03 remains OPEN.

## 16. RUN007 bounded window discovery and offline packet preparation (L1, 2026-11-03)

The Owner authorizes an offline corrective to RUN006 window discovery and
preparation of a distinct RUN007 packet. RUN006 remains consumed/FAIL; its
acquisition, observation journal and final result remain immutable. RUN007
does not reuse prior approval, acquisition, mailbox, evidence or capacity.
This section does not authorize runtime, capacity, Gate progression, B2.3,
B3, training, HIL, hardware or integration.

For RUN007, a live GUI process is not itself proof that its client window is
ready. The packet repeats bounded window-tree enumeration and property reads
inside one absolute review deadline while the existing health/process monitor
continues. It does not restart the GUI, simulator or a failed helper. Only one
client window whose PID, process group, session, start ticks, executable, argv
and partition are verified against the owned GUI may be bound. Foreign windows
are excluded; missing or late metadata can be evaluated on a later pass; zero
or multiple owned matches at deadline fail closed. The selected binding is
rechecked immediately before capture. Helper, parser, transport, sink,
identity, health or cancellation failures are not converted into an empty
window result. Bounded diagnostics state counts, candidate rejection reasons,
helper outcomes and truncation, without persisting desktop titles or foreign
application command lines; all enumerated candidates remain part of the
decision regardless of diagnostic truncation. Repeated discovery within the
same unconsumed attempt and checkpoint is not a retry after capacity consume.

The Owner additionally reported seeing a Gazebo window with a black
background, a white robot and no warehouse. This is a supplementary Owner
observation, not a Codex image review or RUN006 journal evidence. RUN006 and
RUN007 pin `b2_training_arena`, not a warehouse world. Static source/install
inspection confirms the arena world content, robot mesh references and GUI
configuration, but does not establish the pixels actually rendered in RUN006.
The RUN006 journal records helper exit status but not the X11 property output
needed to determine why candidates were rejected. The relationship between
window recognition and the Owner's display report, and the cause of the
reported appearance, therefore remain UNKNOWN. No claim is made that the
renderer failed, a mesh was missing, or the wrong world was loaded. RUN007
does not change world, camera, renderer, lighting, materials or assets; any
future authorized review must inspect the actual bound image against the
pinned B2 arena and robot.

RUN007 is an offline packet preparation based on preparation commit
`7338330f0db9d1e5f7ce707c872bd990551f6b40`, retaining production source pin
`d6dc1c9cfe9d8820a37fa6aed290a13b7efe1336`. `runtime_authorization` remains
`NOT_GRANTED`; no RUN007 approval, acquisition, mailbox or runtime evidence is
created by this change. RUN001–RUN006 remain consumed/FAIL. R003-02 remains
UNKNOWN and RT002-03 remains OPEN/out of scope. Offline tests and packet
delivery do not establish runtime, Gate PASS or B2 closure.

## 17. RUN008 capture diagnostics and failure/exit correlation (L0/L1, 2026-11-04)

The Owner authorizes bounded capture diagnostics, correlation of repeated
observations of the same terminal helper exit, and offline preparation of a
distinct RUN008 packet. RUN007 remains consumed/FAIL and its acquisition,
journal, final result and screenshot history are immutable. RUN008 does not
reuse an earlier approval, acquisition, mailbox, evidence or capacity. This
section does not authorize runtime, capacity, Gate progression, B2.3, B3,
training, HIL, hardware or integration.

The existing X11/XCB single-owned-window capture API and the rule rejecting
completely uniform images remain unchanged. The capture worker may report
bounded processing-stage state, null/encode/decode outcomes, dimensions, pixel
format, the uniform result and exact RGBA when verified, and PNG size/hash
when bytes exist. Unknown measurements remain null. Diagnostics travel on a
bounded stderr frame separate from PNG stdout. Parent evidence records bounded
stream counts/hashes and a sanitized, truncated excerpt; it does not put PNG
bytes or base64 in the journal. These numeric facts describe the bytes observed
by the capture path only. They do not prove that the intended rendered pixels
were captured or establish renderer, scene, visibility, or asset behavior.

A terminal capture helper failure is correlated to its capture operation,
run/session, verified process-start identity, gate and command binding, and
raw exit status. The process monitor, capture parent and final sweep retain the
first detected failure and its timestamp. A later observation of the same
failure is recorded explicitly as a duplicate only when the bindings and
status agree. Identity, operation, command or status mismatch, evidence or
signal/join failure, and unknown residue remain failures; an exit is not
reclassified as cleanup-requested without evidence of dispatch. No exit status
is rewritten. This preserves the failure's cause and ordering without claiming
that a diagnostic color statistic proves a renderer fault or recovery.

RUN008 preparation uses preparation base
`e72f16757e623751487c0e0e946d1e088fe4d62c` and retains production source pin
`d6dc1c9cfe9d8820a37fa6aed290a13b7efe1336`. Its remote snapshot is
`REMOTE_UNVERIFIED` until a direct readback is available. The packet keeps
`runtime_authorization: NOT_GRANTED`; no approval, acquisition, mailbox, or
runtime evidence is created here. RUN001–RUN007 remain consumed/FAIL. Offline
tests or packet delivery do not establish runtime, Gate PASS or B2 closure.
The cause of RUN007's uniform image remains UNKNOWN. No L2 change to capture
API/backend, desktop interaction or acceptance is included.

## 18. Contact-only infrastructure session — Owner L2 decision (2026-11-07)

Owner phê duyệt thiết kế `contact_probe_only` trong prompt “Owner chốt giao
Codex hoàn tất phần kỹ thuật B2.2”, tiếp nối source `e63110240437b1dee465f5d33c2fb08a91c0d391`.
Đây là ngoại lệ có giới hạn cho context contact tại §5.9; không tạo hoặc giả
lifecycle, publisher, receipt hay observation0 của B2.3 theo §8.

Cờ SDF `contact_probe_only` mặc định `false`, chỉ nhận literal `true`/`false`,
được đọc một lần trong khởi tạo backend và pin trong runtime world/profile.
Phiên contact-only dùng session/config/asset/world, coordinator-ingress từ
run descriptor và backend instance thật; không gọi `BIND_SESSION`, không
khởi tạo actuator gate. Các lifecycle/source/step/observation0 fields phải
zero/empty. Receiver chỉ chấp nhận `VERIFY_CONTACT_CAPABILITY` với
START/QUERY/ABORT và `INHIBIT`, sau toàn bộ kiểm identity, sequence, revision,
cache và deadline hiện hữu. Các operation binding/reset/rearm/observation0
bị từ chối. POLICY không mở; emergency zero được giữ ở mỗi update kể cả khi
contact capability đã VERIFIED. Mode không đổi được qua service.

Phiên được phép resume simulation khi robot vẫn inhibited để Physics đo
fixture riêng. Giữ nguyên hình học, pose spawn/lift, exact fixture-floor
pair, ít nhất ba mẫu liên tiếp spanning 20 ms cho contact và covered-empty,
đo separation sau Physics và xác minh fixture đã xóa khỏi ECM của §5.9.
START chỉ bắt đầu phép thử, không phải proof. Giữ 5 s steady từ ingress,
dành 1 s cuối cleanup; timeout/ABORT không retry cùng START. Context/proof
bị hủy khi đổi session/backend/config/asset/world/engine/fingerprint, clock
rollback hoặc restart, độc lập sự tồn tại actuator gate. Proof chỉ thuộc
phiên infrastructure này, không chuyển thành motion eligibility của B2.3.

Owner cấp trước runtime mô phỏng có điều kiện sau khi Codex tự kiểm offline,
build/install và exact packet. Mỗi packet có ID/guard capacity-one/evidence
mới, chỉ chạy một lần; không consume lại GUI 001 hoặc các run/probe lịch sử.
Codex tự review kỹ thuật và tiếp tục trong phạm vi này. Không hardware,
training, B2.3, integration hoặc Gate. Workspace audit độc lập ở bàn giao;
Owner quyết định milestone/integration riêng. Mục này ghi authority và
contract, không tự tuyên bố test/build/runtime hoặc CAPABILITY_VERIFIED.

## 19. B2.3 · Ngoại lệ L2 S2a–G1 v1.1.1 cho chuyển động thông thường

Mã cha `ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2`. Mã quyết định con `ROADMAP_B_S2A_NORMAL_MOTION_ENVELOPE_L2`. Owner duyệt nội dung ngày 16/12/2026, DP-S2A-01 đến 05. Hiệu lực trong repository phụ thuộc quy trình tích hợp theo PEP-001.

Ngoại lệ này chỉ áp dụng cho lệnh POLICY thông thường của B2.3, đồng thời đúng sim_train, LOCAL_TRAINING và profile S2a–G1 được định danh hợp lệ. Trong phạm vi đó, điều chỉnh duy nhất yêu cầu dùng chung giới hạn chuyển động theo Architecture §31 và cách giới hạn ở §32 bước 15, bổ sung nghĩa cho ACR §5.1–5.2. Ngoại lệ cho phép profile này khác profile cũ về hard normal jerk và xác định điểm bảo đảm gia tốc bình thường. Không thay thứ tự ưu tiên, đường dừng và các bước kiểm tra còn lại.

SafetySupervisor vẫn là bên duy nhất lựa chọn và giới hạn lệnh. Vận tốc và gia tốc lệnh thông thường là giới hạn cứng tại mẫu S theo thời điểm quyết định monotonic steady và điều kiện ghi nhận thành công. Độ giật thông thường là chỉ số chất lượng theo các mốc đã duyệt. Bắt buộc áp dụng trọn AMEND-01, AMEND-02, AMEND-03 và các nghĩa vụ §3–§5 v1.1.1 kèm theo. Không diễn giải thay đổi này thành quyền làm mềm giới hạn phanh, sửa lệnh sai thành hợp lệ hoặc trì hoãn dừng khẩn cấp.

FinalTwistPublisher tiếp tục độc quyền phát /cmd_vel. Final và backend bảo toàn tải lệnh hợp lệ, kiểm vận tốc, danh tính, thẩm quyền, thời hạn, thứ tự và cơ chế giám sát tương ứng. Không cam kết gia tốc cứng từ mốc phát Final, mốc áp dụng backend hay chuyển động đo. Giữ B1, receipt-v2, cutoff, current/pending, reset, observation 81D, action 3D, Reward-v3, §34, §47, §50 và các tiêu chí nghiệm thu. Giữ điều kiện dừng 0,92 m và đóng POLICY nếu chưa đủ chứng cứ.

Giữ hành vi cấu hình cũ. Cấm kích hoạt ngầm, ghép chéo định danh hoặc dùng profile này cho teleop, DWB, Hybrid, deploy_sim, deploy_real hoặc firmware. Vẫn phải chứng minh công bằng trước benchmark. Việc ghi nhận không cấp quyền chọn cách triển khai, sửa mã, chạy thử, huấn luyện, thử phần cứng hoặc đóng mốc.

**Phạm vi hiệu lực.** Trên nhánh công việc, đây là ứng viên tài liệu. Việc ghi nhận chính thức yêu cầu kiểm toán tập trung, Owner phê duyệt riêng đúng commit, tích hợp fast-forward và kiểm tra lại ref từ xa. Không có quyền triển khai hoặc chạy thử phát sinh từ việc tích hợp tài liệu.

### 19.1. Năm nội dung Owner đã phê duyệt ngày 16/12/2026

| ID | Nội dung được duyệt | Giới hạn và chi phí |
|---|---|---|
| DP-S2A-01 | Hard V/A, jerk bình thường thành metric | Tránh giao V/A/J rỗng. Phải theo dõi dao động và giữ jerk phanh. |
| DP-S2A-02 | G1 với AMEND-01/02/03 | Cam kết tại S theo timestamp quyết định. P/B/M cần bằng chứng riêng. |
| DP-S2A-03 | Chỉ áp dụng phạm vi §3 và định hướng local v2 | Tránh đổi legacy. Tốn công xác minh consumer và công bằng trước benchmark. |
| DP-S2A-04 | Giữ giả thiết phanh §5.2 và Dstop 0,92 m | Chưa xác nhận năng lực phanh. Không đủ bằng chứng thì giữ POLICY đóng. |
| DP-S2A-05 | Tách quyết định contract khỏi triển khai và runtime | Chưa chọn numeric implementation. Không cấp quyền sửa, chạy hay đóng mốc. |

### 19.2. Hợp đồng S2a–G1 v1.1.1, các mục 3 đến 5

Trong bảng §19.1, các dẫn chiếu §3 và §5.2 trỏ đến hợp đồng S2a. Các mục có nhãn S2a dưới đây giữ số mục nội bộ của văn bản v1.1.1 đã được kiểm toán. Trong phần này, §3–§5 và các tiểu mục không kèm tên tài liệu trỏ tới hợp đồng S2a. Các tham chiếu ghi ACR hoặc Architecture giữ nghĩa theo tài liệu tương ứng. Cách gọi “dự thảo” hoặc “trình duyệt” trong văn bản gốc phản ánh thời điểm soạn. Nội dung hợp đồng được duyệt theo phạm vi ở §19.1. Các ví dụ số học, nhận xét về mã nguồn và lựa chọn kỹ thuật còn đề xuất không tạo thêm quyền. Định hướng ở S2a §5.3 không kích hoạt cấu hình hoặc chọn numeric ID. Khi chưa có đúng profile v2 thì không sử dụng S2a.

Mốc tham chiếu mã B2.3 trong các liên kết bên dưới là `e9e1cc0244e0026d36d6957ee98b175b567da573`. Các dẫn chiếu này chỉ mô tả bằng chứng tại mốc đó. Các phương án số học A, B, C lần lượt là binary64 nghiêm ngặt, lưới 2⁻⁴⁰ và lưới 2⁻³².

#### S2a 3. Điều khoản hợp nhất trình duyệt

**Phạm vi hiệu lực đề xuất.** Chỉ normal POLICY của B2.3 trong `sim_train/LOCAL_TRAINING` có profile S2a–G1 được định danh, sau quyết định L2 rõ ràng của Owner. Ngoại lệ tại Architecture §31 và §32 bước 15 chỉ thay yêu cầu hard normal jerk của profile này và xác định nơi bảo đảm gia tốc. Cho phép profile training này khác profile legacy trong phạm vi B2.3. Bổ sung nghĩa tương ứng vào ACR §5.1–5.2 nếu được phê duyệt. Không thay §34, §47, §50, B1, ACR §5.3/§5.8, nguyên tắc so sánh công bằng, hoặc quyền điều khiển. Không tự áp dụng cho DWB, Hybrid, teleop, MANUAL_SLAM, deploy_sim, deploy_real, firmware.

| Trục | Vận tốc cứng V | Gia tốc cứng A tại S | Jerk thông thường dùng để đánh giá |
|---|---:|---:|---:|
| x | 0,25 m/s | 0,50 m/s² | 2 m/s³ |
| y | 0,20 m/s | 0,50 m/s² | 2 m/s³ |
| yaw | 0,80 rad/s | 1,00 rad/s² | 4 rad/s³ |

Giữ planar 0,32015621187164245 m/s. Normal jerk vượt tham chiếu chỉ tạo số liệu chất lượng trong S2a. Giữ mọi tiêu chí đánh giá jerk hiện hành, braking jerk, dừng khẩn cấp và các ngưỡng thời gian.

##### S2a 3.1 AMEND-01 · Từ action đến target hợp lệ

1. Emergency, critical fault, reset, revoke, SAFE_STOP và watchdog giữ quyền ưu tiên trước mọi xử lý normal. Không trì hoãn zero khẩn cấp để thỏa gia tốc normal.
2. Adapter phải kiểm đúng chế độ, profile, quyền, action 3D theo V3, thứ tự x/y/yaw, hữu hạn và từng phần tử thuộc [−1,1] trước khi nhân scale. Action sai bị từ chối, không cắt về biên. Giữ nguyên raw action để truy xuất.
3. Đối với action hợp lệ, target vật lý lý tưởng được xác định từ giá trị biểu diễn của action nhân scale thập phân chính xác. Ánh xạ sang mã truyền gần nhất **trong** miền vật lý trước khi tạo CommandEnvelope, hòa thì ưu tiên trị tuyệt đối nhỏ hơn. Không làm tròn ra ngoài rồi cho Safety sửa. Đây là quy tắc biểu diễn trong adapter S2a, không sửa B1, không tạo limiter vận tốc thứ hai.
4. Safety kiểm độc lập nguồn, mode, session/binding, lifecycle, generation, epoch, instance, barrier, sequence, frame base_link, tuổi gốc, health, admission, thành phần ngoài mặt phẳng, hữu hạn, giới hạn trục và planar. Dùng dữ liệu liên kết để kiểm các trường không có trong message. Command sai hoặc thiếu căn cứ phải bị loại, không tạo S bình thường, không gia hạn quyền từ mẫu sai. Xử lý zero, fault, duplicate và replay đúng authority hiện hành. Không cho một lệnh tới muộn tự mở lại đoạn đã đóng.
5. Chỉ target hợp lệ mới được đưa vào phép chiếu §3.3. Command x = 0,40 m/s phải bị bác trước khi chiếu. Action y = +1 hoặc yaw = −1 hợp lệ phải ánh xạ được vào biên phía trong dù binary64 gần nhất của 0,20 hoặc 0,80 lớn hơn giới hạn thập phân. Phân biệt đích lý tưởng, payload gửi, đích có thể biểu diễn tại S và output. Nếu có hai lần lượng tử hóa, khóa thứ tự và chứng minh sai lệch tổng ở gate C.

**Căn cứ.** [ACR decoder](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/docs/architecture/ACR_ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2.md#L131), [decoder V3](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/actions/ppo_decoder.py#L147), hai đường tạo envelope [early bind](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py#L14214) và [thông thường](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py#L14686), [Safety nhận lệnh](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/safety_supervisor_node.py#L1155). Cả hai đường runner đều có phép nhân trực tiếp. Kiểm finite và identity trong callback chưa đủ chứng minh mọi giới hạn biên. Phải kiểm hai đường cùng semantics trước activation, không kết luận runtime đã phát sai lệnh.

##### S2a 3.2 AMEND-02 · Mốc thời gian và trạng thái S

**S** là mẫu quyết định bình thường do Safety sở hữu, được ghi nhận khi lời gọi phát accepted envelope tương ứng hoàn tất thành công cục bộ. Trong vùng xử lý tuần tự, lấy thời điểm quyết định t bằng monotonic steady nguyên ns. Tính n = t − t_trước từ **mẫu S đã ghi nhận gần nhất cùng đoạn**, h = n/10⁹ giây. Yêu cầu n dương, không dùng 20 ms danh định làm giá trị thay thế hay cận dưới. Không dùng thời điểm trả về của publish, thời điểm Final nhận hoặc ROS stamp để tính h.

- Sau zero barrier, thiết lập anchor mới với vận tốc zero và mốc steady hợp lệ có bằng chứng. Nếu chưa có anchor thì giữ zero. Không suy đã dừng cơ khí từ anchor này.
- Khi quyết định còn tạm thời, chưa thay S. Chỉ ghi đồng thời vận tốc thực đã xuất, timestamp quyết định và định danh đoạn sau thành công. Không để tick khác dùng trạng thái đang chờ. Nếu quyền bị thu hồi trong lúc phát, lưu sự kiện đúng thực tế nhưng không dùng nó để tiếp tục đoạn đã đóng.
- Nếu lỗi hoặc không biết publish có thành công hay không, bảo toàn bằng chứng, đóng đoạn và xử lý an toàn. Không dùng mẫu này làm anchor, không khẳng định downstream chưa nhận. Không tự gửi lại nonzero. Hoãn trước quyết định không tạo mẫu mới.
- Gián đoạn lịch trong đoạn còn quyền dùng elapsed thật. Không tích lũy qua pause, reset, SAFE_STOP, revoke, expiry, đổi nguồn, handover, fault hoặc thời gian bất hợp lệ. Chuyển action cùng nguồn, cùng quyền liên tục không mặc nhiên xóa S. Không lấy retry để làm mới tuổi gốc.
- Final hoãn hoặc bỏ publication không hoàn tác S. Ví dụ hai thời điểm quyết định cách 20 ms, hai lần hoàn tất phát cách 16 ms. Với Δv = 0,01 m/s, hai thương sai phân là 0,50 và 0,625 m/s². G1 chỉ cam kết giá trị thứ nhất.

[Hiện trạng Safety](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/safety_supervisor_node.py#L1583) ghi memory trước lời gọi publish ở dòng 1615. Đây là khác biệt cần giải quyết khi được phép triển khai. Trạng thái S không phải xác nhận DDS đã giao, Final đã phát hay Backend đã áp dụng.

##### S2a 3.3 AMEND-03 · Chọn vận tốc khả thi gần đích nhất

Với từng trục, v là giá trị S đã ghi nhận hoặc anchor hợp lệ, d là target đã qua §3.1. V, A là hằng số dương theo bảng. Trên số thực đặt L = max(−V, v−Ah), U = min(V, v+Ah). Giá trị tham chiếu là phép chiếu d lên [L,U]. Do L ≤ v ≤ U, miền luôn có nghiệm khi trạng thái hợp lệ. Điều này cho bất biến nhiều bước về V và A, không cần biết action tương lai.

**Quy tắc máy bắt buộc trong bản dự thảo.** Mỗi numeric ID xác định tập mã vận tốc hữu hạn Q, chứa zero, có thứ tự và khôi phục chính xác. Dùng đúng giá trị biểu diễn của payload. Chọn d* là mã gần d nhất trong Q ∩ [−V,V], hòa thì chọn trị tuyệt đối nhỏ hơn. Quy ước zero duy nhất. Từ các mã thuộc Q ∩ [L,U] và nằm giữa v và d* kể cả hai đầu, chọn mã y có khoảng cách tới d* nhỏ nhất. Đây là bước lớn nhất về đúng phía đích không vượt đích. Không cho phép tùy ý đứng yên hoặc chỉ tiến một mã nếu còn mã tốt hơn. Không cho phép phương án xấp xỉ chưa chứng minh tương đương.

**Hậu điều kiện** trên chính giá trị xuất đã biểu diễn, kể cả sau round-trip của payload.

- |y| ≤ V và |y−v| × 10⁹ ≤ A × n. Dùng so sánh chính xác hoặc phép toán đã chứng minh bảo toàn bất đẳng thức. Không thêm epsilon.
- Với x, y, kiểm chuẩn planar. Góc hộp cho √0,1025 ≈ 0,320156211871642434 m/s nằm trong giới hạn. Không thay đổi từng thành phần tại Final hoặc Backend để bù lỗi.
- Trạng thái tiếp theo lưu đúng y và mốc §3.2. Gia tốc, jerk đã làm tròn chỉ dùng chẩn đoán. Không dùng bản rút gọn hiển thị để khôi phục. Không tự đổi lưới hoặc tái dùng trạng thái từ session đã mất quyền. Không chứng minh được version, đoạn, thời gian, tính toàn vẹn và authority thì fail-safe, khởi tạo lại theo barrier hợp lệ.
- Trạng thái v hợp lệ luôn là một mã khả thi. Nếu không có bước tiến khả thi ở một mẫu, chỉ giữ v khi quyền còn hiệu lực và ghi rõ nguyên nhân. Numeric ID phải chứng minh điều kiện tiến triển trên miền thời gian cho phép, không được dựa vào việc kéo dài deadline.

**Chứng minh tiến triển.** Với target cố định trên số thực, sai số sau N bước là max(0, e₀−AΣh). Chỉ hội tụ hữu hạn khi tổng thời gian đạt ngưỡng ở một bước hữu hạn. Với lưới đều q và thời gian nᵢ ns, ngân sách Mᵢ = floor(A nᵢ/(10⁹q)). Nếu D là khoảng cách theo số mã thì bước thực đi min(Mᵢ,D) mã, do đó D_N = max(0,D₀−ΣMᵢ). Bước có thể tới đích lần đầu khi tổng Mᵢ đạt D₀. Với q = 2⁻⁴⁰ hoặc 2⁻³² và A ≥ 0,5, ngay 1 ns có ít nhất một mã. Với Q không đều phải chứng minh tương tự theo khoảng cách giữa mã kề nhau. Đổi target từng mẫu vẫn giữ V/A nhưng không hứa bắt kịp mọi quỹ đạo. Đảo chiều bình thường không tự tạo SAFE_STOP.

**Trước khi duyệt implementation**, khóa numeric ID, miền mã, độ rộng biến và tích trung gian, ánh xạ hai dấu tại biên và hòa, kiểm thời gian, quy tắc serialize/restore, hậu kiểm cùng phép chiếu tham chiếu. Không để numeric ID trống, lạ hoặc ngầm chọn mặc định khi kích hoạt. Chưa chọn A/B/C thay Owner hoặc nhóm thực thi.

#### S2a 4. Trách nhiệm xuyên tầng và điều kiện giữ nguyên

| Tầng | Quy tắc và giới hạn chứng cứ |
|---|---|
| S · Safety | Chủ sở hữu duy nhất của giới hạn chuyển động thường. G1 giữ hard V/A theo §3.2. Giữ emergency latch, fault và manual reset. |
| P · Final | Publisher duy nhất của /cmd_vel. Kiểm V, quyền, thứ tự và freshness. Không thay payload normal hợp lệ. Chỉ tăng sequence khi phát Twist thành công, lấy ROS stamp sau publish. Hoãn hoặc bỏ trước phát không tạo P. Retry cần kiểm lại thứ tự, lease và cutoff. |
| Receipt-v2 | Evidence của P, đồng thời là carrier chấp hành của LOCAL_TRAINING. Nếu P thành công nhưng receipt lỗi, giữ P và sequence, ghi lỗi, không tự phát lại nonzero, không tạo receipt giả, không suy B hoặc commit B1 thiếu chứng cứ. |
| B · Backend | Kiểm V, identity, ordering, TTL, admission và watchdog. NEW có application key và physics iteration. HELD có nguồn gốc còn hiệu lực, không tăng số application. Local zero override không tạo receipt. |
| M · Chuyển động đo | Dùng pose/twist sau physics và simulation time. Không suy kết quả từ command. G1 không cam kết hard A ở P/B/M. |

**Cutoff.** B1 chọn receipt có sequence lớn nhất trong tập hợp lệ với stamp ≤ tC. Receipt liền sau có stamp > tC và ≤ ROS now chỉ làm chứng biên. Giữ previous Final, observation 81D, action 3D, Reward-v3, identity B1, một issuance mỗi bước, current/pending, reset và điều kiện observation0. Không dùng S, B hoặc M thay P. Giữ counters riêng thuộc chủ sở hữu hiện hành.

**Thời gian.** Chu kỳ Safety danh định 20 ms, POLICY TTL 200 ms, Final timeout và watchdog actuator độc lập mỗi bên 100 ms steady. Tuổi receipt B1 tối đa 500 ms theo từng clock như ACR. Không đổi deadline, timer, hoặc dùng timeout của tầng này thay tầng khác. Với Δv = 0,01 m/s, P cách 19 ms cho 0,5263 m/s². Hai NEW cách 10 ms cho 1 m/s². Không thêm limiter thứ hai. G2 chỉ loại mẫu có thể gây mất publication suốt pha tăng tốc nếu delay giảm từ 2 xuống 1 ms.

**Đánh giá độ mượt.** Đề xuất dùng aᵢ = Δvᵢ/hᵢ và jᵢ = 2(aᵢ−aᵢ₋₁)/(hᵢ+hᵢ₋₁) theo trung điểm. Báo riêng S, P, B theo NEW, B theo tick và M. Tách normal, reset, emergency. Không nối đạo hàm xuyên đoạn. Với trọng số thời gian wᵢ = (hᵢ+hᵢ₋₁)/2, báo RMS = √(Σwᵢjᵢ²/Σwᵢ), P95/P99 theo phân phối thời gian tích lũy, max |j|, tỷ lệ thời gian vượt tham chiếu, độ phủ và khoảng thiếu. Không đủ mẫu thì ghi thiếu. Không thay acceptance.

#### S2a 5. Số học, phanh và tương thích

##### S2a 5.1 Đối chiếu các phản ví dụ

| Finding | Kết luận và hệ quả |
|---|---|
| NUM-01 | q = 2⁻⁴⁰, n = 23.259.951 ns, A = 0,5 cho ngân sách chính xác 12.787.293.292,999999488. Floor hợp lệ là 12.787.293.292. Số thực máy gần nhất có thể làm dư một mã. |
| NUM-02 | 20.000.000 × 2³⁹ vượt signed int64. Rút gọn ngân sách trục x/y thành floor(n·2³⁰/1.953.125), yaw dùng 2³¹. Vẫn cần chứng minh miền n và mọi phép tính. |
| NUM-03, NUM-05 | Nếu đích gần nhất tương ứng 0,1 m/s, từ zero, 20 ms, A = 0,5, sau 10 bước q = 2⁻⁴⁰ thiếu 8 mã và q = 2⁻³² thiếu 10 mã. Cần cập nhật thứ 11. Không thay deadline. |
| NUM-04 | q = 2⁻³² có mã yaw tối đa 3.435.973.836, chênh hai đầu 6.871.947.672, vượt signed int32. Tích trực tiếp n·2³² chỉ vừa signed int64 khi n ≤ 2.147.483.647 ns. |
| NUM-06 | Ví dụ chỉ đi một mã 2⁻³² mỗi 20 ms cần khoảng 248,55 ngày để đạt 0,25 m/s. Điều khoản §3.3 loại hành vi này. |

Với A, binary64 cần chứng minh chọn mã và hậu kiểm nghiêm ngặt. B và C đều có thể xét. C có lợi thế về độ rộng một số phép tính, chưa chứng minh tối ưu ở mọi lịch. Khi Ah ≥ 2V, miền tốc độ theo trục đã phủ hết hộp. Có thể dùng nhận xét này cho chứng minh tránh overflow sau khi kiểm thời gian, TTL và quyền, không cắt timestamp thật. Không suy PASS từ 370 ca cũ hoặc từ phân tích trên giấy.

##### S2a 5.2 STOP-01/02

Giữ [ACR §5.2](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/docs/architecture/ACR_ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2.md#L187). V = 0,32015621187164245 m/s. Tr = 0,50 + 0,10 × 2 + 0,01 + 0,01 = 0,72 s ROS. A₊ = √0,5 m/s². Tcancel = A₊/2. Tbrake = V/0,50 + 0,50/2. Dtotal = 0,35 + 0,05 + 0,02 + V(Tr + Tcancel + Tbrake/2) = 0,9062243132582557 m. Dstop giữ 0,92 m. Dư khoảng 13,776 mm, tương đương khoảng 43 ms ROS ở tốc độ V nếu mọi giả thiết khác giữ nguyên. Đây không phải ngân sách trễ mới.

Thêm 50 ms ROS làm Dtotal khoảng 0,922232 m. Nếu không có cận tốc độ độc lập trong pha triệt gia tốc, a₀ = √0,5 cùng hướng và jerk −2 có thể làm tăng thêm a₀³/(3×2²) ≈ 29,46 mm chỉ trong pha này. Đây là phản ví dụ cho suy luận thiếu giả thiết. Không khẳng định quỹ đạo đó đã xảy ra. Cận trên của |jerk| không chứng minh tốc độ phanh tối thiểu.

Giữ riêng braking jerk 2 m/s³ và giảm tốc đề xuất 0,50 m/s². Cần chứng minh vận tốc, trễ, tỉ lệ ROS/steady, phép chuyển scan về base_link, profile phanh hoặc tổng quãng đường đo và bất định trước mở chuyển động tương ứng. Không đạt hoặc chưa chứng minh thì POLICY tiếp tục đóng. Đo simulator cần quyền riêng. Phần cứng cần xác nhận riêng theo hướng, tải, pin, sàn, nguồn, UART/MCU, watchdog và E-stop. Không dùng quãng đường lệnh để ký xác nhận quãng đường đo.

##### S2a 5.3 CFG-01

Giữ root 3.0 và 3.1 cũ, giữ hash và API v1. Đề xuất v2 ở training.local_training.schema_id = `mecanum.local_training/v2` ghép duy nhất với `B2_LOCAL_TRAINING_S2A_G1_V1` tại command_safety.safety_policy_id, guarantee point Safety accepted theo §3.2, numeric ID xác định, normal jerk reference và braking descriptor tách biệt. Giữ SHA-256/JCS và phép chiếu bỏ riêng provenance.config_hash. Gắn đúng version ngoại lệ vào nội dung có hash, không sửa digest DOCX lịch sử.

Cấm ghép chéo v1/v2, profile lạ, thiếu trường, policy ID hoặc numeric ID không hỗ trợ. Consumer cũ không được kích hoạt v2 dựa trên khóa cũ. Kiểm cả [model](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/config/v3_models.py#L595), [validator](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/config/v3_validators.py#L86), [compiler](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/config/v3_compiler.py#L251), [Safety](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/safety_supervisor_node.py#L1010), [worker JSON trực tiếp](https://github.com/hazandz/mecanum_autonomy_ws/blob/e9e1cc0244e0026d36d6957ee98b175b567da573/ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py#L16365) và launch. Chỉ xem xét root 3.2 khi có bằng chứng giải pháp nhỏ hơn không thể từ chối an toàn. Không sinh config mới trong vòng này.

## 20. ACR-SIMPLE-2D-RESEARCH-01 v0.2

**Quyết định L2 của Owner ngày 28/12/2026** thuộc hồ sơ mẹ
`ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2`. Chỉ thị “KÍCH HOẠT SIMPLE 2D
V0.2” phê duyệt Q21–Q26 và điều khoản dưới đây cho `RESEARCH_PY2D_V1`.
Owner xác nhận `DESIGN_PASS` và `M1_EXECUTION_PROMPT_PASS`. Hai kết quả
này xác nhận nội dung thiết kế và prompt. Việc thực thi từng mốc cần quyền riêng.

- Nguồn quyết định và các số trang dưới đây thuộc `DP_SIMPLE_2D_FIRST_v0.2_2026-12-28.md`,
  SHA-256 `a0edf36be708417db52a89f26d3108b09192a86481d5cc51b378c22081a0eac6`.
- Prompt M1 đã duyệt là `PPO_SIMPLE_2D_M1_PROMPT_v0.2.md`,
  SHA-256 `a90981093faa8910fd17ed36c098f0baf1bfae244d6e16a56d8515199e5e71fc`. Đây là mã của nội dung prompt, không cấp quyền chạy job.

### 20.1. Ngoại lệ được phê duyệt

Đây là sửa đổi tường minh, có giới hạn đối với các mục của Architecture
và ACR này (G03) được chỉ ra trong §2 của DP. Bản DOCX đóng băng vẫn giữ
nguyên. Nguyên văn điều khoản đã duyệt như sau.

Cho phép duy nhất profile RESEARCH_PY2D_V1, Python cục bộ cách ly, thực hiện M1 kiểm môi trường bằng lệnh mẫu, M2 huấn luyện thử và đánh giá độc lập, M3 nghiên cứu checkpoint, train và đánh giá trong ngân sách từng mốc được duyệt. Miễn riêng điều kiện phải hoàn thành Gate 1, B2 và B3 trước các hoạt động đó. M2 cần M1 đạt và M3 cần M2 đạt. Cho phép M1 dùng Gym cô lập và M2–M3 học cục bộ theo đúng mốc đã duyệt, không áp guard runtime cho thí nghiệm này. Không miễn cổng nào cho lộ trình chính thức.

| Điều khoản chịu tác động | Thay đổi chỉ trong profile này |
| --- | --- |
| DOCX §38, §51 và kết luận. G03 §2.1–2.3, §4 | Cho phép train và eval nghiên cứu trước Gate 1. Không nhận tín chỉ Gate, B3, B5 hoặc đánh giá B chính thức. Không mở final_test niêm phong. |
| DOCX §16–23, §31–34, §41.1, §47. G03 §2.7, §3, §5 | Đồng hồ giả lập, lệnh cục bộ, zero reset, vòng đời và đo tại tr. 5–7 thay đường ROS, receipt và Safety phân tán. Q23 chỉ dùng trong mô hình. Không công bố topic hay giả chứng từ. |
| DOCX §25–26. G03 §2.3–2.5 | Ở mốc 256 giữ nguyên trạng thái ảo giữa hai rollout. Không tích phân khi cập nhật. Chỉ dùng hồ sơ nghiên cứu tr. 8–10. Cho nhập riêng trọng số cũ theo điều kiện tr. 10. |
| Hết phạm vi | Kết thúc tại M3 hoặc khi bị thu hồi. Thay phiên bản, mở đầu ra thật, mở B2.3, M4 hay M5 đều ngoài ngoại lệ. Dừng phần xung đột. |

### 20.2. Phạm vi Q21–Q26 của DP v0.2

- **Q21** — Điều khoản L2 tr. 2 cho M1–M3 nghiên cứu độc lập ngoài Gate 1.
- **Q22** — Cho phép ghi issued cục bộ, tick đồng bộ, giữ trạng thái khi PPO cập nhật.
- **Q23** — Một limiter dự phòng trên lưới nguyên, đúng h cố định, tr. 3–4.
- **Q24** — Chốt góc, độ phủ, terminal, thưởng, thời gian giữ và phân tầng tương thích.
- **Q25** — Phân quyền theo milestone. M1 không có train. M2 đúng 512 bước và 2 rollout.
- **Q26** — Giữ hai job ngoài đường găng, R4 đóng băng, D1 và AD-01/02/03 giữ nguyên.

Trong M1 chỉ kiểm môi trường bằng lệnh mẫu, không tải, đánh giá hay huấn
luyện mô hình. Chỉ đề xuất M2 sau khi M1 đạt đủ tám nhóm và kiểm toán
độc lập đạt trên đúng bản khóa. M2 và M3 vẫn cần phê duyệt riêng theo mốc.
Lệnh mô phỏng chỉ cập nhật trạng thái cục bộ, `runtime_eligible=false`.
Không đưa Ground Truth vào observation, không bỏ kiểm tra va chạm và
không tạo mẫu hoặc phần thưởng giả.

Ngưỡng STOP cố định 0,92 m của §19 không áp dụng cho vòng nghiên cứu
cô lập này. Giữ nguyên §19, D1, AD-01/02/03, R4 đóng băng, 29 ca B2.3
và 38 GAP. Không đổi Safety, quyền STOP, ROS 2, Gazebo, UART, HIL hay phần
cứng. Giữ nguyên Gate 1 chính thức, gồm kiểm hợp đồng, bơm lỗi, 30 reset
giao dịch thành công và 1.000 lệnh. Không chuyển kết quả nghiên cứu thành
bằng chứng nghiệm thu hoặc quyền triển khai.

### 20.3. Hiệu lực

Trên nhánh công việc, ngoại lệ ở trạng thái `PENDING_ACTIVATION`. Chỉ chuyển
sang `ACTIVE_RESEARCH_ONLY` sau kiểm toán tập trung đạt, Owner duyệt riêng
đúng SHA commit, tích hợp fast-forward vào `integration/implementation` và
xác minh ref từ xa trùng commit đó tại thời điểm tích hợp theo PEP-001.
Trước mỗi lần giao việc, kiểm tra bản tích hợp vẫn chứa quyết định này
và ngoại lệ còn hiệu lực. Thiếu căn cứ thì dừng. Tích hợp tài liệu không
tự cấp quyền tạo hoặc chạy job.

### 20.4. Q24-M3-T5-1M · phụ lục có điều kiện cho nghiên cứu Pure PPO

Quyết định bổ sung giới hạn trong M3 của RESEARCH_PY2D_V1. Trên nhánh công việc là PENDING_ACTIVATION. Phải thỏa riêng §20.3 cho SHA bổ sung trước ACTIVE_RESEARCH_ONLY. Hết hiệu lực khi hoàn tất phạm vi, hết hạn được cấp hay bị thu hồi, tùy điều kiện đến trước. Không thay đổi DOCX, mục tiêu hoặc cửa nghiệm thu chính thức.

Thay riêng phần nhiệm vụ, kết thúc, thưởng, phân tầng cảnh Q24 tại §20.2 và DP 2D tr.5–7 bằng GOAL_SETTLING_T5_V1, GOAL_SETTLING_REWARD_V1, C0 mở 65–120 mm và C1–C2. Ngoại lệ duy nhất với độ dài 256 của §20.1 (DOCX §§25–26, G03 §§2.3–2.5, DP tr.8–10) là năm đuôi tại mốc đánh giá dưới đây. Giữ đóng băng trạng thái ảo trong cập nhật. Giữ Q21–23, Q25–26, M1, M2-R1, không mở M3b, C3, Gate 1, B2.3, M4, B3 hay phần cứng.

Áp dụng thiết kế hợp nhất v0.2 §§12–14 (SHA-256 212f339bf1594a7522109331050cda557bb64b5c4c0400794f17dcfcd6b49f9a), đặc tả A0–A7 (SHA-256 ead3654d632b3b37b0d2d09d325a8ca10edaa54aa41d5534fdd85d4640b9aaef) và phụ lục PPO_1M_Ke_hoach_v0.2_2026-12-29.md (SHA-256 aeec3362d9349466f1c915f58e2dcb2e2350b86d7d337bb7ffd298f1728bbe08). Ưu tiên phụ lục ở đúng các khác biệt liệt kê sau. Không dùng lịch kín cũ.

- B gốc thuần trên V 48 lượt. Không Hybrid kể cả đối chứng. Pilot A (M1+T5), B (V1+T5), C (V1+T5 và curriculum) × 271101, 271102. Xác nhận đúng nhánh đạt × 271201–271203. Từng model bắt đầu từ B gốc, tối đa 1.000.000 bước. Tổng tối đa 9.000.000 bước học, 35.181 rollout, 281.268 cập nhật Adam. Chỉ dùng ngân sách theo từng model và pha.
- V 48 cảnh theo A5, sau cập nhật ở 25.000, 100.000, 300.000, 500.000 và 1.000.000 bước. Mỗi đoạn dùng rollout 256, riêng đuôi lần lượt 168, 248, 64, 64, 32 mẫu. Minibatch 64 và phần dư thật, 2 epoch, không đệm, giữ GAE, bootstrap, RNG và trạng thái. V cách ly. Không phải xin lại từng mốc. Tối đa 2.208 lượt mở cộng 400 lượt T200 bên ngoài, 3.129.600 bước đánh giá, 12.129.600 bước tổng.
- Pilot xét mốc 1M theo thứ tự A6. Không qua thì dừng trước xác nhận. C xác nhận phải đủ điều kiện vào C2 muộn nhất tại 500k, đã xong khối C2 trước khi được chọn. Xét mốc chung đạt đủ A6 cả ba seed, xếp giảm theo T5 V1+V2 của seed yếu và tổng T5 toàn V, tăng theo số mất giữ rồi mốc. Khóa seed trung vị V1+V2, hòa lấy ID nhỏ nhất trong nhóm trung vị. Dừng sớm và chẩn đoán đình trệ theo phụ lục §3. Không sửa theo kết quả kín.
- T5 liên tục ít nhất 1 s trong 50 mm, v phẳng ≤0,030 m/s, |ω| ≤0,050 rad/s, health hợp lệ, không va hay dừng cưỡng bức, kiểm giữa tick. Mốc 15 cm chỉ ghi nhận. So số SI binary64 sát biên theo phụ lục §4, không epsilon. Không thay nghĩa số nguyên nguồn hoặc Q23. Giữ 81D/3D, nhịp 100/20/10 ms, đích cục bộ cố định, không GT vào policy, không bộ điều khiển hỗ trợ.
- Sổ bổ sung 1M tối đa 144 giờ tổng (12 chuẩn bị, 120 học và đánh giá kể cả chấm ngoài, 12 kiểm và đóng), RAM nhóm 3 GiB, ghi cộng dồn 48 GiB, đỉnh 8 GiB, giữ dự phòng ngoài nhóm. Chỉ sử dụng theo quyền job, tính gộp mọi phần, không hoàn trả lượt cũ. Tiếp tục từ đúng trạng thái bền chưa tiêu thụ, không lặp khi không rõ trạng thái.
- Xác minh M1, M2-R1, nghiệm thu độc lập R1, P0-01 ở đúng writer/reader, M3, quyền model, A0/A4/A5, bên giữ và đánh giá kín tách khỏi worker. Trước thí nghiệm phải khóa lại miền toàn lịch mới, lịch sử, R3, V, tám cảnh M4 và có biên nhận cam kết. T200 một lần sau khóa model theo A5/A7, không cấp seed hoặc cảnh cho worker. Cổng §20.3 và quyền từng job độc lập. Không chuyển điểm kỹ thuật thành kết quả hành vi.

### 20.5. Q24 · TRAIN-FIRST cho M3 Python 2D

Chỉ bổ sung §20.4 trong RESEARCH_PY2D_V1. PENDING_ACTIVATION đến khi thực hiện riêng đủ §20.3 và PEP-001. Sau đó, chỉ các khác biệt dưới đây ưu tiên hơn §20.4, thiết kế v0.2 §§12–14, 19–20, phiếu điều phối v0.2 §§2,5, A0/A1/A4/A5/A7 và phụ lục 1M §§2,4–6. Giữ các SHA tham chiếu, các điều kiện khác, mọi giới hạn tích lũy kể cả thời gian chờ và quyền theo job. Không chuyển quyền từ job đã đóng.

1. Trước thí nghiệm mở, giữ nghiệm thu M1/M2-R1, quyền M3 và B gốc, phiên bản, kiểm độc lập đúng phần thay đổi có thể làm sai kết quả. Dùng lại bằng chứng đúng mã, cấu hình, đường gọi và môi trường. Kiểm trên đường gọi thật với dữ liệu trơ trước khi học, gồm 81D/3D, Q23 và động học, va chạm, reward, T5 giữa tick, khôi phục, GAE, đuôi, RNG, tách V và ghi đọc checkpoint. Tính coverage A6 từ episode C1 đã kết thúc. Không dùng kết quả trơ để chuyển cấp. Cấm T5 giả hoặc tiếp tục phiên đã bác.
2. Mô hình lỗi của 2D là một tiến trình ghi độc quyền trong máy nghiên cứu tin cậy, có thể bị ngắt, ghi dở hoặc dữ liệu hỏng. Giữ dấu tiêu thụ cục bộ bền trước từng rollout và từng ca đánh giá. Khóa ID lượt, thứ tự và bộ đếm, ghi nguyên tử, fsync tệp và thư mục. Không đòi dịch vụ biên nhận bên ngoài, chống việc cùng tua lại toàn máy hoặc xác thực lại toàn bộ lịch sử trước mỗi cập nhật. Nếu nghi ngờ tua lại, thiếu bằng chứng, tranh ghi, có dấu đã dùng chưa kết thúc hay không chắc vị trí chưa tiêu thụ thì khóa lượt, lưu lỗi, không phát lại, không bù. Không coi SHA-256 cục bộ là bằng chứng chống tua lại đồng thời.
3. Dùng checkpoint chuẩn sau cập nhật, trước V. Lưu model, optimizer, RNG các nguồn, seed, cấu hình và phiên bản, mốc và bộ đếm, lịch và giai đoạn, môi trường, episode, Q23, lịch sử vật lý đủ tính lại T5, quan sát, trạng thái tiếp diễn cần thiết, metrics, log và SHA-256. Kiểm ngữ nghĩa và tính đủ dữ liệu bằng writer/reader thật, kể cả một gói tốt và 22 ca lỗi phù hợp. Nạp cô lập, so tiến trình sạch, chỉ công bố trạng thái khi hợp lệ. Resume đúng biên hoàn tất đã xác minh, đúng lượt và bước kế chưa dùng. Sai thì đánh dấu không hợp lệ và dừng lượt, không lùi checkpoint để học lại. Giữ bằng chứng bắt buộc. Đo và dự toán bảo thủ theo khối trước ghi, chừa đủ chi phí đóng, kiểm lại sau rollout đầu và ở mỗi mốc. Không đòi diễn tập đủ chín lượt trước học.
4. Trước lượt mở đầu tiên, khóa công khai có thời điểm và SHA-256 cho mã sinh, miền tối đa của mọi đường train, V, lịch sử kể cả R3, quy tắc loại giao A5 và quy trình kín, gồm cách sinh, phân tầng, loại trừ, lựa chọn và chấm. Kiểm tách train/V với nhau và lịch sử như A5. Khóa trước cả quy tắc chọn tám cảnh M4 độc lập với kết quả. Không chờ B/C, tám cảnh cụ thể hay biên nhận nội dung T200 để học và chấm V. Không thay mẫu theo kết quả. Đầu ra tới đây chỉ là nghiên cứu mở.
5. Có thể hoãn đăng ký tám cảnh và cam kết nội dung T200 đến sau khi khóa model bằng V. Chốt tám cảnh trước sinh T200 theo quy tắc đã khóa, kiểm không giao train/V và lịch sử. Bên giữ ngoài quyền worker, không được xem kết quả hoặc model để chọn cảnh, kiểm khóa công khai, loại cả tám cảnh và mọi miền A5. Bảo toàn cam kết hợp lệ đã có nếu bao phủ đủ, không sinh lại. Nếu chưa sinh, bên giữ độc lập sinh đúng một lần theo giao thức đã khóa, công bố biên nhận trước khi nhận model và trước khi chấm. Giữ toàn bộ cơ chế cách ly, kiểm giao và nghiệm thu A5/A7 khác. Thiếu bằng chứng, rò rỉ hoặc sai cam kết thì khóa chấm kín và M4.3B, không chọn lại hoặc học bù. Không tuyên bố đã cam kết nội dung trước train khi chỉ khóa giao thức.
6. Dùng bằng chứng M2-R1 hợp lệ cho smoke lịch sử. Xác minh đường học mới bằng hai rollout 256 đầu tiên của pilot đầu tiên theo lịch thật, tính trong 25.000 bước và trần 1M của chính lượt đó. Kiểm loss, gradient, cập nhật trọng số, optimizer, checkpoint và mở lại sạch trước đi tiếp. Không phát sinh lượt, đánh giá, reset hay lặp bước để smoke. Giữ đối chứng B thuần, ma trận, seed, reward, curriculum, T5, năm mốc, A6, dừng sớm, quyết định chọn trên V và kiểm toán cuối. Không đổi điều kiện an toàn hay cấp quyền Gazebo, ROS, HIL, phần cứng hoặc triển khai.

## 21. LITE-3D-EVAL v1.0 · Ngoại lệ L2 cho RESEARCH_GZ3D_LITE_V1

### 21.1. Phạm vi và hiệu lực

Owner ngày 29/12/2026 chọn LITE thay đường nghiên cứu SIMPLE-3D-EVAL. Ràng buộc đặc tả LITE-3D-EVAL_v1.0_Thiet_ke_Tu_audit_Prompt.md §§1–8, SHA-256 4c4d91bcb193067807597dc9c1cb5452c1b0435fa6409b3832a18d37db47cd13. PENDING_ACTIVATION cho đến khi kiểm toán độc lập tập trung đạt, Owner duyệt riêng đúng SHA commit, tích hợp fast-forward vào integration/implementation và xác minh ref từ xa theo PEP-001 như §20.3. Sau đó chỉ ACTIVE_RESEARCH_ONLY cho đúng profile, gói và thời hạn được cấp, hết hiệu lực khi hoàn tất, hết hạn hay bị thu hồi, tùy điều kiện đến trước. Kiểm lại hiệu lực trước mỗi lần giao việc. Duyệt ngoại lệ không cấp quyền job, build, model, ngân sách hoặc runtime.

Chỉ trong Gazebo Harmonic local cô lập trên laptop, cho nghiên cứu mở trước B2.3, Gate 1 và B3. Chỉ thay phần tương ứng của DOCX §§2–5, 9–18, 20–21, 24, 27–28, 31–38, 41.1, 42, 47, 49–51 và đường chính thức tại §19 theo các mục dưới đây. Giữ nguyên DOCX, các profile chính thức, B2.3 và lịch sử D1, W1, STOP, cùng toàn bộ điều kiện an toàn và Gate chính thức. Không đổi §20, M3, Q23, Q24, A5/A7 hoặc quy tắc chọn model trên V. Không mở M4, HIL, deploy, robot thật, huấn luyện 3D, Hybrid, AMCL hoặc Nav2.

### 21.2. Phần thay thế cục bộ

- Giữ ownership. Mã nghiên cứu riêng trong mecanum_nav_rl, overlay SDF/world trong ROBOT_URDF_final_description. Build riêng ngoài production. Chỉ tái dùng nguồn đã kiểm và được phép. Không biến bản vá RAM thành canonical. Policy Python, adapter sensor/oracle Python và child Gazebo Sim 8 C++ riêng qua pipe có độ dài. Kiểm cô lập thực, allowlist plugin và chủ ghi. Cấm DDS, ROS graph, ros_gz, /cmd_vel production, UART, thiết bị và đường mạng robot.
- TestFixture/Server chạy từng bước. Đúng một nguồn ra lệnh khớp bốn bánh tại PreUpdate theo động học Mecanum sau một Q23. Kiểm kết quả thực tại PostUpdate. Không dùng backend phân tán, VelocityControl thân, ép pose/twist, writer cạnh tranh hoặc điều khiển hỗ trợ. Thay receipt/ACK phân tán bằng bản ghi local-issued đúng lệnh đã chuyển thành đích bánh tại tick xác minh, tách target và phản hồi đo. Thay Safety production và STOP 0,92 m của §19 riêng tại đây bằng giới hạn Q23, burst hữu hạn, giám sát lỗi và kết thúc cục bộ. Không giả receipt hay bằng chứng dừng.
- Dùng simulation time thay W1 wall-clock của B2.3. Mỗi 100 ms, Q23 tại 0/20/40/60/80 ms, 10 mẫu hậu vật lý cách nhau 10 ms, bước con chỉ khi chia nguyên và chứng minh được lịch. Kiểm iteration, dt, pause, epoch, scan 10 Hz với capture stamp và noisy odometry đúng cutoff. Không thêm bước để chờ scan. Không có action hợp lệ thì không tiến bước với lệnh cũ. Không đổi stamp, dùng lại dữ liệu cũ hoặc biến unknown thành free. Tách timeout monotonic đã khóa theo gói.
- Giữ nghĩa M3, 81D float32 little-endian gồm 72 sector, 3 goal, 3 measured twist và 3 local-issued cuối ở 80 ms, reset zero. Action 3 float32 theo thứ tự [vx, vy, wz] chuẩn hóa trong [-1,1]. Bác sai kiểu, shape, giá trị không hữu hạn hoặc ngoài miền. Giải mã riêng sang SI theo frame và scale M3, x tiến, y trái, yaw trái dương. LOCAL_TASK_GOAL cố định một lần trong odom. Chỉ dùng noisy odometry N0 cho policy. Ground Truth giới hạn trong emulator và oracle/evaluator tách biệt, không đưa vào policy, không can thiệp action. Kiểm 81 chỉ số, vector SYNC, thời gian, contact, reset và ca âm trên đường dùng thật.
- Mỗi episode dùng child và epoch mới, zero và warmup có kiểm chứng. Ghi contact robot–vật cản từng tick, tách mặt đỡ. Va chạm kết thúc trước xét thành công. Thiếu coverage, lỗi sensor, treo hoặc mất cách ly thì chặn bước, dừng an toàn phần cục bộ, ghi INFRA_ABORT, không diễn giải thiếu thông điệp thành không va chạm. Không nhận cleanup làm dừng đo được hoặc tự phanh. T5 giữ liên tục ít nhất 1 s trong 50 mm, tốc độ phẳng ≤0,030 m/s, |ω| ≤0,050 rad/s, health hợp lệ, đủ bằng chứng giữa tick, không va chạm hay cưỡng bức. 15 cm chỉ là số đo phụ.

### 21.3. Cổng riêng

Kiểm offline, build riêng, kiểm độc lập và rà hash trước runtime. Giữ AGENTS §7.3, gói và lệnh chính xác, giới hạn, guard capacity 1, Owner duyệt đúng phiên. Cấm phát lại phiên đã tiêu thụ. Chạy ca lệnh mẫu trước. Chỉ sau khi đạt mới thử checkpoint nguyên trạng COMPLETE được bàn giao chỉ đọc có phê duyệt, ưu tiên 25k. Cùng phiên chỉ khi đã ghim từ đầu, nếu không phải cấp phiên riêng. Bốn cảnh DEV_ONLY đăng ký trước, ghi lịch sử A5, tách khỏi V, M4, T200 và final_test. Không dùng điểm 3D để chọn hoặc sửa model M3.

Kiểm tâm, trục, dấu, hình học, contact và đáp ứng bánh. Khi còn lệch 222,18/190 mm chỉ được kiểm kết nối có ghi giới hạn. Không chỉnh riêng một tham số để nhận tương đương. Thiếu bằng chứng vật lý thì không nhận đạt động lực học. Tách PASS_CONNECTIVITY, EXPLORATORY_BEHAVIOR và FORMAL_VALIDATION. Mức cuối cần quyền và tiêu chí riêng. Không ghi công Gate chính thức, không đóng B2.3, không xác nhận HIL, SIM_TO_REAL_PASS hoặc REAL_READY.

### 22. LITE-PPO-TRAIN · DEV_ONLY

Nhánh nghiên cứu mở riêng của RESEARCH_PY2D_V1 theo §§20.1–20.3. PENDING_ACTIVATION đến khi kiểm độc lập đúng phần đổi đạt, Owner duyệt riêng SHA commit, tích hợp fast-forward và xác minh ref từ xa theo §20.3. Sau đó ACTIVE_RESEARCH_ONLY cho một lượt có job riêng. Không gia hạn tiền kiểm M3. Không mở lại job, thay trạng thái hoặc xóa bất kỳ finding, lượt, seed, bằng chứng hoặc điều kiện nghiệm thu M3 nào.

Chỉ với DEV_ONLY, thay các yêu cầu tương ứng về ma trận, thời gian chuẩn bị, giao dịch, kiểm trước học, lịch sử và chọn model tại §§20.4–20.5, A0–A7 và phụ lục 1M bằng các giới hạn dưới đây. Giữ mọi ràng buộc kỹ thuật còn lại của M1, M2-R1, nhánh C theo §20.4 và các SHA thiết kế tại đó. Q23, Mecanum, cảm biến, noisy odometry, LOCAL_TASK_GOAL, 81D/3D, 100/20/10 ms, PPO, GOAL_SETTLING_REWARD_V1, C0–C2 và T5 liên tục 50 mm trong 1 s giữ nguyên. Không Hybrid, hỗ trợ phanh, GT trong observation, tính công dừng cưỡng bức hoặc kết thúc thành công ở 15 cm.

1. Chỉ một model C từ B.zip gốc theo A1 với quyền đọc riêng, Adam mới. Seed DEV train 29122601, đánh giá 29122602, luồng RNG riêng. Khóa trước học bằng manifest có thời điểm và SHA-256 cho phiên bản, cấu hình, seed, bộ sinh, lịch, quy tắc loại giao và 48 ca đánh giá DEV mới độc lập theo phân tầng 16+16+16 của A5. Tách train và đánh giá theo ID và hình học, ghi toàn bộ lịch sử mới để loại trừ về sau. Không dùng V chính thức, M4, tập kín hoặc kết quả cũ để chọn ca. A5 lịch sử kể cả PPO-05 chưa giải quyết, không chặn riêng DEV. Không khẳng định độc lập với toàn bộ lịch sử. Không dùng cho benchmark, chọn model M3, chấm kín hoặc nghiệm thu chính thức.
2. Tái dùng kiểm chứng đúng phiên bản và đường gọi. Cho phép tự sửa và kiểm ngoại tuyến trong job riêng trước học, dùng oracle độc lập kiểm phần thay đổi thiết yếu về đầu vào, động học, Q23, tiếp xúc, reward/T5, PPO, GAE và checkpoint. Kiểm độc lập kết quả sau chạy trước công nhận, không cần duyệt từng sửa offline. Không nối writer, .meter hoặc sổ giao dịch M3 vào DEV. P0-01 của M3 giữ mở. Một writer, một thư mục mới, khóa lượt và bộ đếm bền, log gọn, checkpoint nguyên tử gồm model, optimizer, RNG, cấu hình, seed, trạng thái tiếp diễn, steps, metrics và SHA-256. Nạp lại qua tiến trình sạch. Thiếu, hỏng, dở hoặc không rõ bước đã tiêu thì khóa lượt, không tự chạy bù.
3. Smoke thật 512 bước đầu gồm hai rollout 256. Chỉ tiếp tục nếu gradient, loss, cập nhật trọng số và nạp lại đúng. Mốc cuối 25.000 tính cả smoke, 97 × 256 + 168, tối đa 98 rollout và 782 cập nhật Adam. Không đệm, không reset tại mốc. Đánh giá xác định sau cập nhật 25k một lần trên 48 ca DEV đã khóa, tối đa 1.200 bước/ca, tổng 57.600. Không ép chuyển cấp trước lịch. Không yêu cầu hội tụ. Bàn giao bản sao bất biến COMPLETE đã kiểm đủ kèm chuẩn hóa và hash cho LITE-3D-EVAL, tách trạng thái đánh giá. Chưa cấp 100k trở lên. Không cấp quyền chạy Gazebo, B2.3, ROS, AMCL, Nav2, HIL hoặc robot.
4. Sổ DEV riêng, tối đa 6 giờ cộng dồn kể cả thủ tục, kiểm và đóng trong trần 144 giờ hiện hữu. Tính chi phí vật lý cả cũ lẫn mới, không cấp lại. RAM nhóm 3 GiB, đỉnh dữ liệu 8 GiB, ghi tích lũy 48 GiB kể cả M3 và dự phòng ngoài nhóm giữ nguyên. Đo trực tiếp trước, trong và sau, chừa đủ để đóng, dừng sạch trước khi vượt trần. Dừng học và đánh giá trước 21:39:22 ngày 03/01/2027 giờ Việt Nam, đóng trước 09:39:22 ngày 04/01/2027. Hết quyền khi hoàn tất lượt, hết hạn, hết ngân sách hoặc bị thu hồi.

#### 22.1. LPT-100K-PROPOSAL · tiếp diễn DEV_ONLY từ CP25000

**Hiệu lực.** PENDING_ACTIVATION, `runtime_eligible=false`. Chỉ sau kiểm độc lập đạt đúng commit, Owner duyệt riêng chính SHA đó trước fast-forward, tích hợp riêng vào `integration/implementation` và xác minh ref từ xa trùng SHA theo §20.3 mới chuyển sang ACTIVE_RESEARCH_ONLY. Kiểm lại hiệu lực trước giao việc. Cần job học riêng được Owner duyệt đúng cặp Bridge với quyền đọc nguồn và hạn mức cụ thể. Đề xuất, tích hợp và quyền 25k đã tiêu đều không cấp quyền chạy.

**Phạm vi.** Chỉ bổ sung một đoạn tiếp diễn và một lần dùng lại bộ DEV ở 100k cho đúng model C của §22. Thay riêng giới hạn dừng tại 25k và yêu cầu bộ mới cho lần đánh giá này ở §22 điểm 1 và 3. Giữ nguyên mọi điều kiện còn lại, kể cả §§20.1–20.5 trong phạm vi §22, DOCX, §21, M1/M2-R1, Q23, Mecanum đủ vy, cảm biến, noisy odometry, LOCAL_TASK_GOAL trong odom, policy 81D/3D, 100/20/10 ms, siêu tham số PPO, GOAL_SETTLING_REWARD_V1, curriculum và GOAL_SETTLING_T5_V1. Không GT vào policy, Hybrid, trợ phanh, dừng cưỡng bức hay thành công ở 15 cm. Không thay trạng thái M3, P0-01, A5, PPO-05 hoặc PRECHECK-EXT-01.

**Nguồn bất biến.** Dùng đúng OUT `/home/hazan/codex-artifacts/PPO/LPT-TRAIN-25K/318af27658c28689da28da4660ba9000/` theo cặp báo cáo trong Ledger LPT-100K-PROPOSAL. Kiểm SHA-256, kích thước, liên kết manifest và COMPLETE trước nạp và khi đóng. Không ghi đè, sửa hoặc xóa bất kỳ phần nào của nguồn, CP25000, PPO và LITE. LITE chỉ để đối chiếu nguồn gốc, không dùng để tiếp tục học.

| Tệp tương đối với OUT | SHA-256 |
|---|---|
| `manifest.json` | `9d1122773522ee8cfa1a9c76debb4289c790fddd78e3bb31c4d744605257dcd4` |
| `SEAL.json` | `8dbdd0eca9e32a4a3ae3b429e4c60811710d0ed6c090a1ac3a73f9af4d3d6fc6` |
| `LOCK/manifest.json` | `8ce92eee389941b94533de8e4c09d0a21cc30000e635b2fc600a720492ed9111` |
| `LOCK/config.json` | `65a796a199e7c1e8cf3af00d7209c6da6e6373a44f12628de387442cd9b55539` |
| `CP25000/manifest.json` | `42657f669eb62ab529a40cd9f580d8b836c7bd5b482d9f16b2efe5cd6e747202` |
| `CP25000/state.json` | `faa442ec14401073e4b2bbf7bacb5cd5435a1ebe74505fc795f1596dc5636c82` |
| `CP25000/weights.pt` | `1aee01c45c7edd19600a40315d38734974ce30e90fa4f6df64281110571ae844` |
| `CP25000/adam.pt` | `2d02c7c7f6687b118ed546ecf8afdb6af997a5dd94ab1c9d5caeeb9e2af76ac5` |
| `LITE/manifest.json` | `b2681953a2ed0bba9aeeffa7f351024b7eb291f6e3d708d05626bb708fc43194` |
| `LITE/actor.f32le` | `7fe817fcdf570d66c3910cf09dd8420249d988ab9a69b5cfe73b2679e7d57484` |

**Tiếp diễn và điểm dừng**

1. Nạp CP25000 COMPLETE trong tiến trình sạch. Đối chiếu đủ model, Adam (782 cập nhật), RNG kể cả lấy mẫu action, env, noisy odometry, Q23, observation, episode đang dở, bộ đếm, scheduler và curriculum tại C0. Giữ seed học 29122601 và luồng RNG liên tục. Không gieo lại, nạp B, khởi tạo lại Adam, reset tại biên, coi episode dở là kết thúc, ép chuyển cấp hoặc lặp smoke hay 25k.
2. Bắt đầu bước 25.001, thêm đúng 75.000 bước nếu không gặp điều kiện dừng. Sau 292 rollout × 256 là đuôi thật 248, tổng 293 rollout mới. Minibatch 64, dư thật 56 ở đuôi, 2 epoch, giữ GAE và bootstrap, không đệm, không tích phân khi cập nhật. Tối đa 2.344 cập nhật Adam mới, 3.126 cộng dồn. Dừng học sau cập nhật mốc 100.000 tổng. Không cấp mốc 300k hay 1M.

**Kiểm trước học và ghi bền**

- Trong job sau, khóa authority, job, input, pin nguồn, phiên bản, cấu hình, seed, lịch, danh sách cảnh, mã thực nạp, đường gọi và kiểm thử bằng manifest có thời điểm và SHA-256. Chỉ tự sửa ngoại tuyến và kiểm lại phần thiết yếu của ứng viên mới trong phạm vi này trước học. Khóa lại bản cuối đã kiểm. Không sửa nguồn cũ hay thay thuật toán.
- Cô lập khởi tạo Linear của checker bằng `torch.random.fork_rng(devices=[])` trên CPU, kiểm toàn snapshot và RNG trước/sau. Kiểm riêng import `boundary` của đường đánh giá trong đúng tiến trình cách ly. Kiểm cả `MARKS`, `ENDS`, bộ đếm, đuôi, nạp lại và xuất ở biên trên đường gọi thật bằng RAM/fixture trơ trước học. Đối chiếu bằng oracle độc lập theo §22 điểm 2, gồm tính liên tục của trạng thái, Q23, tiếp xúc, reward, T5, GAE và Adam. Không sinh transition thật ngoài hạn mức, kể cả để kiểm.
- Một writer trong thư mục mới. Khóa lượt, ghi bền dấu tiêu thụ trước từng rollout và từng ca, log gọn đủ thứ tự, bộ đếm, lỗi, chi phí và provenance. Checkpoint nguyên tử ở biên rollout theo §22 điểm 2, đồng bộ tệp và thư mục, kiểm hash, COMPLETE và nạp lại sạch. Thiếu, hỏng, dở, tranh ghi hoặc không rõ đã tiêu tới đâu thì khóa lượt, giữ bằng chứng, không thử lại hay chạy bù. Không thêm hệ thống giao dịch. Kiểm độc lập kết quả trước công nhận.

**Đánh giá công khai tại 100k**

- Sau cập nhật cuối, chỉ một lần đánh giá DEV xác định trên đúng 48 cảnh trong `LOCK/config.json` của 25k, giữ thứ tự, ID, phân tầng 16+16+16, hình học, seed 29122602 và luồng đánh giá riêng. Tối đa 1.200 bước/ca và 57.600 bước mới. Đây là bộ validation công khai dùng lại để theo dõi giữa hai checkpoint. Không phải holdout mới, không khẳng định độc lập lịch sử. Giữ kiểm loại giao với train và ghi lịch sử để loại trừ về sau. Không lặp đánh giá 25k, đổi hoặc chọn cảnh theo kết quả, chỉnh thưởng, tiêu chí hay quy tắc chọn checkpoint. Không chọn model M3, không mở M4, V, T200 hoặc final_test.
- T5 liên tục ít nhất 1 s trong 50 mm, tốc độ phẳng ≤ 0,030 m/s, |ω| ≤ 0,050 rad/s, health hợp lệ, không va chạm hay dừng cưỡng bức. Giữ phép so và kiểm giữa tick theo §20.4. Lưu gọn theo ca tổng hợp vật lý từng 10 ms kèm trace nội cung hoặc chứng cứ đủ để bên độc lập tái tính khoảng thỏa liên tục, cực trị và thời điểm, vào vùng, mất giữ, vượt đích theo tiêu chí gốc, health và tiếp xúc. Chỉ lưu dữ liệu cần cho kiểm chứng, không tạo rollout hoặc bản sao thừa.
- Báo cùng chỉ tiêu 25k theo nhóm và tổng, gồm số thử, hợp lệ, invalid, T5 hình học và tự dừng trên cả hai mẫu số, vào 15/5 cm, thời gian giữ, mất giữ, vượt đích, health, va chạm, ngoài miền, kẹt, hết giờ, p50/p95 khoảng cách cuối và return. Chẩn đoán vận tốc tịnh tiến và quay khi gần nhất, trong 5 cm và cuối ca, tỷ lệ đồng thời đạt hai ngưỡng và chuỗi liên tục. Báo reward từng 5.000 bước học, số cập nhật, thời gian và bước/s. Không suy hội tụ. Chỉ xuất actor COMPLETE mới kèm chuẩn hóa, provenance và pin mới khi đạt kiểm kỹ thuật, không đòi T5 đạt ngay. Dùng với LITE cần quyền riêng theo §21. Không cấp quyền Gazebo, ROS, Nav2, HIL hoặc robot.

**Sổ chung.** Giữ §22 điểm 4, 6 giờ DEV trong 144 giờ, không cấp lại. Tính trọn 30 phút audit từ 23:17:06 ngày 29/12/2026 dù Bridge đóng lúc 23:27:05 giờ Việt Nam. Đã tính bảo thủ 2 giờ 25 phút 29 giây, còn tối đa 3 giờ 34 phút 31 giây trước chi phí khác. Trừ tiếp 3 phút lượt đề xuất trước, còn tối đa 3 giờ 31 phút 31 giây trước R1 và chi phí chưa đo. R1 tối đa 22 phút trong dự trù 25 phút gồm lượt trước. Trừ thực dùng, chờ, thủ tục, kiểm và đóng, không hoàn dự trù thiếu căn cứ. Ghi còn tối đa 40.468.189.184 B trước các khoản chưa tính. RAM theo §23 khi có hiệu lực. Giữ đỉnh dữ liệu 8 GiB, ghi gộp 48 GiB và dự phòng ngoài nhóm. Đo trước, trong và sau, chừa đủ kiểm độc lập và đóng. Dừng trước khi chạm trần hoặc hết quyền. Dừng học và đánh giá trước 21:39:22 ngày 03/01/2027, đóng trước 09:39:22 ngày 04/01/2027 giờ Việt Nam.

## 23. Tài nguyên động cho ba lane nghiên cứu

PENDING_ACTIVATION theo §20.3 cùng §22.1. Chỉ áp dụng cho job mới sau kiểm độc lập đạt, Owner duyệt riêng đúng SHA, fast-forward và xác minh ref từ xa. Kiểm lại hiệu lực và quyền riêng trước mỗi job. Không sửa approval, không áp dụng hồi tố hay đổi giới hạn của job đã khóa hoặc đang chạy.

Theo quyết định Owner ngày 30/12/2026, mục này ưu tiên thay riêng trần RAM cố định theo job hoặc lane và ngưỡng RAM khả dụng cố định trong các quy định trước đây, chỉ trong ba phạm vi sau.

1. PPO, LITE-PPO-TRAIN DEV_ONLY theo §22 điểm 4 và §22.1, kể cả phần RAM kế thừa từ §20.4.
2. LITE, LITE-3D-EVAL nghiên cứu theo §21, chỉ phần RAM đỉnh và tài nguyên bộ nhớ của worker trong đặc tả v1.0 dẫn tại §21.1. Giữ nguyên các cổng §21.1–§21.3.
3. S2R, chỉ SIMPLE-SYNC-V1 offline và việc kiểm toán hoặc dọn đĩa được Owner cấp riêng.

Không đặt lại trần RAM hoặc ngưỡng MemAvailable cố định tùy ý. Trước, trong và sau job, theo dõi MemAvailable, tổng sử dụng và giới hạn cgroup khi có, RSS và HWM từng job, swap-in/out, PSI CPU, bộ nhớ và I/O, sự kiện OOM, dung lượng đĩa và inode. RSS hoặc HWM riêng lẻ chỉ là bằng chứng, không đủ để dừng. Trước thao tác tiếp theo, ước lượng đỉnh bộ nhớ tăng thêm cùng tải đồng thời, chừa dự phòng hệ thống, Bridge, đóng sạch và lane ưu tiên. Không tính swap là RAM khả dụng, không thử gây OOM.

Phân bổ trước cho PPO, tiếp đến LITE, cuối cùng S2R và dọn đĩa. Khi chịu áp lực, giảm luồng build, chia nhỏ lô thao tác, dùng I/O ưu tiên idle, hoãn việc nặng và chờ phục hồi trong hạn. Không đổi minibatch học. Nếu có nguy cơ OOM thực, thiếu dung lượng, không đủ thời gian đóng, mất toàn vẹn hoặc không bảo đảm an toàn, ngừng nhận việc mới và dừng sạch phần việc của mình. Chỉ lưu checkpoint ở biên hợp lệ nếu được phép và còn đủ dự phòng. Không kill hoặc làm gián đoạn job hợp lệ khác.

Giữ mọi hạn thời gian, ghi tích lũy, đỉnh và dung lượng lưu, lượt đã tiêu, đánh giá, tiêu chí kỹ thuật, Q23, Safety, timestamp, firmware, quyền và phạm vi runtime. Không áp dụng cho B2.3 hoặc M3 chính thức, robot, HIL, các Gate hay production. Không cấp quyền chạy hay ngân sách mới.

#### 22.2. PPO-REWARD-V2-AB · so sánh DEV_ONLY từ CP100000

**Hiệu lực.** PENDING_ACTIVATION, `runtime_eligible=false`. Chỉ ACTIVE_RESEARCH_ONLY sau kiểm độc lập tập trung đạt, Owner duyệt riêng đúng SHA commit trước tích hợp, fast-forward riêng vào `integration/implementation` và xác minh ref từ xa trùng SHA theo §20.3. Kiểm lại quyền trước khi giao việc. Cần Owner duyệt riêng đúng cặp ID và SHA-256 Bridge của job học, quyền đọc nguồn, sổ đã đối chiếu và phân bổ cụ thể. Đề xuất này không cấp lượt, tiền kiểm tương tác, tài nguyên hay quyền tích hợp.

**Phạm vi.** Chỉ một job Python 2D nghiên cứu, A rồi B. Kế thừa §§22–22.1 và §23 ngoài các thay thế cục bộ dưới đây. Không mở lại 25k, 100k, M3, 300k hay 1M. Giữ P0-01, A5/PPO-05, PRECHECK-EXT-01, LITE và S2R nguyên trạng. Không B.zip, Hybrid, T200, tập kín, final_test, ROS, Gazebo, HIL hay robot. Không cấp quyền dùng A/B cho LITE. Chấm dứt khi tiêu xong lượt, mất điều kiện, bị thu hồi, hết hạn hoặc hết ngân sách, tùy điều kiện đến trước.

Áp dụng phần thiết kế “Pure PPO Reward V2 · A/B từ CP100000” đến hết brief PREP trong Ledger, UTF-8 SHA-256 `8c27be53d75329a5e9f97957a4202b7733218f9739be9d56bdc30d27f1fcc945`. OUT bất biến `/home/hazan/codex-artifacts/PPO/LPT-TRAIN-100K/af75ae2e2feafb339d4dac9ce557929f/`. Kiểm SHA-256, kích thước, manifest và COMPLETE trước nạp và khi đóng. Bảo toàn toàn bộ nguồn.

| Tệp tương đối | SHA-256 |
|---|---|
| `CP100000/manifest.json` | `6dd2a57ebf6eaad87ed6fe27958b9569d8923f9d7e8594d6be40c07382b4e48c` |
| `CP100000/state.json` | `792b04057ea17fff873b2bc09e70119fc866ac54cd05236f39a608777a59e9f7` |
| `LOCK/manifest.json` | `6ba1aaff335e142aa3487456c649cc567a293531cc9536b2c3110d3454dab2c1` |
| `RESULT/manifest.json` | `98787bfb2f643b6e8d3293ee9c8f20401457f403d9637dfab08736d1207ec0ce` |
| `SEAL.json` | `e5ae31511cf7ef306ef8bf826e328434c5a942e9d6cf6441f8a4af17f01edcd8` |
| `manifest.json` | `140ff9227279f1b13ddc3761600878e3aee671ceca4256b798648f380334752f` |

**So sánh.** Cả hai dùng đường C của CP100000. Giữ Tanh 64×64, Gaussian, 81D/3D, scale `[0.25, 0.20, 0.80]` SI, Mecanum, Q23, cảm biến, noisy odom, 100/20/10 ms, contact, stuck, horizon và luật curriculum. Không GT vào policy, trợ phanh, ép zero hay điều khiển bằng reward. Mỗi nhánh sao y bit actor và log_std của cha. Khởi tạo critic mới đúng một lần với RNG tách seed 30122611 rồi sao y cho cả hai. Dừng nếu có tham số chung không bảo toàn actor. Adam mới cùng nhóm, LR 3e-5 và cấu hình cha. Không mang moments, value, GAE, return hay episode dở. Cùng bản sao curriculum C0 và lịch, cùng episode mới, seed học 30122601, giữ RNG, phân tách train–DEV và theo dõi theo cấp và chỉ số episode. Khóa hash cấu hình, tensor, nhóm Adam và dự đoán trơ trước bước đầu.

**Thưởng.** A giữ V1 đúng thứ tự số học. B chỉ thay base khi chưa terminated, kể cả horizon. D (m), v phẳng (m/s), w tuyệt đối (rad/s) lấy cuối khoảng như V1, H là giây giữ liên tục T5 chặn tại 1 và mất điều kiện thì về 0. C, S, Phi, thứ tự và phép kiểm giữ giữa tick theo V1. Với sat chặn vào [0,1],

```text
g = sat((.20-D)/.15)
Ev = sat((v-.03)/.22)
Ew = sat((w-.05)/.75)
L0 = .01 + .01*D/(D+.10) + .02*C + .05*S
base_B = -L0 - g*(.040*Ev+.080*Ew) + .005*H_next
Phi = 3*(exp(-D/1.50)-1) + .50*H
reward = base + .995*Phi_next - Phi_prev
```

Giữ +15 khi T5 tự dừng liên tục 1 s trong 50 mm, v ≤ 0,03 và w ≤ 0,05, health hợp lệ, không va hay dừng cưỡng bức. Va ưu tiên đầu, va/ngoài miền/kẹt nhận −15. Terminal thật có Phi_next bằng 0. Timeout giữ Phi_next thật và bootstrap đúng một lần. Lỗi hạ tầng không sinh mẫu. Không chỉnh thưởng hay đổi runner giữa hai nhánh.

**Lượt và kiểm.** Khóa nguồn, mã, pin, lịch và kiểm trơ đúng caller như §22.1. Mỗi nhánh tối đa 50.000 bước mới (195 × 256 + 80), tổng tối đa 100.000 mới. Hai epoch, batch 64, dư thật 16, giữ GAE, KL và entropy, tối đa 1.564 cập nhật Adam mỗi nhánh. Hai rollout đầu (512 bước) nằm trong hạn mức, chỉ tiếp tục khi kiểm reward, cập nhật thật và nạp sạch đạt. Một writer, dấu tiêu thụ bền trước từng rollout và ca, checkpoint nguyên tử tại biên, kiểm hash và nạp sạch. Giữ bằng chứng và ghi INCOMPLETE nếu lỗi sau tiêu thụ. Không bù, không lặp, chỉ phục hồi trạng thái bền chưa tiêu theo quyền gốc khi xác định duy nhất bước tiếp theo.

Khóa cả hai CP cuối trước DEV. Mỗi nhánh chấm xác định duy nhất một lần đúng 48 cảnh cũ theo LOCK, thứ tự 16+16+16, seed 29122602, RNG và trạng thái tách biệt. Tối đa 1.200 bước/ca, 57.600/nhánh, 115.200 bước DEV mới gộp. Báo đủ vết 10 ms, chỉ tiêu §22.1, bảng cặp, chia nhóm, thành phần thưởng train, chi phí và độ bất định. Không dùng DEV chỉnh hệ số, chọn CP giữa chừng hay so trị thưởng hai hàm để xếp hạng. Chỉ đề xuất thử tiếp khi hơn ít nhất 5 T5 ròng theo cặp, vào 50 mm ít nhất 46/48, va tối đa 1 ca và không hơn bên kia quá 1, mọi ca hợp lệ và quy đúng health/forced. Giữ T5 chính thức, nêu giới hạn một seed và DEV dùng lại. Nếu không nhánh nào đạt, chỉ đề xuất một biến thử kế tiếp. Không tự cấp thêm lượt.

**Sổ.** Giữ 6 giờ DEV trong 144 giờ, 8 GiB đỉnh, 48 GiB ghi gộp, RAM động §23, tính cả chờ, kiểm, tích hợp và đóng. Không tự hoàn dự trù. Đề xuất trần job sau 75 phút và 2 GiB ghi gộp hai nhánh, cần cấp riêng và đủ dự phòng kiểm độc lập. Thiếu số dư thì dừng trước bước đầu. Dừng học và DEV trước 21:39:22 ngày 03/01/2027, đóng trước 09:39:22 ngày 04/01/2027 giờ Việt Nam.

### 23.1. TRAIN-FIRST · ngân sách thời gian nghiên cứu linh hoạt

**Hiệu lực.** PENDING_ACTIVATION theo §20.3. Theo quyết định Owner ngày 30/12/2026 giờ Việt Nam, sau kích hoạt riêng theo §20.3, bỏ trần thời gian hành chính của các job mới thuộc ba luồng nghiên cứu đang điều phối: PPO DEV_ONLY (§§22–22.2), LITE-3D-EVAL (§21) và SIMPLE-SYNC-V1 offline (§23). Phạm vi gồm chuẩn bị, triển khai, kiểm thử được phép, học/đánh giá đã được cấp riêng, kiểm độc lập, chờ và đóng. Không yêu cầu tăng ngân sách giờ, không dừng hoặc xin duyệt lại chỉ vì hết một hạn giờ hành chính.

**Ưu tiên tại nơi xung đột.** Trong đúng ba phạm vi trên, thay riêng các trần giờ/phút hành chính và ngày hết hạn tính theo ngân sách của §§21–23 hoặc đặc tả được dẫn, bao gồm 6 giờ DEV trong 144 giờ, trần đề xuất 75 phút A/B, 240 phút LITE và mốc kết thúc theo lịch tại §22. Không giới hạn tổng giờ hành chính cho ba phạm vi này. Ghi giờ thực dùng, chờ và tài nguyên để truy xuất, không cấp lại hoặc xóa lịch sử. Không sửa các job đã khóa hoặc đang chạy. Giới hạn thời gian kỹ thuật của episode, snapshot/cutoff, watchdog, Safety, runtime session, supervisor/teardown và mọi cổng an toàn giữ nguyên. Nếu Bridge/host có timeout kỹ thuật, đóng sạch và chỉ xét tiếp trạng thái chưa tiêu bằng quyền riêng hiện hành; không replay. Không áp dụng cho M3 chính thức, B2.3 chính thức, production, HIL hay phần cứng.

**Giữ nguyên mọi ràng buộc khác.** Mỗi job vẫn cần Owner duyệt đúng ID và digest Bridge; không mở rộng số model, seed, lượt học hoặc đánh giá, lượt đã tiêu, quyền model, quyền ghi Git, scope hay tiêu chí. Giữ §22.2 A/B đúng một job, 50.000 bước mới mỗi nhánh, đúng 48 ca DEV mỗi nhánh và các giới hạn checkpoint, 81D/3D, reward và T5. Giữ 8 GiB đỉnh, 48 GiB ghi gộp cho PPO, mức ghi cụ thể đã duyệt cho từng job, mọi giới hạn dữ liệu LITE/S2R, §23 RAM động và ưu tiên PPO. Không tự tăng quyền Gazebo, robot, T200, HIL, AMCL/Nav2. L3/L4 vẫn phải qua §21.3 và phê duyệt riêng. Tự kiểm, sửa và kiểm lại đến khi hoàn thành trong phạm vi, hoặc dừng sạch khi thiếu quyền, dữ liệu, tài nguyên, an toàn, toàn vẹn hay bằng chứng học đình trệ; không dùng điều khoản này để lặp lượt đã tiêu hoặc thay tiêu chí. RUNTIME_NOT_APPROVED.

### 23.2. PPO AUTONOMOUS TRAINING & IMPROVEMENT · DEV_ONLY

**Hiệu lực và phạm vi sau A/B.** Theo chỉ thị Owner 30/12/2026, sau khi job A/B theo §22.2 kết thúc hợp lệ và kết quả được đối soát tập trung, cho phép một chiến dịch Python 2D tự cải thiện. Chỉ PENDING_ACTIVATION đến khi §20.3 đạt và Owner duyệt riêng SHA commit, quyền FF, ID/digest job nghiên cứu và ngân sách số bước/ghi. Không phát lại A/B đã tiêu, không sửa mã hay tiêu chí giữa hai arm A/B. Kế thừa §23, §23.1; không trần giờ hành chính, giữ quyền runtime riêng. Các lineage cha được khóa COMPLETE, manifest, evidence và SHA-256 trước nạp; không mở B.zip hay T200.

**Ngân sách khi Owner cấp riêng.** Tối đa 1.000.000 bước học mới cộng dồn cho toàn chiến dịch sau A/B, tính cả bước đã tiêu của ứng viên bị lỗi và smoke; không lineage model nào vượt 1.000.000 bước kể cả checkpoint cha. Không giới hạn cứng số vòng sửa lỗi. Mỗi vòng thử nghiệm chính thường 25k–50k, tự tiếp tục 100k, 300k, 500k hoặc 1M khi xu hướng và số dư hợp lệ; thử ngắn không phải đạt T5. Dùng một worker, một writer; không tạo job mới cho từng vòng, không replay bước/ca đã tiêu, không cấp lại ngân sách. 8 GiB đỉnh và 48 GiB ghi gộp PPO vẫn hiệu lực, trừ chi phí thực tế đã tiêu; ghi rõ số dư khả dụng trước train, ưu tiên compact metrics/trace cần thiết, không xóa evidence đang giữ. Thời gian, tốc độ, RAM, swap, PSI, disk và inode theo §23. Nếu hết số dư, đóng và báo, không tự tăng quyền.

**Vòng nghiên cứu.** Chọn parent theo T5, vào 50 mm, giữ ổn định, vị trí cuối, yaw/vận tốc, va/vượt/dao động/kẹt/timeout; không xếp hạng theo tổng reward khác công thức. Nếu V2 tốt rõ, giữ V2 và tăng độ khó hoặc train tiếp. Nếu không, chọn ứng viên có bằng chứng tốt nhất rồi ưu tiên curriculum; không tự mặc định V2. Mỗi thí nghiệm chỉ thay một biến chính (một cấu hình curriculum, một reward, hoặc một tham số học/exploration có lý do; giữ cấu hình khác, ghi seed và baseline, hash code/config trước học). Cùng objective: tiếp tục trạng thái bền hợp lệ. Đổi objective: giữ actor đã khóa, phân tích và khởi tạo critic/optimizer phù hợp; đối chứng cùng phân bố khởi tạo nếu so hai phương án. Kiểm trơ caller, reward/T5/contact/timeout/bootstrap, checkpoint và seed trước bước đầu; smoke nằm trong ngân sách. Chỉ sửa lỗi Q23/limiter nếu sai hợp đồng, không đổi luật hoặc giới hạn điều khiển đã khóa. Không thêm Hybrid/ép zero/trợ phanh/GT policy, không thay 81D/3D, SI, Mecanum, 100/20/10 ms, scale, Safety và T5 (50 mm, v≤.03, |wz|≤.05, liên tục 1s, health hợp lệ, không va và không dừng cưỡng bức).

**Curriculum dừng.** Khi có bằng chứng cần cải thiện, bắt đầu bằng bài giữ dừng trong 50 mm; sau đó xuất phát gần để giảm tốc; xa hơn để tiếp cận; rồi vật cản. Initial pose/yaw/twist/issued/limiter phải vật lý khả thi, không tạo episode đã thành công, H bắt đầu 0, không thay action bằng 0. Đa dạng hóa điều kiện và giữ một phần bài cấp cũ; dùng metric T5, collision, near-goal speed theo cấp để lên/lùi cấp. Khóa phân bố/seed từng vòng trước train, tự điều chỉnh tỷ lệ cấp trong phạm vi curriculum thử, ghi lịch thực. Không đổi nhiều biến cùng lúc để giải thích kết quả.

**Đánh giá.** Khóa checkpoint mỗi mốc trước đánh giá; dùng 48 cảnh DEV công khai đã dùng để đối chiếu lịch sử và bộ DEV sinh trước có seed/cảnh tách khỏi train khi cần đánh giá cặp mới. Tối đa 48 ca mỗi lần đánh giá, ≤1.200 bước/ca, một lần/candidate/panel; nếu panel mới, có thể đánh giá incumbent một lần theo cùng panel để đối chiếu, không đánh giá lại kết quả đã hợp lệ. Ghi chi phí eval riêng, không dùng dữ liệu eval cập nhật PPO. Đánh dấu DEV đã dùng để chọn/chỉnh là nghiên cứu thích nghi, không tuyên benchmark độc lập. Giữ lại raw/compact trace đủ tái tính T5 ở 10ms, collision/contact, health/forced, final distance, overshoot và số lần mất giữ; thống kê theo nhóm. Không mở hoặc tạo lộ tập kín, không công nhận REAL_READY. Khi có ứng viên đạt yêu cầu, Workspace kiểm toán độc lập toàn diện, giữ nguyên cổng nghiệm thu hành vi đã phê duyệt, tiếp tục phase LITE chỉ quyền riêng.

**Autonomy và dừng.** Tự phân tích → sửa → test tập trung → train → chấm → chọn tiếp. Không lập audit/change-control mới cho từng sửa nhỏ trong phạm vi này. Dừng khi đạt mục tiêu, hết ngân sách tài nguyên/lượt đã khóa, bằng chứng định lượng đình trệ sau các thử nghiệm có căn cứ, mất toàn vẹn, thiếu quyền/dữ liệu bắt buộc hoặc rủi ro an toàn. Nếu bị chặn phần độc lập tiếp tục. Báo cáo metrics thật, CP/manifest, steps, lý do lựa chọn và next action. RUNTIME_NOT_APPROVED. Không AMCL/Nav2, Gazebo, HIL, robot, firmware, SSH, approval.yaml hoặc thay canonical source.

### 23.3. DYNAMIC RESOURCE MANAGEMENT & TRAIN-FIRST · ba luồng nghiên cứu

**Hiệu lực và ưu tiên.** Theo chỉ thị Owner ngày 30/12/2026, chỉ PENDING_ACTIVATION đến khi kiểm tập trung phần đổi đạt, Owner duyệt đúng SHA commit/quyền FF, tích hợp fast-forward và Workspace xác minh ref theo §20.3. Sau kích hoạt, mục này ưu tiên tại mọi xung đột với các hạn mức hành chính trong §§20.4–20.5 (chỉ phần được kế thừa vào DEV), 21–23.2, PEP, sổ/đặc tả nghiên cứu và prompt cũ đối với *job mới* trong PPO RESEARCH_PY2D_V1 DEV_ONLY sau A/B, LITE-3D-EVAL nghiên cứu và SIMPLE-SYNC-V1 offline, kể cả kiểm/dọn dữ liệu được cấp. Không sửa quyền của job đang chạy, không hồi tố kết quả, không mở lại M3/B2.3 chính thức hay production. Không tự cấp job: exact Bridge ID/digest, scope, quyền Git và quyền runtime vẫn bắt buộc. Một lần FF chính tài liệu này có thể được Owner cấp riêng theo tình trạng tài nguyên thực, không bị chặn bởi trần hành chính đang được thay; không train trước activation và job train riêng.

**Bỏ hạn mức hành chính.** Bỏ 48 GiB ghi cộng dồn (bao gồm mọi cận ghi toàn thiết bị), 8 GiB đỉnh, trần retained/scratch/artifact và RAM/CPU cố định theo job/lane, trần giờ/phút/ngày hành chính, 1M bước/model hoặc lineage và 1M bước cộng dồn, giới hạn số thử nghiệm nghiên cứu/sửa lỗi, quy trình phân bổ/dự trù/hoàn trả/đối soát ngân sách. Không được tái đặt các trần đó dưới tên admission, reserve, allocation, credit hoặc điều kiện số dư; không cần giải phóng dự trù M08 để học tiếp. Số ghi/RAM/giờ/steps đã đo có thể dùng để dự báo tải, không phải điều kiện quota. Mốc 25k–50k, 100k, 300k, 500k, 1M là mốc nghiên cứu linh hoạt, không phải trần. Giữ số bước/ca/seed/metrics đã thực hiện và lịch sử failure; không reset/regrant hoặc phát lại lượt A/B, M01–M08, ca đánh giá đã hoàn tất, job/phiên đã tiêu. Tách thử nghiệm mới có giả thuyết/seed/config/lineage rõ ràng khỏi replay. Mọi giới hạn episode, panel đánh giá đã khóa, curriculum vật lý, protocol, cutoff, watchdog, an toàn, thời gian kỹ thuật và capacity-one runtime giữ nguyên; không dùng điều khoản tài nguyên để bỏ guard hoặc tăng quyền model/robot.

**Quản lý thực tế liên tục.** Trước/trong/sau build, train, eval và đóng, đọc MemAvailable, cgroup giới hạn/sự kiện OOM, swap-in/out, CPU/IO/memory PSI, CPU load, dung lượng trống/inode đúng filesystem, tốc độ ghi và peak footprint thực, tiến trình/lane đang chạy. Ước lượng phần dung lượng và RAM cần để hoàn tất thao tác kế tiếp, checkpoint nguyên tử (cả bản tạm + bản bền), evidence và đóng sạch cùng tải song song; dự phòng hệ thống và Bridge theo số đo/dự báo cập nhật, không quota cố định hoặc sổ giữ chỗ. Nếu nguy cơ thực: giảm build/worker threads hoặc ưu tiên CPU/IO cho công việc của mình, chia lô, giảm log dư thừa, chờ ổn định; nếu không thể bảo đảm an toàn/tính toàn vẹn thì dừng sạch tại biên hợp lệ, không ghi đè checkpoint COMPLETE. Ưu tiên PPO > LITE > S2R/dọn dẹp, không kill, pause cưỡng bức hay sửa quyền/cgroup của job khác. Giữ timeout phát hiện treo và host/Bridge thực sự bắt buộc; không cấu hình lại supervisor hay coi timeout là tổng giờ nghiên cứu. Tận dụng một writer, ghi metric/trace compact đủ kiểm lại T5, checkpoint có hash và fsync/atomic publication hợp lệ. Không bỏ test hồi phục dữ liệu.

**Vòng thực nghiệm.** Kế thừa §23.2 trừ các quota nêu trên: dùng lại A/B, M01–M08 đã hoàn tất, chọn checkpoint COMPLETE dựa trên T5/tiếp cận/va chạm, đọc trace cần thiết; tiếp tục từ parent có provenance, không lặp thử nghiệm đã tiêu. Chủ động tiến hành các thử nghiệm mới 25k–50k hoặc dài hơn khi có giả thuyết/căn cứ, train–eval–sửa trong cùng job phạm vi lớn; mỗi vòng một thay đổi chính, ghi seed/parent/config/reward/critic/optimizer, đánh giá DEV ghép cặp, khóa riêng train/DEV. Nếu objective đổi, xử lý critic/optimizer có căn cứ và so sánh công bằng. Nếu hướng cũ đình trệ, tìm nguyên nhân và thử hướng khác có căn cứ, không train mù quáng; kết thúc khi mục tiêu đạt, không có hướng cải thiện có bằng chứng, nguy cơ thực, hoặc quyết định vượt quyền. Không yêu cầu audit/change-control riêng mỗi thay đổi nhỏ; kiểm tập trung và audit ứng viên cuối/phase chuyển theo §23.2. Chỉ sửa runner/cổng tài nguyên ứng viên cần thiết; không phá quy trình checkpoint, seed, đếm bước, no-replay hoặc tiêu chí. Giữ Pure PPO, 81D/3D SI, Mecanum, Q23, 100/20/10 ms, T5 50 mm, v≤0,03 m/s, |wz|≤0,05 rad/s liên tục ≥1 giây, health hợp lệ, không va chạm/ép dừng, không Hybrid/GT policy/T200/final-test; kết quả DEV thích nghi không phải benchmark độc lập.

**Dữ liệu.** Trong job exact đã được duyệt quyền dọn theo mục này, cho phép không backup đối với cache/build trung gian, bản dư thừa hoặc dữ liệu thiết kế đã nghỉ hưu thực sự không còn dependency/giá trị nghiên cứu, sau xác minh đường dẫn thật, owner, symlink/hardlink, file đang mở, tham chiếu active/pending/recovery, manifest và khả năng tái lập hoặc chứng minh không cần tái lập riêng mục đó. Chỉ xóa exact leaf/đường dẫn đã xác minh, không wildcard, không theo link, không xóa thư mục cha ngoài scope; kiểm lại ngay trước xóa, lưu danh sách exact/hash/provenance/lý do và dung lượng thực trước/sau. Giữ checkpoint gốc/tốt nhất/cần phục hồi, model/code/config/seed, raw/compact evidence đủ tính metrics, báo cáo, manifest, source, job history, Bridge/Codex, Git object/ref/index/worktree, hồ sơ an toàn/firmware và evidence robot thật, dữ liệu PPO/LITE/SYNC đang cần; không sửa sealed evidence/manifest hoặc làm mất khả năng kiểm chứng. Giữ UNKNOWN, không xóa chỉ vì job đã done hoặc source đã push. Ngoại lệ dọn này không cho phép xóa artifact được bảo vệ trong AGENTS, không xóa/di chuyển ngoài phạm vi job, không thay đổi quyền runtime. Dọn khi có lợi thực tế, không bắt buộc để train, không làm gián đoạn lane khác.

**Điều phối.** Ba lane độc lập, năng lực được cấp theo scope lớn và exact digest mỗi lane; PPO tự cải thiện DEV trước, LITE hoàn thiện sensor/contact/adapter offline, S2R hoàn thiện binding/time/offline. Không ép chờ nhau. Giữ §21.3, AGENTS §7.3, Q3 đã tiêu và từng phiên SENSOR_ONLY/checkpoint/runtime cần gói, lệnh, hash, capacity-one guard và duyệt riêng; không chuyển kỹ thuật offline thành PASS live. Giữ AMCL/Nav2 hoãn (architecture không đổi), không SSH, UART, Pi, firmware, HIL, robot thật, motor, approval.yaml hoặc REAL_READY/SIM_TO_REAL_PASS. Scope mới không tự mở quyền dữ liệu vật lý, canonical implementation hoặc runtime. Báo cáo steps thực, metric T5/collision/approach, CP, tài nguyên thực, blocker và bước tiếp theo; RUNTIME_NOT_APPROVED.

## 24. PRESENTATION_SIM_V1 · đề xuất riêng cho trình diễn trên laptop B23

**PENDING_ACTIVATION.** Chỉ áp dụng cho bản trình diễn tách khỏi nghiên cứu, production và mọi Gate. Không sửa DOCX, §20–23, nghĩa RESEARCH_GZ3D_LITE_V1, lịch sử job hay kết quả kiểm chứng. Việc thêm mục này không cấp quyền chạy.

**Kích hoạt.** Theo §20.3 và PEP-001, cần kiểm toán độc lập tập trung đạt trên đúng hai commit (kể cả đường từ chối, pin, thu hồi, cô lập, giới hạn, đóng phiên), Owner duyệt riêng đúng SHA sửa đổi, SHA ứng viên, digest kiểm toán và quyền FF trước khi tích hợp. Mốc gốc lịch sử `ae21f11463385c5619e96c79707b8e59be13841a`. Chỉ FF quản trị từ HEAD canonical thực tế đã xác minh ở origin chính thức khi HEAD là tổ tiên của đích đã duyệt. Đề xuất riêng `project-finalization/pf03-r6-r2-authority-20270102` thay thế đề xuất R1 chưa kích hoạt. Nếu §23.4 hoặc sửa đổi khác được tích hợp trước, không FF hai nhánh anh em. Cần ứng viên quản trị nối tiếp mới giữ nguyên mục này, kiểm diff, tổ tiên, nguồn, kiểm toán và duyệt lại đúng SHA trước FF. Không rebase, merge, ghi đè hoặc tự hợp nhất. Ghim đồng thời SHA mã, SHA đề xuất gốc R2 và SHA đích tích hợp được phê duyệt, cùng hai digest văn bản ACR và toàn văn mục này trùng byte. Khi kích hoạt và trước cấp lượt phải đối chiếu chính xác cả ba ref từ xa, bao gồm `integration/implementation`. Thay đổi ref thì khóa đến khi kiểm toán và duyệt mới. Cùng quyết định phải cấp rõ quyền sử dụng model, thời hạn, laptop, UID, đường dẫn, từng lệnh trong danh sách được duyệt và những phiên SIM cục bộ lặp lại thuộc phạm vi này. Workspace xác nhận các điều kiện và quản trị viên cấp biên nhận cục bộ chỉ đọc do root sở hữu, ràng buộc các pin, quyết định, audit, host và thời hạn. Thiếu bất kỳ điều kiện nào thì khóa. Không tự cấp biên nhận. Không tích hợp nhánh mã bằng quyết định FF tài liệu.

**Phạm vi đóng.** Chỉ `project-finalization/pf03-r6-r2-host-20270102` tại `407b7487f4766dde24f139ad79f3f85e24a7cb77`, digest tập nguồn `5afb4be2a63a5af9838877af8ac2fc39ff329a86c3f0d08c9bc8f115e75288a4` theo demo/permission.py, SHA-256 của demo/presentation.sha256 là `391e706afea3599a06da390affce6b3aedcd2bd58c3337e9ce39d52a25ad3295`. Chỉ `./scripts/live_2d.sh` (BASIC) và `./scripts/live_3d.sh` (Gazebo Harmonic LITE lịch sử) tại desktop B23, UID 1000. Chỉ fk00, fk16, fk44 tương ứng seed 671200000, 671200016, 671200044, giữ nguyên world, reset và bias đã ghim. Chỉ đọc tailFK CP1792 lineage 396272, manifest SHA-256 `2204f7b7be65ff0290d5f0c8f3dec166aa112f9150da01c51ab6e3699fe9ffa2`, weights SHA-256 `83da6c479049c1ea11b12337c3f78ffb7ee05d0cae4c40c237381f33066db970`. Giữ 81D, action 3D, Q23, 100/20/10 ms, T5 50 mm và điều kiện giữ gốc. GT chỉ cho mô phỏng, chấm và hiển thị. Cho phép riêng ROS 2 Jazzy, ros_gz, Direct360, VelocityControl thân cùng MecanumDrive trong backend lịch sử 3D và gz-gui chỉ quan sát. Không nhận tương đương động lực học bánh.

**Quyền một lượt.** Chỉ khi đã kích hoạt như trên, thay yêu cầu Owner duyệt từng phiên của AGENTS §7.3 và §23.3 bằng quyết định có thời hạn nêu trên riêng cho thao tác Bắt đầu của Owner. Không cần job Bridge cho thao tác cục bộ này. Giữ quyền riêng cho mọi job Bridge và mọi phiên khác. Mỗi lần Bắt đầu kiểm lại trước khi phát, một guard mới tiêu đúng một lần cho đúng một episode, một phiên duy nhất giữa hai môi trường. Không tái sử dụng, kể cả sau reset, timeout hay lỗi. Khóa khi sai nguồn, ref, thiếu phụ thuộc, mất cô lập, sai dữ liệu, lỗi GUI hoặc hết quyền. Lỗi hạ tầng giữ vết, dừng và kiểm nguyên nhân trước khi xem xét lượt mới. Dừng bước khi tạm dừng, chỉ dọn các tiến trình riêng. Giữ giới hạn episode gốc và timeout kỹ thuật 1.800 s mỗi scope.

**Cô lập và thu hồi.** Chỉ loopback trong namespace mạng, PID, IPC riêng, partition Gazebo và domain ROS riêng, không chuyển tiếp, không thiết bị robot, USB, UART, SSH, Pi hoặc đồ thị production. Chỉ GZ nội bộ nhận lệnh thân, tuyệt đối không phát ROS /cmd_vel. Không train, AMCL, Nav2, Hybrid, firmware, HIL, deploy hay robot thật. Dữ liệu DEMO_NEW riêng, không chấm lại FINAL48. POWERED_MOTION_BLOCKED. Thu hồi bằng vô hiệu hóa biên nhận quản trị hoặc khóa ngay qua dấu REVOKED tại `/var/lib/mecanum-presentation/stop/REVOKED`. Thu hồi khi đang chạy phải chặn phiên mới và kết thúc phiên hiện có. Quyền tự hết khi hết hạn hoặc lệch pin. Không cho phép phục hồi quyền bằng replay, guard cũ hay sửa cơ sở dữ liệu.

**Bản cài R2.** Chỉ ảnh SquashFS tại `/opt/pf03-r2/root` với gốc lệnh `app`. Chỉ đọc từ vật mang bất biến được quản trị viên xác minh, ro,nosuid,nodev, root:root, thư mục 0555, tệp 0444 hoặc 0555, không liên kết, mount lồng, xattr, ACL hay capability. Không bind site người dùng hoặc hệ thống host vào ảnh. Chỉ xét cài tối thiểu BASIC với danh sách đích chính xác [2d] và duy nhất `./scripts/live_2d.sh`. Kiểm tập `basic.sha256` SHA-256 `227a0087e94024e7e7ba25c47fcb6edda024233cd303f67b2997a80792739d4e` và tập host tối thiểu `host-min.sha256` SHA-256 `b2684e5516ecf9ff4670a62825ee73468a8036b342b0b5caa71f153ae6c04930` từ job B23 `5c80d1a18c7d0061546b056f510f4c89`. Không yêu cầu Xvfb, ROS hoặc Gazebo cho BASIC. Phải ghim bổ sung toàn ảnh sau cài, host thực tế, đường import, dlopen và plugin, mode, nguồn và quyết định. Hai danh sách tối thiểu chưa đủ cấp quyền. Cấm tự thay Torch, model hoặc bổ sung phụ thuộc chưa duyệt.

**Đích 3D.** Chỉ sau kiểm toán và duyệt riêng bản cài bao phủ cả hai đích [2d,3d] cùng hai lệnh nêu trên. Ngoài mọi pin BASIC còn phải giữ tập quan sát R1 `observed.sha256` SHA-256 `ef9c401b97a4c3b04c6a7b5766aac501b8cd758346641c3849642725f78fd360`, `demo/inputs.json` SHA-256 `f83f65d75c463bf72b58d84a794ad51fec7615dd26050750b3c1a887ef117657`, 17 đầu vào mỗi cảnh và đóng đủ Jazzy, Gazebo, Xvfb riêng, plugin và native. Thiếu một điều kiện thì không được cấp quyền 3D.

**Phiên và cấp lượt.** Issuer UID riêng không đặc quyền. Client không đáng tin cậy, chỉ nhận yêu cầu theo SO_PEERCRED, SO_PEERPIDFD, thông tin từng gói và đúng scope logind đồ họa local đang hoạt động, không khóa, seat0, UID 1000. Không dùng argv, exe hay maps làm bằng chứng danh tính. Dịch vụ tự chọn lệnh bất biến và preset theo danh sách đã duyệt, kiểm pin và thu hồi, kênh riêng kế thừa tới worker cô lập, sổ bền tiêu trước bước đầu. Phải chứng minh chuỗi dương trơ trên bản cài với hai UID trước kích hoạt. Xác thực phiên không chứng minh thao tác con người. Owner phải duyệt rõ rủi ro tiến trình cùng phiên có thể yêu cầu lượt trong thời hạn, nếu không thì giữ khóa. Chỉ Owner được thao tác Bắt đầu. Mất phiên, mất giao diện, mất nhịp hoặc thu hồi phải dừng có giới hạn. Chỉ mở lại capacity khi có chứng cứ scope trống và ACK khớp kết quả, hoặc đã rà soát riêng lỗi có chứng cứ scope trống. Không suy diễn ACK thành người dùng đã nhìn thấy kết quả.

**Hiển thị.** Chỉ Xvfb riêng trong sandbox cho gz-gui, không đưa socket, quyền X11 hay IPC desktop của host vào worker. Cửa sổ xem chỉ nhận điểm ảnh cố định, không chuyển tiếp sự kiện nhập. Tách mốc policy khỏi sự kiện cuối, giữ tiếp xúc và thời gian thực đo trong SIM. BASIC chỉ báo T5 gốc, LITE chỉ báo đạt T5 và kết quả giữ thêm 3 giây sau khi đối chiếu đủ bằng chứng, kể cả sweep segment/join và ECM. Yêu cầu xác minh phiên desktop, khóa Stop/Reset, ACK digest kết quả và bằng chứng scope trống. Không suy diễn từ kiểm trơ sang phiên thật.
