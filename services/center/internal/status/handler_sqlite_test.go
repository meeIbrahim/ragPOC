package status

import (
	"context"
	"database/sql"
	"testing"
	"time"

	"center-service/internal/domain"
	"center-service/internal/events"
	"center-service/internal/store/sqlite"
	"center-service/internal/testutil"
)

// seedProcessing stores a user document that an event for (fixtureHash, retries) would match.
func seedProcessing(t *testing.T, retries int) (*sqlite.Store, *sql.DB) {
	t.Helper()
	db := testutil.NewSQLite(t)
	created := fixedNow.Add(-time.Hour)
	_, err := db.Exec(`INSERT INTO document_store (hash, perm_bucket_path, file_name, size, status, retries, created_at, updated_at)
		VALUES (?,?,?,?,?,?,?,?)`, fixtureHash, "ba/78/"+fixtureHash, "a.txt", 3, domain.DocumentProcessing, retries, created, created)
	if err != nil {
		t.Fatal(err)
	}
	return sqlite.NewStore(db), db
}

func document(t *testing.T, s *sqlite.Store) domain.Document {
	t.Helper()
	d, err := s.GetDocumentByHash(context.Background(), fixtureHash)
	if err != nil || d == nil {
		t.Fatalf("document: %v, %v", d, err)
	}
	return *d
}

// PRD section 10, "Eval status event reaches center": the user document shares the event's hash
// and attempt, so without the skip each of these events would change it.
func TestEvalEventLeavesTheMatchingUserDocumentAlone(t *testing.T) {
	permanent := events.StreamEntry{ID: "1-0", Values: map[string]any{
		"event_type": events.StatusEventType,
		"payload": `{"id":"x","hash":"` + fixtureHash + `","status":"FAILED","attempts":0,"namespace":"eval",` +
			`"retryable":false,"reason":"CORRUPT_FILE","created_at":"2026-10-14T10:00:00Z","schema_version":1}`,
	}}
	tests := []struct {
		name    string
		entry   events.StreamEntry
		retries int
	}{
		{"indexed", entryFromFixture(t, "status_indexed_eval.json"), 0},
		{"retryable failure", entryFromFixture(t, "status_failed_eval.json"), 1},
		{"permanent failure", permanent, 0},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			store, db := seedProcessing(t, tc.retries)
			before := document(t, store)

			if ack := newHandler(store).Handle(context.Background(), tc.entry); !ack {
				t.Error("not acked")
			}

			after := document(t, store)
			if after.Status != before.Status || after.Retries != before.Retries ||
				after.FailureReason != nil || !after.UpdatedAt.Equal(before.UpdatedAt) {
				t.Errorf("user document changed:\nbefore %+v\nafter  %+v", before, after)
			}
			var queued int
			if err := db.QueryRow(`SELECT COUNT(*) FROM outbox`).Scan(&queued); err != nil {
				t.Fatal(err)
			}
			if queued != 0 {
				t.Errorf("outbox has %d rows, want 0: an eval failure must not queue a user retry", queued)
			}
		})
	}
}

// The skip must not use up the user document's own transition.
func TestUserEventStillAppliesAfterASkippedEvalEvent(t *testing.T) {
	store, _ := seedProcessing(t, 0)
	h := newHandler(store)

	h.Handle(context.Background(), entryFromFixture(t, "status_indexed_eval.json"))
	if got := document(t, store).Status; got != domain.DocumentProcessing {
		t.Fatalf("after the eval event the user document is %s, want PROCESSING", got)
	}
	if ack := h.Handle(context.Background(), entryFromFixture(t, "status_indexed.json")); !ack {
		t.Fatal("user event not acked")
	}
	if got := document(t, store).Status; got != domain.DocumentIndexed {
		t.Fatalf("after the user event the document is %s, want INDEXED", got)
	}
}
