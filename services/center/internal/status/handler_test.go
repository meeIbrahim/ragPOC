package status

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"center-service/internal/domain"
	"center-service/internal/events"
)

var fixedNow = time.Date(2026, 10, 14, 12, 0, 0, 0, time.UTC)

type applyIndexedCall struct {
	hash     string
	attempts int
	now      time.Time
}

type applyFailedCall struct {
	hash        string
	attempts    int
	retryable   bool
	reason      string
	maxAttempts int
	now         time.Time
}

type fakeStore struct {
	indexed []applyIndexedCall
	failed  []applyFailedCall

	indexedResult bool
	failedResult  domain.FailedOutcome
	err           error

	deadline time.Time
	hadDL    bool

	pings      int
	pingErr    error
	ctxErrSeen error
}

func (f *fakeStore) Ping(ctx context.Context) error {
	f.pings++
	return f.pingErr
}

func (f *fakeStore) ApplyIndexed(ctx context.Context, hash string, attempts int, now time.Time) (bool, error) {
	f.deadline, f.hadDL = ctx.Deadline()
	f.ctxErrSeen = ctx.Err()
	f.indexed = append(f.indexed, applyIndexedCall{hash, attempts, now})
	return f.indexedResult, f.err
}

func (f *fakeStore) ApplyFailed(ctx context.Context, hash string, attempts int, retryable bool, reason string, maxAttempts int, now time.Time) (domain.FailedOutcome, error) {
	f.deadline, f.hadDL = ctx.Deadline()
	f.failed = append(f.failed, applyFailedCall{hash, attempts, retryable, reason, maxAttempts, now})
	return f.failedResult, f.err
}

func (f *fakeStore) calls() int { return len(f.indexed) + len(f.failed) }

func newHandler(store Store) *Handler {
	h := NewHandler(store, 3, 5*time.Second, slog.New(slog.NewTextHandler(io.Discard, nil)))
	h.now = func() time.Time { return fixedNow }
	return h
}

func fixtureDir() string {
	return filepath.Join("..", "..", "..", "..", "contracts", "events", "fixtures")
}

func entryFromFixture(t *testing.T, rel string) events.StreamEntry {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(fixtureDir(), rel))
	if err != nil {
		t.Fatal(err)
	}
	return events.StreamEntry{ID: "1-0", Values: map[string]any{
		"event_type": events.StatusEventType,
		"payload":    string(raw),
	}}
}

const fixtureHash = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

func TestHandleIndexedAppliesAndAcks(t *testing.T) {
	for _, applied := range []bool{true, false} { // a duplicate is still acked
		store := &fakeStore{indexedResult: applied}
		if ack := newHandler(store).Handle(context.Background(), entryFromFixture(t, "status_indexed.json")); !ack {
			t.Fatalf("applied=%v: entry not acked", applied)
		}
		want := applyIndexedCall{fixtureHash, 0, fixedNow}
		if len(store.indexed) != 1 || store.indexed[0] != want || len(store.failed) != 0 {
			t.Fatalf("applied=%v: calls = %+v / %+v, want one %+v", applied, store.indexed, store.failed, want)
		}
	}
}

func TestHandleFailedPassesRetryableAndMaxAttempts(t *testing.T) {
	tests := []struct {
		fixture string
		want    applyFailedCall
	}{
		{"status_failed_retryable.json", applyFailedCall{fixtureHash, 1, true, "DEPENDENCY_UNAVAILABLE", 3, fixedNow}},
		{"status_failed_permanent.json", applyFailedCall{fixtureHash, 0, false, "UNSUPPORTED_TYPE", 3, fixedNow}},
		{"status_failed_poison.json", applyFailedCall{fixtureHash, 2, false, "POISON_MESSAGE", 3, fixedNow}},
	}
	for _, tc := range tests {
		for _, outcome := range []domain.FailedOutcome{domain.FailedStale, domain.FailedRetried, domain.FailedExhausted} {
			store := &fakeStore{failedResult: outcome}
			if ack := newHandler(store).Handle(context.Background(), entryFromFixture(t, tc.fixture)); !ack {
				t.Fatalf("%s/%v: entry not acked", tc.fixture, outcome)
			}
			if len(store.failed) != 1 || store.failed[0] != tc.want || len(store.indexed) != 0 {
				t.Fatalf("%s/%v: calls = %+v / %+v, want one %+v", tc.fixture, outcome, store.failed, store.indexed, tc.want)
			}
		}
	}
}

