#define _GNU_SOURCE
#define Py_BUILD_CORE
#include <Python.h>
#include <internal/pycore_interp.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <fcntl.h>
#include <errno.h>
#ifndef SLOTS
#define SLOTS 4
#endif
#ifndef CAPACITY
#define CAPACITY 8192
#endif
#ifndef MUTEX_CAPACITY
#define MUTEX_CAPACITY 32768
#endif

/* Không I/O hay cấp phát trong wrapper; chỉ thread worker đã đăng ký. */
struct record {
    uint64_t start_ns, end_ns, cpu_start_ns, cpu_end_ns, caller, cond;
    int32_t tid, result, kind;
    _Atomic int32_t ready;
};
struct slot {
    int32_t tid;
    _Atomic uint32_t count, dropped, registered;
    struct record rows[CAPACITY];
};
struct header {
    uint32_t magic, version, inflight, unregistered, metadata_errors;
    uint32_t incomplete, slots, capacity;
    uint64_t start_ns, end_ns, deadline_ns;
};
struct mutex_record {
    uint64_t timestamp_ns, caller, last_holder, actor_id, cpu_before_ns, cpu_after_ns;
    int32_t tid, operation, locked;
    _Atomic int32_t ready;
};
struct mutex_header {
    uint32_t magic, version, capacity, count, dropped, incomplete;
};
static struct slot slots[SLOTS];
static struct mutex_record mutex_rows[MUTEX_CAPACITY];
static _Atomic unsigned mutex_count, mutex_dropped;
static _Atomic uint64_t next_actor_id;
static _Atomic uint64_t mutex_gate;
#define MUTEX_GATE_CLOSED (UINT64_C(1) << 63)
static _Atomic unsigned next_slot, unregistered, inflight, metadata_errors;
static _Atomic int armed, configured, started;
static _Atomic uint64_t window_start_ns, window_end_ns, window_deadline_ns;
static pthread_cond_t *gil_cond, *switch_cond;
static pthread_mutex_t *gil_mutex;
static struct _gil_runtime_state *gil_state;
static int (*real_lock)(pthread_mutex_t *);
static int (*real_unlock)(pthread_mutex_t *);
extern int __pthread_mutex_lock(pthread_mutex_t *);
extern int __pthread_mutex_unlock(pthread_mutex_t *);
static int (*real_timed)(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
static int (*real_wait)(pthread_cond_t *, pthread_mutex_t *);
static __thread int slot_index = -1, inside, cached_tid;
static __thread uint64_t cached_actor_id;

static uint64_t ns(clockid_t clock_id)
{
    struct timespec value;
    if (clock_gettime(clock_id, &value)) {
        atomic_fetch_add(&metadata_errors, 1);
        return 0;
    }
    return (uint64_t)value.tv_sec * 1000000000ULL + value.tv_nsec;
}

__attribute__((constructor)) static void init(void)
{
    real_timed = dlsym(RTLD_NEXT, "pthread_cond_timedwait");
    real_wait = dlsym(RTLD_NEXT, "pthread_cond_wait");
    real_lock = dlsym(RTLD_NEXT, "pthread_mutex_lock");
    real_unlock = dlsym(RTLD_NEXT, "pthread_mutex_unlock");
}

/* Gọi qua PyDLL khi caller đang giữ GIL; không hỗ trợ re-arm. */
int b23_probe_configure(void)
{
    PyInterpreterState *interp = PyInterpreterState_Get();
    if (!interp || !interp->ceval.gil || !real_timed || !real_wait || !real_lock || !real_unlock)
        return -1;
    int expected = 0;
    if (!atomic_compare_exchange_strong(&configured, &expected, 1))
        return -1;
    gil_cond = &interp->ceval.gil->cond;
    switch_cond = &interp->ceval.gil->switch_cond;
    gil_state = interp->ceval.gil;
    gil_mutex = &gil_state->mutex;
    atomic_store_explicit(&configured, 2, memory_order_release);
    return 0;
}

int b23_probe_enable_thread(void)
{
    if (atomic_load_explicit(&configured, memory_order_acquire) != 2 || slot_index != -1)
        return -1;
    unsigned index = atomic_fetch_add(&next_slot, 1);
    if (index >= SLOTS) {
        slot_index = -2;
        atomic_fetch_add(&unregistered, 1);
        return -1;
    }
    slot_index = (int)index;
    slots[index].tid = (int32_t)syscall(SYS_gettid);
    atomic_store_explicit(&slots[index].registered, 1, memory_order_release);
    return 0;
}
unsigned b23_probe_unregistered(void) { return atomic_load(&unregistered); }
uintptr_t b23_probe_gil_cond(void) { return (uintptr_t)gil_cond; }
uintptr_t b23_probe_switch_cond(void) { return (uintptr_t)switch_cond; }
int b23_probe_start(void)
{
    int expected = 0;
    if (atomic_load_explicit(&configured, memory_order_acquire) != 2 ||
        !atomic_compare_exchange_strong(&started, &expected, 1))
        return -1;
    uint64_t start = ns(CLOCK_MONOTONIC);
    if (!start)
        return -1;
    atomic_store(&window_start_ns, start);
    atomic_store(&window_deadline_ns, start + 3000000000ULL);
    atomic_store_explicit(&armed, 1, memory_order_release);
    return 0;
}
void b23_probe_disarm(void)
{
    uint64_t now = ns(CLOCK_MONOTONIC);
    uint64_t deadline = atomic_load(&window_deadline_ns);
    if (deadline && (!now || now > deadline))
        now = deadline;
    uint64_t expected = 0;
    atomic_compare_exchange_strong(&window_end_ns, &expected, now);
    atomic_store_explicit(&armed, 0, memory_order_release);
    atomic_fetch_or_explicit(&mutex_gate, MUTEX_GATE_CLOSED, memory_order_acq_rel);
}

static struct record *begin(pthread_cond_t *cond, void *caller)
{
    if (slot_index < 0 || inside || !atomic_load_explicit(&armed, memory_order_acquire))
        return NULL;
    if (cond != gil_cond && cond != switch_cond)
        return NULL;
    uint64_t now = ns(CLOCK_MONOTONIC);
    uint64_t deadline = atomic_load(&window_deadline_ns);
    if (!now || now >= deadline) {
        if (now >= deadline) {
            uint64_t expected = 0;
            atomic_compare_exchange_strong(&window_end_ns, &expected, deadline);
            atomic_store_explicit(&armed, 0, memory_order_release);
        }
        return NULL;
    }
    atomic_fetch_add(&inflight, 1);
    if (!atomic_load_explicit(&armed, memory_order_acquire)) {
        atomic_fetch_sub(&inflight, 1);
        return NULL;
    }
    inside = 1;
    struct slot *slot = &slots[slot_index];
    unsigned index = atomic_load(&slot->count);
    if (index >= CAPACITY) {
        atomic_fetch_add(&slot->dropped, 1);
        inside = 0;
        atomic_fetch_sub(&inflight, 1);
        return NULL;
    }
    struct record *row = &slot->rows[index];
    atomic_store_explicit(&slot->count, index + 1, memory_order_release);
    row->tid = slot->tid;
    row->caller = (uintptr_t)caller;
    row->cond = (uintptr_t)cond;
    row->kind = cond == gil_cond ? 1 : 2;
    row->start_ns = now;
    row->cpu_start_ns = ns(CLOCK_THREAD_CPUTIME_ID);
    inside = 0;
    return row;
}

static void end(struct record *row, int result)
{
    if (row) {
        row->end_ns = ns(CLOCK_MONOTONIC);
        row->cpu_end_ns = ns(CLOCK_THREAD_CPUTIME_ID);
        row->result = result;
        atomic_store_explicit(&row->ready, 1, memory_order_release);
        atomic_fetch_sub(&inflight, 1);
    }
}

/* Chỉ đọc trạng thái khi caller đang giữ đúng mutex GIL; không I/O trong nhánh nóng. */
static void record_mutex(pthread_mutex_t *mutex, int operation, void *caller)
{
    if (inside || !atomic_load_explicit(&armed, memory_order_acquire) || mutex != gil_mutex)
        return;
    inside = 1;
    uint64_t gate = atomic_load_explicit(&mutex_gate, memory_order_acquire);
    do {
        if (gate & MUTEX_GATE_CLOSED) {
            inside = 0;
            return;
        }
    } while (!atomic_compare_exchange_weak_explicit(&mutex_gate, &gate, gate + 1,
                 memory_order_acq_rel, memory_order_acquire));
    atomic_fetch_add(&inflight, 1);
    uint64_t cpu_before = ns(CLOCK_THREAD_CPUTIME_ID);
    uint64_t now = ns(CLOCK_MONOTONIC);
    uint64_t cpu_after = ns(CLOCK_THREAD_CPUTIME_ID);
    if (atomic_load_explicit(&armed, memory_order_acquire) && now &&
            now < atomic_load(&window_deadline_ns)) {
        unsigned index = atomic_fetch_add(&mutex_count, 1);
        if (index >= MUTEX_CAPACITY) {
            atomic_fetch_add(&mutex_dropped, 1);
        } else {
            struct mutex_record *row = &mutex_rows[index];
            if (!cached_tid)
                cached_tid = (int)syscall(SYS_gettid);
            if (!cached_actor_id)
                cached_actor_id = atomic_fetch_add(&next_actor_id, 1) + 1;
            row->timestamp_ns = now;
            row->cpu_before_ns = cpu_before;
            row->cpu_after_ns = cpu_after;
            row->caller = (uintptr_t)caller;
            row->last_holder = _Py_atomic_load_relaxed(&gil_state->last_holder);
            row->locked = _Py_atomic_load_relaxed(&gil_state->locked);
            row->tid = cached_tid;
            row->actor_id = cached_actor_id;
            row->operation = operation;
            atomic_store_explicit(&row->ready, 1, memory_order_release);
        }
    }
    atomic_fetch_sub(&inflight, 1);
    atomic_fetch_sub_explicit(&mutex_gate, 1, memory_order_release);
    inside = 0;
}

int pthread_mutex_lock(pthread_mutex_t *mutex)
{
    if (!real_lock)
        return __pthread_mutex_lock(mutex);
    int result = real_lock(mutex);
    int saved = errno;
    if (!result)
        record_mutex(mutex, 1, __builtin_return_address(0));
    errno = saved;
    return result;
}

int pthread_mutex_unlock(pthread_mutex_t *mutex)
{
    if (!real_unlock)
        return __pthread_mutex_unlock(mutex);
    int saved = errno;
    record_mutex(mutex, 2, __builtin_return_address(0));
    errno = saved;
    int result = real_unlock(mutex);
    if (result && atomic_load_explicit(&configured, memory_order_acquire) == 2 && mutex == gil_mutex)
        atomic_fetch_add(&metadata_errors, 1);
    return result;
}

int pthread_cond_timedwait(pthread_cond_t *cond, pthread_mutex_t *mutex, const struct timespec *until)
{
    int saved = errno;
    record_mutex(mutex, 3, __builtin_return_address(0));
    struct record *row = begin(cond, __builtin_return_address(0));
    errno = saved;
    int result = real_timed(cond, mutex, until);
    saved = errno;
    end(row, result);
    if (result == 0 || result == ETIMEDOUT)
        record_mutex(mutex, 4, __builtin_return_address(0));
    else if (atomic_load_explicit(&armed, memory_order_acquire) && mutex == gil_mutex)
        atomic_fetch_add(&metadata_errors, 1);
    errno = saved;
    return result;
}
int pthread_cond_wait(pthread_cond_t *cond, pthread_mutex_t *mutex)
{
    int saved = errno;
    record_mutex(mutex, 3, __builtin_return_address(0));
    struct record *row = begin(cond, __builtin_return_address(0));
    errno = saved;
    int result = real_wait(cond, mutex);
    saved = errno;
    end(row, result);
    if (!result)
        record_mutex(mutex, 4, __builtin_return_address(0));
    else if (atomic_load_explicit(&armed, memory_order_acquire) && mutex == gil_mutex)
        atomic_fetch_add(&metadata_errors, 1);
    errno = saved;
    return result;
}

/* Sau disarm: chỉ copy record completed; inflight/incomplete => UNKNOWN. */
int b23_probe_write(const char *path)
{
    if (atomic_load(&armed))
        return -1;
    struct slot *snapshot = calloc(SLOTS, sizeof(*snapshot));
    if (!snapshot)
        return -1;
    struct mutex_record *mutex_snapshot = calloc(MUTEX_CAPACITY, sizeof(*mutex_snapshot));
    if (!mutex_snapshot) {
        free(snapshot);
        return -1;
    }
    struct header header = {0x42323347, 1, atomic_load(&inflight),
        atomic_load(&unregistered), atomic_load(&metadata_errors), 0, SLOTS, CAPACITY,
        atomic_load(&window_start_ns), atomic_load(&window_end_ns), atomic_load(&window_deadline_ns)};
    for (unsigned i = 0; i < SLOTS; i++) {
        int registered = atomic_load_explicit(&slots[i].registered, memory_order_acquire);
        if (!registered)
            continue;
        snapshot[i].tid = slots[i].tid;
        atomic_store(&snapshot[i].registered, 1);
        unsigned count = atomic_load_explicit(&slots[i].count, memory_order_acquire);
        if (count > CAPACITY)
            count = CAPACITY;
        atomic_store(&snapshot[i].count, count);
        atomic_store(&snapshot[i].dropped, atomic_load(&slots[i].dropped));
        for (unsigned j = 0; j < count; j++) {
            struct record *row = &slots[i].rows[j];
            if (atomic_load_explicit(&row->ready, memory_order_acquire))
                memcpy(&snapshot[i].rows[j], row, sizeof(*row));
            else
                header.incomplete++;
        }
    }
    unsigned mcount = atomic_load_explicit(&mutex_count, memory_order_acquire);
    if (mcount > MUTEX_CAPACITY)
        mcount = MUTEX_CAPACITY;
    struct mutex_header mh = {0x42324d58, 1, MUTEX_CAPACITY, mcount,
        atomic_load(&mutex_dropped), 0};
    for (unsigned i = 0; i < mcount; i++) {
        if (atomic_load_explicit(&mutex_rows[i].ready, memory_order_acquire))
            memcpy(&mutex_snapshot[i], &mutex_rows[i], sizeof(*mutex_snapshot));
        else
            mh.incomplete++;
    }
    if (atomic_load_explicit(&mutex_gate, memory_order_acquire) != MUTEX_GATE_CLOSED)
        mh.incomplete++;
    int fd = open(path, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
    if (fd < 0) {
        free(snapshot);
        free(mutex_snapshot);
        return -1;
    }
    const char *parts[4] = {(char *)&header, (char *)snapshot, (char *)&mh, (char *)mutex_snapshot};
    size_t lengths[4] = {sizeof(header), sizeof(*snapshot) * SLOTS,
        sizeof(mh), sizeof(*mutex_snapshot) * MUTEX_CAPACITY};
    int result = 0;
    for (int i = 0; i < 4; i++) {
        const char *p = parts[i];
        size_t left = lengths[i];
        while (left) {
            ssize_t count = write(fd, p, left);
            if (count <= 0) { result = -1; break; }
            p += count;
            left -= (size_t)count;
        }
    }
    if (close(fd))
        result = -1;
    free(snapshot);
    free(mutex_snapshot);
    return result;
}

#ifdef B23_PROBE_TESTING
static int b23_probe_fake_unlock_error(pthread_mutex_t *mutex)
{
    (void)mutex;
    return EPERM;
}
int b23_probe_test_unlock_error(void)
{
    int (*saved_unlock)(pthread_mutex_t *) = real_unlock;
    real_unlock = b23_probe_fake_unlock_error;
    int result = pthread_mutex_unlock(gil_mutex);
    real_unlock = saved_unlock;
    return result;
}
int b23_probe_test_mutex_errno(void)
{
    if (!gil_mutex)
        return -1;
    errno = EDOM;
    if (pthread_mutex_lock(gil_mutex) || errno != EDOM)
        return -1;
    errno = ERANGE;
    if (pthread_mutex_unlock(gil_mutex) || errno != ERANGE)
        return -1;
    return 0;
}
/* Fixture: mô phỏng writer đã vào trước khi disarm, không truy cập mutex thật. */
int b23_probe_test_mutex_enter(void)
{
    uint64_t gate = atomic_load_explicit(&mutex_gate, memory_order_acquire);
    do {
        if (gate & MUTEX_GATE_CLOSED)
            return -1;
    } while (!atomic_compare_exchange_weak_explicit(&mutex_gate, &gate, gate + 1,
                 memory_order_acq_rel, memory_order_acquire));
    return 0;
}
void b23_probe_test_mutex_leave(void)
{
    atomic_fetch_sub_explicit(&mutex_gate, 1, memory_order_release);
}
/* Fixture đơn luồng: kiểm errno nhánh match/không match bằng cond tạm. */
int b23_probe_test_errno(int match)
{
    pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t cond = PTHREAD_COND_INITIALIZER;
    pthread_cond_t *prior = gil_cond;
    struct timespec deadline;
    if (match)
        gil_cond = &cond;
    pthread_mutex_lock(&mutex);
    clock_gettime(CLOCK_REALTIME, &deadline);
    deadline.tv_nsec += 1000000;
    if (deadline.tv_nsec >= 1000000000) {
        deadline.tv_sec++;
        deadline.tv_nsec -= 1000000000;
    }
    errno = EDOM;
    int result = pthread_cond_timedwait(&cond, &mutex, &deadline);
    int saved = errno;
    pthread_mutex_unlock(&mutex);
    pthread_cond_destroy(&cond);
    pthread_mutex_destroy(&mutex);
    gil_cond = prior;
    return result == ETIMEDOUT && saved == EDOM ? 0 : -1;
}
unsigned b23_probe_test_inflight(void) { return atomic_load(&inflight); }
unsigned b23_probe_test_dropped(void)
{
    return slot_index >= 0 ? atomic_load(&slots[slot_index].dropped) : 0;
}
void b23_probe_test_expire(void)
{
    uint64_t now = ns(CLOCK_MONOTONIC);
    atomic_store(&window_deadline_ns, now - 1);
}
void b23_probe_test_hold(void)
{
    struct record *row = begin(gil_cond, __builtin_return_address(0));
    struct timespec duration = {.tv_sec = 0, .tv_nsec = 150000000};
    nanosleep(&duration, NULL);
    end(row, 0);
}
#endif
