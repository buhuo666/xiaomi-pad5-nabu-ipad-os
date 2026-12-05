// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stddef.h>
#include <stdint.h>

// Integration foundation only: no capability advertisement, hardware access,
// allocation, clocks, callbacks or locks. The caller serializes every method.
// In particular it must hold the recipient/port lifecycle lock from validating
// a Ticket through its nonblocking Mach send; a Ticket does not retain a port.
namespace NabuDpuFrameInfo {
constexpr uint32_t SupportedMask = 3, TagCount = 2, TagBytes = 64;
enum Status { Ok, Invalid, NotFound, Busy, Closed, Already, Stale, ProtocolOrder };
struct Wire { uint64_t args[4]{}; uint32_t count = 0; };

inline Status tag(uint32_t index, char *name, size_t capacity, uint32_t *total) {
    if (!total) return Invalid;
    *total = TagCount;
    if (!name || capacity < TagBytes) return Invalid;
    for (uint32_t i = 0; i < TagBytes; ++i) name[i] = 0;
    if (index >= TagCount) return Invalid;
    const char *text = index ? "Requested_presentation" : "Presentation_time";
    for (uint32_t i = 0; text[i]; ++i) name[i] = text[i];
    return Ok;
}
inline Status encode(uint32_t mask, uint32_t swap, uint64_t presentation,
                     uint64_t requested, Wire *out) {
    if (!out) return Invalid;
    *out = {};
    if ((mask & ~SupportedMask) || !swap || (mask && !presentation)) return Invalid;
    if (!mask) return Ok;
    out->args[0] = mask; out->args[1] = swap; out->count = 2;
    if (mask & 1) out->args[out->count++] = presentation;
    if (mask & 2) out->args[out->count++] = requested;
    return Ok; // bit31 clear: arm64 clients receive full 64-bit values.
}
// SwapEnd payload offset 0 is already continuous ticks; no clock conversion.
inline Status requestedFromSwap(const uint8_t *bytes, size_t size, uint64_t *out) {
    if (!bytes || size < 8 || !out) return Invalid;
    uint64_t value = 0;
    for (unsigned i = 0; i < 8; ++i) value |= uint64_t(bytes[i]) << (8 * i);
    *out = value; return Ok;
}

struct Key { uint64_t client = 0, generation = 0; uint32_t swap = 0; };
inline bool equal(const Key &a, const Key &b) {
    return a.client == b.client && a.generation == b.generation && a.swap == b.swap;
}
struct Counters { uint32_t frame[2]{}; };
inline bool equal(const Counters &a, const Counters &b) {
    return a.frame[0] == b.frame[0] && a.frame[1] == b.frame[1];
}
struct Arm {
    // Identity and beginAbsolute are fixed before any possible DPU write;
    // before/afterFlush and endAbsolute are sealed after normal submission.
    // stableReads means each MMIO frame/line/frame read was stable, not that
    // the two interfaces were sampled atomically.
    uint64_t epoch = 0, sequence = 0, mapping = 0;
    uint32_t iova = 0;
    Counters beforeFlush{}, afterFlush{};
    uint64_t beginAbsolute = 0, endAbsolute = 0;
    bool stableReads = false;
};
struct Acceptance {
    // Caller supplies the real Scanout poll result plus that submission's
    // mapping identity. A software queue acceptance is not this evidence.
    uint64_t epoch = 0, sequence = 0, mapping = 0;
    uint32_t iova = 0;
    Counters observed{};
    uint64_t beginAbsolute = 0, endAbsolute = 0;
    bool flushClear = false, storageMatched = false;
};
struct Vblank {
    uint64_t epoch = 0, masterSequence = 0, irqSequence = 0;
    Counters observed{}; // frozen with this master event; never latest Sample.frame[].
    uint32_t line[2]{}; // original same-event sequential MMIO observations.
    uint64_t irqAbsolute = 0, irqContinuous = 0;
    uint64_t readBeginAbsolute = 0, readEndAbsolute = 0;
    uint32_t masterAdvance = 0;
    bool masterPending = false, stableReads = false, gap = false, fault = false;
};
enum WitnessResult {
    MissingWitness, Matched, WrongEpoch, CommitCrossedFrame, AcceptanceSkippedFrame,
    CounterMismatch, UnstableObservation, EventGap, TimeMismatch, AcceptanceMismatch,
    WitnessAlreadyAssigned
};
inline WitnessResult match(const Arm &arm, const Acceptance &accepted, const Vblank &event) {
    if (!arm.epoch || arm.epoch != event.epoch || accepted.epoch != arm.epoch) return WrongEpoch;
    if (!arm.sequence || !arm.mapping || !arm.iova || !accepted.flushClear || !accepted.storageMatched ||
        accepted.sequence != arm.sequence || accepted.mapping != arm.mapping || accepted.iova != arm.iova)
        return AcceptanceMismatch;
    if (!arm.stableReads || !event.stableReads || !event.masterPending || event.fault)
        return UnstableObservation;
    if (!equal(arm.beforeFlush, arm.afterFlush)) return CommitCrossedFrame;
    for (unsigned i = 0; i < 2; ++i)
        if (uint32_t(accepted.observed.frame[i] - arm.afterFlush.frame[i]) != 1)
            return AcceptanceSkippedFrame;
    if (!equal(event.observed, accepted.observed)) return CounterMismatch;
    if (event.masterAdvance != 1 || event.gap) return EventGap;
    if (!event.masterSequence || !event.irqSequence || !event.irqAbsolute || !event.irqContinuous ||
        event.irqContinuous < event.irqAbsolute || arm.beginAbsolute > arm.endAbsolute ||
        accepted.beginAbsolute < arm.endAbsolute ||
        arm.endAbsolute > event.irqAbsolute || event.readBeginAbsolute < event.irqAbsolute ||
        event.readEndAbsolute < event.readBeginAbsolute ||
        event.readEndAbsolute > accepted.endAbsolute || accepted.beginAbsolute > accepted.endAbsolute)
        return TimeMismatch;
    return Matched;
}
// Matched means the supplied immutable observation can belong to the first
// post-flush frame under the existing acceptance contract. It DOES NOT prove
// a physical scan-start edge or the hardware's latch semantics. Integration
// must first qualify those semantics. Presentation below is the corresponding
// hardware-vblank IRQ observation, including IRQ latency; never acceptedAt.

enum Phase { Empty, Queued, Displayed, Retired, Failed };
enum Feedback { Disabled, WaitingWitness, Ready, Sending, Sent, Suppressed, Orphaned };
struct Transaction {
    Key key{};
    uint64_t order = 0, subscription = 0, requested = 0, presentation = 0, sendAttempt = 0;
    uint32_t mask = 0;
    Phase phase = Empty;
    Feedback feedback = Disabled;
    WitnessResult witness = MissingWitness;
    // Bookkeeping permission only; the core never releases a GPU/DPU resource.
    bool armed = false, armSealed = false, safeToRelease = false;
    Arm arm{};
    Acceptance accepted{};
};
struct Ticket {
    Key key{};
    uint64_t subscription = 0, attempt = 0;
    Wire wire{};
};
struct Retirement {
    // Filled only after independently verified replacement and mapper
    // retirement. No elapsed-time or notification-based retirement inference.
    uint64_t epoch = 0, sequence = 0, mapping = 0, replacementSequence = 0;
    bool replacementAccepted = false;
};

template <size_t Clients = 8, size_t Begun = 64, size_t Frames = 64, size_t History = 32>
class Core final {
    static_assert(Clients && Begun && Frames && History, "FrameInfo needs bounded storage");
    struct Client {
        uint64_t token = 0, subscription = 0;
        uint32_t mask = 0, lastAdmittedSwap = 0;
        bool live = false;
    };
    Client clients_[Clients]{};
    Key begun_[Begun]{};
    Transaction frames_[Frames]{};
    Vblank history_[History]{};
    Key historyOwners_[History]{};
    size_t historyNext_ = 0, historyCount_ = 0;
    uint64_t nextClient_ = 0, nextGeneration_ = 0, nextOrder_ = 0, nextAttempt_ = 0;
    uint64_t historyOverwrites_ = 0;
    Client *client(uint64_t token) {
        for (auto &c : clients_) if (c.live && c.token == token) return &c;
        return nullptr;
    }
    Transaction *transaction(const Key &key) {
        for (auto &f : frames_) if (f.phase != Empty && equal(f.key, key)) return &f;
        return nullptr;
    }
    Key *begun(const Key &key) {
        for (auto &k : begun_) if (k.client && equal(k, key)) return &k;
        return nullptr;
    }
    void tryWitness(Transaction &f, const Vblank &event) {
        if ((f.phase != Displayed && f.phase != Retired) || f.presentation) return;
        const auto result = match(f.arm, f.accepted, event);
        // An unrelated history entry must not obscure the reason a matching
        // frame's observation was rejected.
        if (event.epoch == f.arm.epoch && equal(event.observed, f.accepted.observed))
            f.witness = result;
        if (result != Matched) return;
        // One physical master-frame observation cannot report two independent
        // swap transactions as first displayed. Keep ownership in the history
        // even if the first transaction's retired metadata was forgotten.
        size_t entry = History;
        for (size_t i = 0; i < historyCount_; ++i)
            if (history_[i].epoch == event.epoch && history_[i].masterSequence == event.masterSequence) {
                entry = i; break;
            }
        if (entry == History || (historyOwners_[entry].client && !equal(historyOwners_[entry], f.key))) {
            f.witness = WitnessAlreadyAssigned; return;
        }
        historyOwners_[entry] = f.key;
        f.presentation = event.irqContinuous; f.witness = Matched;
        if (f.feedback == WaitingWitness) f.feedback = Ready;
    }
    Transaction *head(uint64_t token) {
        Transaction *first = nullptr;
        for (auto &f : frames_) {
            if (f.key.client != token || (f.feedback != WaitingWitness &&
                f.feedback != Ready && f.feedback != Sending)) continue;
            if (!first || f.order < first->order) first = &f;
        }
        return first;
    }
public:
    Status open(uint64_t *token) {
        if (!token) return Invalid;
        *token = 0;
        if (nextClient_ == UINT64_MAX) return Busy;
        for (auto &c : clients_) if (!c.live) {
            c = {}; c.token = ++nextClient_; c.subscription = 1; c.live = true;
            *token = c.token; return Ok;
        }
        return Busy;
    }
    // Caller calls this for every callback, port or mask change under its
    // notification lock. Old-generation entries never target a replacement port.
    Status configure(uint64_t token, uint32_t mask, uint64_t *generation = nullptr) {
        auto c = client(token);
        if (!c) return Closed;
        if (mask & ~SupportedMask) return Invalid;
        if (c->subscription == UINT64_MAX) return Busy;
        ++c->subscription; c->mask = mask;
        if (generation) *generation = c->subscription;
        for (auto &f : frames_) if (f.key.client == token &&
            (f.feedback == WaitingWitness || f.feedback == Ready || f.feedback == Sending))
            f.feedback = Suppressed;
        return Ok;
    }
    Status begin(uint64_t token, uint32_t swap, Key *key) {
        if (!key || !swap) return Invalid;
        *key = {};
        if (!client(token)) return Closed;
        for (const auto &k : begun_) if (k.client && k.swap == swap) return Busy;
        for (const auto &f : frames_) if (f.phase != Empty && f.key.swap == swap) return Busy;
        if (nextGeneration_ == UINT64_MAX) return Busy;
        for (auto &k : begun_) if (!k.client) {
            k = {token, ++nextGeneration_, swap}; *key = k; return Ok;
        }
        return Busy;
    }
    // A rejected End or abandoned Begin has no display lease. Admission failure
    // leaves the Begin retryable; caller may cancel its own reservation here.
    Status cancelBegin(const Key &key) {
        auto k = begun(key);
        if (!k) return NotFound;
        *k = {}; return Ok;
    }
    Status admit(const Key &key, uint64_t requested) {
        auto c = client(key.client); auto k = begun(key);
        if (!c) return Closed;
        if (!k) return transaction(key) ? Already : NotFound;
        // QuartzCore collect_frame_info removes earlier unsigned wire IDs.
        // This foundation declines reverse/wrapped IDs before any GPU/DPU work.
        if (c->lastAdmittedSwap && key.swap <= c->lastAdmittedSwap) return ProtocolOrder;
        if (nextOrder_ == UINT64_MAX) return Busy;
        for (auto &f : frames_) if (f.phase == Empty) {
            f = {}; f.key = key; f.order = ++nextOrder_;
            f.subscription = c->subscription; f.mask = c->mask; f.requested = requested;
            f.phase = Queued; f.feedback = f.mask ? WaitingWitness : Disabled;
            c->lastAdmittedSwap = key.swap; *k = {}; return Ok;
        }
        return Busy;
    }
    // Call BEFORE the first possible hardware write. The start tuple supplies
    // epoch/sequence/mapping/IOVA and beginAbsolute. Even a partial programming
    // failure after this point is FailedAfterArm and retains physical resources.
    Status markArmAttempt(const Key &key, const Arm &start) {
        auto f = transaction(key);
        if (!f) return NotFound;
        if (f->phase != Queued || f->armed) return Already;
        if (!start.epoch || !start.sequence || !start.mapping || !start.iova) return Invalid;
        f->arm = start; f->arm.stableReads = false; f->arm.endAbsolute = start.beginAbsolute;
        f->armed = true; return Ok;
    }
    // Call only after the normal submit path collected immutable pre/post
    // flush counters. Evidence uncertainty does not undo hardware ownership.
    Status sealArm(const Key &key, const Arm &evidence) {
        auto f = transaction(key);
        if (!f) return NotFound;
        if (f->phase != Queued || !f->armed || f->armSealed) return Already;
        if (evidence.epoch != f->arm.epoch || evidence.sequence != f->arm.sequence ||
            evidence.mapping != f->arm.mapping || evidence.iova != f->arm.iova ||
            evidence.beginAbsolute != f->arm.beginAbsolute || evidence.endAbsolute < evidence.beginAbsolute)
            return Invalid;
        f->arm = evidence; f->armSealed = true; return Ok;
    }
    Status accept(const Key &key, const Acceptance &evidence) {
        auto f = transaction(key);
        if (!f) return NotFound;
        if (f->phase != Queued) return Already;
        if (!f->armed || !f->armSealed || !evidence.flushClear || !evidence.storageMatched ||
            evidence.epoch != f->arm.epoch || evidence.sequence != f->arm.sequence ||
            evidence.mapping != f->arm.mapping || evidence.iova != f->arm.iova ||
            evidence.beginAbsolute < f->arm.endAbsolute || evidence.endAbsolute < evidence.beginAbsolute)
            return Invalid;
        for (unsigned i = 0; i < 2; ++i) {
            const uint32_t delta = evidence.observed.frame[i] - f->arm.afterFlush.frame[i];
            if (!delta || delta >= 0x80000000u) return Invalid;
        }
        f->accepted = evidence; f->phase = Displayed;
        for (size_t i = 0; i < historyCount_; ++i) tryWitness(*f, history_[i]);
        return Ok;
    }
    Status observe(const Vblank &event) {
        // Feed the IRQ history in event order. A tuple may reach this consumer
        // after acceptance, but not be reconstructed from a newer latest Sample.
        if (!event.epoch || !event.masterSequence || !event.irqSequence) return Invalid;
        const Vblank *latest = nullptr;
        for (size_t i = 0; i < historyCount_; ++i) {
            const auto &old = history_[i];
            if (old.epoch != event.epoch) continue;
            if (!latest || old.masterSequence > latest->masterSequence) latest = &old;
            if (old.masterSequence == event.masterSequence)
                return old.irqSequence == event.irqSequence && equal(old.observed, event.observed) &&
                    old.line[0] == event.line[0] && old.line[1] == event.line[1] &&
                    old.irqAbsolute == event.irqAbsolute && old.irqContinuous == event.irqContinuous &&
                    old.readBeginAbsolute == event.readBeginAbsolute && old.readEndAbsolute == event.readEndAbsolute &&
                    old.masterAdvance == event.masterAdvance && old.masterPending == event.masterPending &&
                    old.stableReads == event.stableReads && old.gap == event.gap && old.fault == event.fault ? Already : Invalid;
        }
        if (latest) {
            const uint64_t delta = event.masterSequence - latest->masterSequence;
            if (event.masterSequence < latest->masterSequence || delta >= 0x80000000u ||
                delta != uint32_t(event.observed.frame[0] - latest->observed.frame[0]) ||
                (delta != event.masterAdvance && !event.gap)) return ProtocolOrder;
        }
        if (historyCount_ == History) ++historyOverwrites_;
        else ++historyCount_;
        history_[historyNext_] = event; historyOwners_[historyNext_] = {};
        historyNext_ = (historyNext_ + 1) % History;
        for (auto &f : frames_) if (f.phase != Empty) tryWitness(f, event);
        return Ok;
    }
    Status fail(const Key &key) {
        auto f = transaction(key);
        if (!f) return NotFound;
        if (f->phase != Queued) return Already;
        f->phase = Failed; f->safeToRelease = !f->armed;
        if (f->feedback != Orphaned) f->feedback = Suppressed;
        return Ok;
    }
    Status retire(const Key &key, const Retirement &evidence) {
        auto f = transaction(key);
        if (!f) return NotFound;
        if (f->phase != Displayed) return Already;
        if (!evidence.replacementAccepted || evidence.epoch != f->arm.epoch ||
            evidence.sequence != f->arm.sequence || evidence.mapping != f->arm.mapping ||
            evidence.replacementSequence <= f->arm.sequence) return Invalid;
        f->phase = Retired; f->safeToRelease = true;
        return Ok; // FrameInfo may still be pending; retirement is independent.
    }
    Status claim(uint64_t token, Ticket *ticket) {
        if (!ticket) return Invalid;
        *ticket = {};
        auto c = client(token);
        if (!c) return Closed;
        auto f = head(token);
        if (!f) return NotFound;
        if (f->feedback != Ready || !f->presentation) return Busy;
        if (nextAttempt_ == UINT64_MAX) return Busy;
        if (f->subscription != c->subscription || !f->mask) return Stale;
        const auto status = encode(f->mask, f->key.swap, f->presentation, f->requested, &ticket->wire);
        if (status != Ok) return status;
        f->sendAttempt = ++nextAttempt_; f->feedback = Sending;
        ticket->key = f->key; ticket->subscription = f->subscription; ticket->attempt = f->sendAttempt;
        return Ok;
    }
    // delivered=true means a successful Mach enqueue, not user callback receipt.
    // A definitive queue-full failure retries this head before later frames.
    Status finishSend(const Ticket &ticket, bool delivered) {
        auto c = client(ticket.key.client); auto f = transaction(ticket.key);
        if (!c || !f || f->feedback != Sending || f->subscription != ticket.subscription ||
            c->subscription != ticket.subscription || f->sendAttempt != ticket.attempt) return Stale;
        f->feedback = delivered ? Sent : Ready; return Ok;
    }
    Status close(uint64_t token) {
        auto c = client(token);
        if (!c) return Closed;
        c->live = false; c->mask = 0;
        for (auto &k : begun_) if (k.client == token) k = {};
        for (auto &f : frames_) if (f.key.client == token && f.phase != Empty &&
            f.feedback != Sent && f.feedback != Disabled && f.feedback != Suppressed) f.feedback = Orphaned;
        return Ok; // Queued/armed/displayed resources are deliberately untouched.
    }
    const Transaction *inspect(const Key &key) const {
        for (const auto &f : frames_) if (f.phase != Empty && equal(f.key, key)) return &f;
        return nullptr;
    }
    Status forget(const Key &key) {
        auto f = transaction(key);
        if (!f) return NotFound;
        if (!f->safeToRelease || f->feedback == WaitingWitness || f->feedback == Ready || f->feedback == Sending)
            return Busy;
        *f = {}; return Ok;
    }
    uint64_t historyOverwrites() const { return historyOverwrites_; }
    // Failed-after-arm remains retained. Verified DMA-stop recovery must be
    // integrated separately; this core provides no pretend-retirement shortcut.
};
}