// Every invalid contract fixture is discarded and acked without touching the store: retrying
// the same bytes can never succeed, and an unacked entry would be redelivered forever.
func TestHandleDiscardsInvalidFixtures(t *testing.T) {
	files, err := filepath.Glob(filepath.Join(fixtureDir(), "invalid", "*.json"))
	if err != nil || len(files) == 0 {
		t.Fatalf("no invalid fixtures (err %v)", err)
	}
	for _, f := range files {
		store := &fakeStore{}
		rel := filepath.Join("invalid", filepath.Base(f))
		if ack := newHandler(store).Handle(context.Background(), entryFromFixture(t, rel)); !ack {
			t.Errorf("%s: not acked", rel)
		}
		if store.calls() != 0 {
			t.Errorf("%s: store was called", rel)
		}
	}
}

func TestHandleDiscardsMalformedEntries(t *testing.T) {
	valid := entryFromFixture(t, "status_indexed.json").Values["payload"]
	tests := map[string]map[string]any{
		"no fields":           {},
		"missing event_type":  {"payload": valid},
		"wrong event_type":    {"event_type": "IngestionRequest", "payload": valid},
		"missing payload":     {"event_type": events.StatusEventType},
		"payload not text":    {"event_type": events.StatusEventType, "payload": 42},
		"empty payload":       {"event_type": events.StatusEventType, "payload": ""},
		"event_type not text": {"event_type": 7, "payload": valid},
	}
	for name, values := range tests {
		t.Run(name, func(t *testing.T) {
			store := &fakeStore{}
			if ack := newHandler(store).Handle(context.Background(), events.StreamEntry{ID: "1-0", Values: values}); !ack {
				t.Error("not acked")
			}
			if store.calls() != 0 {
				t.Error("store was called")
			}
		})
	}
}

func TestHandleAcceptsBytePayload(t *testing.T) {
	e := entryFromFixture(t, "status_indexed.json")
	e.Values["payload"] = []byte(e.Values["payload"].(string))
	store := &fakeStore{indexedResult: true}
	if ack := newHandler(store).Handle(context.Background(), e); !ack || len(store.indexed) != 1 {
		t.Fatalf("ack=%v calls=%d", ack, len(store.indexed))
	}
}

// A database error must leave the entry pending so it is retried; acking would drop the event.
func TestHandleStoreErrorDoesNotAck(t *testing.T) {
	for _, fixture := range []string{"status_indexed.json", "status_failed_retryable.json"} {
		store := &fakeStore{err: errors.New("database is locked")}
		if ack := newHandler(store).Handle(context.Background(), entryFromFixture(t, fixture)); ack {
			t.Errorf("%s: acked despite a store error", fixture)
		}
	}
}

func TestHandleBoundsTheStoreCallWithEntryTimeout(t *testing.T) {
	store := &fakeStore{indexedResult: true}
	before := time.Now()
	newHandler(store).Handle(context.Background(), entryFromFixture(t, "status_indexed.json"))
	if !store.hadDL {
		t.Fatal("store context has no deadline")
	}
	if got := store.deadline.Sub(before); got > 5*time.Second+time.Second || got < 4*time.Second {
		t.Fatalf("deadline is %v after the call started, want about 5s", got)
	}
}

// SIGTERM must not abort the entry being handled: a cancelled store call would fail, leave the
// entry pending and spend one of its poison deliveries. The call is still bounded by the
// entry timeout.
func TestHandleFinishesTheInFlightEntryDuringShutdown(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	store := &fakeStore{indexedResult: true}
	if ack := newHandler(store).Handle(ctx, entryFromFixture(t, "status_indexed.json")); !ack {
		t.Fatal("the in-flight entry was not completed and acked")
	}
	if store.ctxErrSeen != nil {
		t.Fatalf("store call saw a cancelled context: %v", store.ctxErrSeen)
	}
	if !store.hadDL {
		t.Fatal("store call lost its entry timeout")
	}
}

func TestHealthyReportsTheStoreState(t *testing.T) {
	store := &fakeStore{}
	h := newHandler(store)
	if err := h.Healthy(context.Background()); err != nil {
		t.Fatalf("healthy store reported %v", err)
	}
	store.pingErr = errors.New("database is locked")
	if err := h.Healthy(context.Background()); err == nil {
		t.Fatal("unhealthy store reported healthy")
	}
}

