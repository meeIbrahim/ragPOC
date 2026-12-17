//go:build e2e

package e2e

import (
	"crypto/sha256"
	"encoding/hex"
	"testing"
	"time"
)

// stub mode: indexed
//
// Slice 1a, center side (PRD S17): an eval ingest of bytes center already holds, and one of bytes
// it has never seen, both come back as eval INDEXED status events. Center must acknowledge them
// and change nothing: not the document row, not the outbox, not updated_at, and no new rows.
func testEvalNamespace(t *testing.T) {
	s := newScenario(t)
	resetStreams(t, s.rdb)

	id := upload(t, "eval-ns.txt", uniqueContent("eval-namespace"))
	if got := waitFinal(t, id, 60*time.Second); got != "INDEXED" {
		t.Fatalf("final status = %s, want INDEXED", got)
	}
	hash := s.track(hashOf(t, s.db, id))
	want := docRow{"INDEXED", 0}
	assertUnchanged(t, s, hash, want, 1)
	stamp := updatedAt(t, s.db, hash)

	sum := sha256.Sum256(uniqueContent("eval-namespace-unknown"))
	unknown := s.track(hex.EncodeToString(sum[:]))
	if n := centerRows(t, s.db, unknown); n != 0 {
		t.Fatalf("center already has %d rows for the unknown hash", n)
	}

	addIngestEntry(t, s.rdb, hash, "eval")
	addIngestEntry(t, s.rdb, unknown, "eval")

	if !eventually(30*time.Second, func() bool {
		return statusIn(t, s.rdb, hash, "eval") == "INDEXED" && statusIn(t, s.rdb, unknown, "eval") == "INDEXED"
	}) {
		t.Fatalf("the stub never published eval INDEXED for both hashes: known %q, unknown %q",
			statusIn(t, s.rdb, hash, "eval"), statusIn(t, s.rdb, unknown, "eval"))
	}
	settleStatusGroup(t, s.rdb)

	assertUnchanged(t, s, hash, want, 1)
	assertStamp(t, s, hash, stamp)
	if n := centerRows(t, s.db, unknown); n != 0 {
		t.Fatalf("center created %d rows for an eval document it never saw", n)
	}
}