// Producer-controlled values are logged; they must not be able to write huge log lines.
func TestHandleBoundsLoggedProducerValues(t *testing.T) {
	var logs strings.Builder
	h := NewHandler(&fakeStore{}, 3, 5*time.Second, slog.New(slog.NewTextHandler(&logs, nil)))
	huge := strings.Repeat("x", 100000)
	h.Handle(context.Background(), events.StreamEntry{ID: "1-0", Values: map[string]any{"event_type": huge}})
	h.Handle(context.Background(), events.StreamEntry{ID: "2-0", Values: map[string]any{
		"event_type": events.StatusEventType,
		"payload":    `{"hash":"` + huge + `","status":"INDEXED","attempts":0,"schema_version":1}`,
	}})
	if logs.Len() > 4000 {
		t.Fatalf("handler wrote %d bytes of log for two bad entries", logs.Len())
	}
}

// INDEXED ignores retryable/reason/chunk_count (PRD 4.3 only uses attempts).
func TestHandleIndexedIgnoresRetryableAndReason(t *testing.T) {
	e := events.StreamEntry{ID: "1-0", Values: map[string]any{
		"event_type": events.StatusEventType,
		"payload": `{"id":"x","hash":"` + fixtureHash + `","status":"INDEXED","attempts":2,` +
			`"retryable":true,"reason":"INTERNAL","created_at":"2026-10-14T10:00:00Z","schema_version":1}`,
	}}
	store := &fakeStore{indexedResult: true}
	if ack := newHandler(store).Handle(context.Background(), e); !ack {
		t.Fatal("not acked")
	}
	if len(store.failed) != 0 || len(store.indexed) != 1 || store.indexed[0].attempts != 2 {
		t.Fatalf("calls = %+v / %+v", store.indexed, store.failed)
	}
}

// An eval event must never reach the store: for a user document with the same hash and attempt
// it would change that document (PRD S17). Every store method fails here, so a call would also
// lose the ack.
func TestHandleSkipsEvalEventsWithoutTouchingTheStore(t *testing.T) {
	for _, fixture := range []string{"status_indexed_eval.json", "status_failed_eval.json"} {
		t.Run(fixture, func(t *testing.T) {
			down := errors.New("database is locked")
			store := &fakeStore{err: down, pingErr: down}
			if ack := newHandler(store).Handle(context.Background(), entryFromFixture(t, fixture)); !ack {
				t.Error("not acked: the entry would be redelivered forever")
			}
			if store.calls() != 0 || store.pings != 0 {
				t.Errorf("store was called: indexed %+v, failed %+v, pings %d", store.indexed, store.failed, store.pings)
			}
		})
	}
}

// A producer that predates the namespace field reports on user documents.
func TestHandleAppliesAnEventWithoutNamespaceAsUser(t *testing.T) {
	store := &fakeStore{indexedResult: true}
	if ack := newHandler(store).Handle(context.Background(), entryFromFixture(t, "status_indexed_no_namespace.json")); !ack {
		t.Fatal("not acked")
	}
	want := applyIndexedCall{fixtureHash, 0, fixedNow}
	if len(store.indexed) != 1 || store.indexed[0] != want || len(store.failed) != 0 {
		t.Fatalf("calls = %+v / %+v, want one %+v", store.indexed, store.failed, want)
	}
}

// The log line is the only trace of a skipped event, so it must identify the event.
func TestHandleLogsASkippedEvalEvent(t *testing.T) {
	var logs strings.Builder
	h := NewHandler(&fakeStore{}, 3, 5*time.Second, slog.New(slog.NewTextHandler(&logs, nil)))
	h.Handle(context.Background(), entryFromFixture(t, "status_failed_eval.json"))

	line := strings.TrimSpace(logs.String())
	if line == "" || strings.Contains(line, "\n") {
		t.Fatalf("want exactly one log line, got %q", line)
	}
	for _, want := range []string{"level=INFO", "entry=1-0", "hash=" + fixtureHash, "attempts=1", "status=FAILED", "namespace=eval"} {
		if !strings.Contains(line, want) {
			t.Errorf("log line lacks %q: %s", want, line)
		}
	}
}
