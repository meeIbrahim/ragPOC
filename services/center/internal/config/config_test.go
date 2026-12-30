package config

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const validTOML = `
[minio]
url="localhost:9000"
public_url="http://localhost:9000"
access_key="minio_user"
secret_key="minio_password"
upload_bucket="upload-bucket"
ingestion_bucket="ingestion-bucket"

[sqlite]
dir="./sqlite_db"

[qdrant]
url="http://localhost:6333"

[rag_grpc]
host="rag-server"
port=50051

[rag]
collection_prefix="pdf-fixed"
embedding_model="qwen3-embedding"
embedding_dim=4096
llm_model="openai/gpt-oss-120b"
top_k=5
chunk_size=0
chunk_overlap=0
call_timeout="60s"
max_query_chars=2000
max_document_ids=100

[rag.consumer]
job_timeout="15m"
watchdog_grace="2m"
min_idle="20m"
recovery_interval="1m"
poison_threshold=3
consumer_cleanup_idle="1h"

[redis]
host="localhost"
port=6379
stream="ingest.docs"
consumer_group="rag-pdf-fixed"
stream_max_len=324000
status_stream="ingest.status"
status_consumer_group="center-status"

[ingestion]
max_attempts=3
allowed_extensions=[".pdf", ".txt", ".md"]

[go]
port=8080
sqlite_dir="./go_sqlite_db"

[go.ask]
deadline="3m"

[go.documents]
max_entries=500

[go.ui]
static_dir=""

[go.status_consumer]
entry_timeout="5s"
min_idle="60s"
recovery_interval="30s"
poison_threshold=3
consumer_cleanup_idle="1h"

[go.hashing]
interval="2s"
batch_size=20
job_timeout="2m"
max_retries=3
recovery_interval="31s"
stale_threshold="5m"

[go.outbox]
interval="5s"
batch_size=100
job_timeout="30s"
max_retries=4
recovery_interval="1m"
stale_threshold="30m"
schema_version=1
`

func writeConfig(t *testing.T, body string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "config.toml")
	if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestLoadParsesAllSections(t *testing.T) {
	cfg, err := Load(writeConfig(t, validTOML))
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if cfg.RAGGRPC.Port != 50051 || cfg.RAGGRPC.Host != "rag-server" {
		t.Errorf("RAGGRPC = %s:%d", cfg.RAGGRPC.Host, cfg.RAGGRPC.Port)
	}
	if cfg.Go.Ask.Deadline.Std() != 3*time.Minute {
		t.Errorf("Go.Ask.Deadline = %v", cfg.Go.Ask.Deadline.Std())
	}
	if cfg.Minio.PublicURL != "http://localhost:9000" || cfg.Go.Documents.MaxEntries != 500 || cfg.Go.UI.StaticDir != "" {
		t.Errorf("public_url/max_entries/static_dir = %q/%d/%q", cfg.Minio.PublicURL, cfg.Go.Documents.MaxEntries, cfg.Go.UI.StaticDir)
	}
	if cfg.RAG.MaxQueryChars != 2000 || cfg.RAG.MaxDocumentIDs != 100 {
		t.Errorf("RAG query limits = %d/%d", cfg.RAG.MaxQueryChars, cfg.RAG.MaxDocumentIDs)
	}
	if cfg.RAG.EmbeddingModel != "qwen3-embedding" || cfg.RAG.EmbeddingDim != 4096 {
		t.Errorf("RAG embedding = %q/%d", cfg.RAG.EmbeddingModel, cfg.RAG.EmbeddingDim)
	}
	if cfg.RAG.CallTimeout.Std() != 60*time.Second {
		t.Errorf("RAG.CallTimeout = %v", cfg.RAG.CallTimeout.Std())
	}
	c := cfg.RAG.Consumer
	if c.JobTimeout.Std() != 15*time.Minute || c.WatchdogGrace.Std() != 2*time.Minute || c.MinIdle.Std() != 20*time.Minute {
		t.Errorf("RAG.Consumer timings = %v/%v/%v", c.JobTimeout.Std(), c.WatchdogGrace.Std(), c.MinIdle.Std())
	}
	if c.PoisonThreshold != 3 || c.ConsumerCleanupIdle.Std() != time.Hour {
		t.Errorf("RAG.Consumer poison/cleanup = %d/%v", c.PoisonThreshold, c.ConsumerCleanupIdle.Std())
	}
	if cfg.Redis.StatusStream != "ingest.status" || cfg.Redis.StatusConsumerGroup != "center-status" {
		t.Errorf("Redis status = %q/%q", cfg.Redis.StatusStream, cfg.Redis.StatusConsumerGroup)
	}
	if cfg.Redis.StreamMaxLen != 324000 {
		t.Errorf("Redis.StreamMaxLen = %d", cfg.Redis.StreamMaxLen)
	}
	if cfg.Ingestion.MaxAttempts != 3 || len(cfg.Ingestion.AllowedExtensions) != 3 {
		t.Errorf("Ingestion = %+v", cfg.Ingestion)
	}
	s := cfg.Go.StatusConsumer
	if s.EntryTimeout.Std() != 5*time.Second || s.MinIdle.Std() != 60*time.Second ||
		s.RecoveryInterval.Std() != 30*time.Second || s.PoisonThreshold != 3 || s.ConsumerCleanupIdle.Std() != time.Hour {
		t.Errorf("Go.StatusConsumer = %+v", s)
	}
	h := cfg.Go.Hashing
	if h.Interval.Std() != 2*time.Second || h.BatchSize != 20 || h.JobTimeout.Std() != 2*time.Minute ||
		h.MaxRetries != 3 || h.RecoveryInterval.Std() != 31*time.Second || h.StaleThreshold.Std() != 5*time.Minute {
		t.Errorf("Go.Hashing = %+v", h)
	}
	o := cfg.Go.Outbox
	if o.Interval.Std() != 5*time.Second || o.BatchSize != 100 || o.JobTimeout.Std() != 30*time.Second || o.MaxRetries != 4 ||
		o.RecoveryInterval.Std() != time.Minute || o.StaleThreshold.Std() != 30*time.Minute || o.SchemaVersion != 1 {
		t.Errorf("Go.Outbox = %+v", o)
	}
}

func TestLoadRealConfig(t *testing.T) {
	cfg, err := Load(filepath.Join("..", "..", "..", "..", "config.toml"))
	if err != nil {
		t.Fatalf("repo config.toml: %v", err)
	}
	if len(cfg.UnknownKeys) != 0 {
		t.Fatalf("repo config.toml has keys Go does not model: %v", cfg.UnknownKeys)
	}
	// The host dev loop runs rag.server on the host, not in compose.
	if cfg.RAGGRPC.Host != "localhost" {
		t.Errorf("rag_grpc.host = %q, the host dev loop dials localhost", cfg.RAGGRPC.Host)
	}
	if cfg.Minio.PublicURL != "http://localhost:9000" {
		t.Errorf("minio.public_url = %q; the host dev loop signs for localhost:9000", cfg.Minio.PublicURL)
	}
	// make run_analytics binds 127.0.0.1:8090 (eval-proxy A6).
	if a := cfg.Go.Analytics; a.URL != "http://127.0.0.1:8090" || a.Timeout.Std() != 15*time.Second {
		t.Errorf("go.analytics = %+v; want http://127.0.0.1:8090, 15s", a)
	}
}

func TestLoadEveryDeployConfig(t *testing.T) {
	// Only center configs: deploy/ also holds other services' files (analytics.compose.toml).
	paths, err := filepath.Glob(filepath.Join("..", "..", "..", "..", "deploy", "config.*.toml"))
	if err != nil || len(paths) == 0 {
		t.Fatalf("no deploy configs found: %v", err)
	}
	for _, path := range paths {
		cfg, err := Load(path)
		if err != nil {
			t.Errorf("%s: %v", filepath.Base(path), err)
			continue
		}
		if len(cfg.UnknownKeys) != 0 {
			t.Errorf("%s has keys Go does not model: %v", filepath.Base(path), cfg.UnknownKeys)
		}
	}
}

func TestLoadMissingFile(t *testing.T) {
	if _, err := Load(filepath.Join(t.TempDir(), "nope.toml")); err == nil {
		t.Fatal("expected error for missing file")
	}
}

func TestLoadRejectsInvalid(t *testing.T) {
	tests := []struct {
		name    string
		old     string
		new     string
		wantErr string
	}{
		{"job_timeout + grace == min_idle", `min_idle="20m"`, `min_idle="17m"`, "rag.consumer.min_idle"},
		{"job_timeout + grace > min_idle", `min_idle="20m"`, `min_idle="10m"`, "rag.consumer.min_idle"},
		{"cleanup_idle == job_timeout", `consumer_cleanup_idle="1h"`, `consumer_cleanup_idle="15m"`, "rag.consumer.consumer_cleanup_idle"},
		{"cleanup_idle < job_timeout", `consumer_cleanup_idle="1h"`, `consumer_cleanup_idle="5m"`, "rag.consumer.consumer_cleanup_idle"},
		{"duration without unit", `job_timeout="15m"`, `job_timeout="15"`, "invalid duration"},
		{"duration not a string", `job_timeout="15m"`, `job_timeout=15`, "invalid duration"},
		{"rag poison_threshold zero", `poison_threshold=3
consumer_cleanup_idle="1h"

[redis]`, `poison_threshold=0
consumer_cleanup_idle="1h"

[redis]`, "rag.consumer.poison_threshold"},
		{"status entry_timeout zero", `entry_timeout="5s"`, `entry_timeout="0s"`, "go.status_consumer.entry_timeout"},
		{"status recovery_interval zero", `recovery_interval="30s"`, `recovery_interval="0s"`, "go.status_consumer.recovery_interval"},
		{"status min_idle zero", `min_idle="60s"`, `min_idle="0s"`, "go.status_consumer.min_idle"},
		{"status poison_threshold zero", `recovery_interval="30s"
poison_threshold=3`, `recovery_interval="30s"
poison_threshold=0`, "go.status_consumer.poison_threshold"},
		{"max_attempts zero", `max_attempts=3`, `max_attempts=0`, "max_attempts"},
		{"no allowed extensions", `allowed_extensions=[".pdf", ".txt", ".md"]`, `allowed_extensions=[]`, "allowed_extensions"},
		{"extension with second dot", `allowed_extensions=[".pdf", ".txt", ".md"]`, `allowed_extensions=[".tar.gz"]`, "allowed_extensions"},
		{"extension with space", `allowed_extensions=[".pdf", ".txt", ".md"]`, `allowed_extensions=[".p df"]`, "allowed_extensions"},
		{"stale rag_grpc section", `[rag_grpc]
host="rag-server"
port=50051`, `[server]
host="rag-server"
port=50051`, "rag_grpc.port"},
		{"stale embedding_model key", `embedding_model="qwen3-embedding"`, `model="qwen3-embedding"`, "rag.embedding_model"},
		{"zero call_timeout", `call_timeout="60s"`, `call_timeout="0s"`, "rag.call_timeout"},
		{"compound duration", `job_timeout="15m"`, `job_timeout="14m60s"`, "invalid duration"},
		{"missing redis stream", `stream="ingest.docs"`, `strem="ingest.docs"`, "redis.stream"},
		{"missing redis host", `host="localhost"`, ``, "redis.host"},
		{"zero redis port", `port=6379`, `port=0`, "redis.port"},
		{"zero stream_max_len", `stream_max_len=324000`, `stream_max_len=0`, "redis.stream_max_len"},
		{"missing minio url", `url="localhost:9000"`, ``, "minio.url"},
		{"missing minio access_key", `access_key="minio_user"`, ``, "minio.access_key"},
		{"missing minio secret_key", `secret_key="minio_password"`, ``, "minio.secret_key"},
		{"missing upload_bucket", `upload_bucket="upload-bucket"`, ``, "minio.upload_bucket"},
		{"missing ingestion_bucket", `ingestion_bucket="ingestion-bucket"`, ``, "minio.ingestion_bucket"},
		{"missing go.sqlite_dir", `sqlite_dir="./go_sqlite_db"`, ``, "go.sqlite_dir"},
		{"zero go.port", `port=8080`, `port=0`, "go.port"},
		{"redis port above 65535", `port=6379`, `port=65536`, "redis.port"},
		{"go port above 65535", `port=8080`, `port=65536`, "go.port"},
		{"rag_grpc port above 65535", `port=50051`, `port=65536`, "rag_grpc.port"},
		{"extension without dot", `allowed_extensions=[".pdf", ".txt", ".md"]`, `allowed_extensions=["pdf"]`, "allowed_extensions"},
		{"missing status_stream", `status_stream="ingest.status"`, ``, "status_stream"},
		{"missing status group", `status_consumer_group="center-status"`, ``, "status_consumer_group"},
		{"hashing interval zero", "[go.hashing]\ninterval=\"2s\"", "[go.hashing]\ninterval=\"0s\"", "go.hashing.interval"},
		{"hashing job_timeout zero", `job_timeout="2m"`, `job_timeout="0s"`, "go.hashing.job_timeout"},
		{"outbox interval zero", "[go.outbox]\ninterval=\"5s\"", "[go.outbox]\ninterval=\"0s\"", "go.outbox.interval"},
		{"outbox batch_size zero", `batch_size=100`, `batch_size=0`, "go.outbox.batch_size"},
		{"outbox recovery_interval zero", "max_retries=4\nrecovery_interval=\"1m\"", "max_retries=4\nrecovery_interval=\"0s\"", "go.outbox.recovery_interval"},
		{"hashing batch_size zero", `batch_size=20`, `batch_size=0`, "go.hashing.batch_size"},
		{"hashing max_retries zero", `max_retries=3`, `max_retries=0`, "go.hashing.max_retries"},
		{"hashing recovery_interval zero", `recovery_interval="31s"`, `recovery_interval="0s"`, "go.hashing.recovery_interval"},
		{"hashing job_timeout == stale_threshold", `stale_threshold="5m"`, `stale_threshold="2m"`, "go.hashing.stale_threshold"},
		{"hashing job_timeout > stale_threshold", `stale_threshold="5m"`, `stale_threshold="1m"`, "go.hashing.stale_threshold"},
		{"outbox job_timeout zero", `job_timeout="30s"`, `job_timeout="0s"`, "go.outbox.job_timeout"},
		{"outbox max_retries zero", `max_retries=4`, `max_retries=0`, "go.outbox.max_retries"},
		{"outbox job_timeout == stale_threshold", `stale_threshold="30m"`, `stale_threshold="30s"`, "go.outbox.stale_threshold"},
		{"outbox schema_version zero", `schema_version=1`, `schema_version=0`, "go.outbox.schema_version"},
		{"missing rag_grpc host", `host="rag-server"`, ``, "rag_grpc.host"},
		{"missing go.ask section", "[go.ask]\ndeadline=\"3m\"", ``, "go.ask.deadline must be > 0"},
		{"go.ask deadline zero", `deadline="3m"`, `deadline="0s"`, "go.ask.deadline must be > 0"},
		// The deadline bounds a whole stream of external calls, each bounded by call_timeout.
		{"go.ask deadline == call_timeout", `deadline="3m"`, `deadline="60s"`, "go.ask.deadline"},
		{"go.ask deadline < call_timeout", `deadline="3m"`, `deadline="30s"`, "go.ask.deadline"},
		{"max_query_chars zero", `max_query_chars=2000`, `max_query_chars=0`, "rag.max_query_chars"},
		{"missing max_query_chars", `max_query_chars=2000`, ``, "rag.max_query_chars"},
		{"max_document_ids zero", `max_document_ids=100`, `max_document_ids=0`, "rag.max_document_ids"},
		// F5 A1: public_url signs every presigned PUT, so a URL the browser cannot use fails here.
		{"missing public_url", `public_url="http://localhost:9000"`, ``, "minio.public_url"},
		{"public_url without scheme", `public_url="http://localhost:9000"`, `public_url="localhost:9000"`, "minio.public_url"},
		{"public_url ftp scheme", `public_url="http://localhost:9000"`, `public_url="ftp://localhost:9000"`, "minio.public_url"},
		{"public_url without host", `public_url="http://localhost:9000"`, `public_url="http://"`, "minio.public_url"},
		{"public_url with a path", `public_url="http://localhost:9000"`, `public_url="http://localhost:9000/minio"`, "minio.public_url"},
		{"public_url with a query", `public_url="http://localhost:9000"`, `public_url="http://localhost:9000?x=1"`, "minio.public_url"},
		{"public_url with a fragment", `public_url="http://localhost:9000"`, `public_url="http://localhost:9000#top"`, "minio.public_url"},
		{"public_url with userinfo", `public_url="http://localhost:9000"`, `public_url="http://u:p@localhost:9000"`, "minio.public_url"},
		{"public_url bad port", `public_url="http://localhost:9000"`, `public_url="http://localhost:ninety"`, "minio.public_url"},
		{"missing go.documents section", "[go.documents]\nmax_entries=500", ``, "go.documents.max_entries"},
		{"max_entries zero", `max_entries=500`, `max_entries=0`, "go.documents.max_entries"},
		{"max_entries negative", `max_entries=500`, `max_entries=-1`, "go.documents.max_entries"},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			if !strings.Contains(validTOML, tc.old) {
				t.Fatalf("test bug: %q not in base config", tc.old)
			}
			body := strings.Replace(validTOML, tc.old, tc.new, 1)
			_, err := Load(writeConfig(t, body))
			if err == nil {
				t.Fatal("expected error")
			}
			if !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error %q does not mention %q", err, tc.wantErr)
			}
		})
	}
}

// public_url with userinfo most likely holds the MinIO keys: the rejection must not print them.
func TestPublicURLErrorsDoNotEchoCredentials(t *testing.T) {
	for _, u := range []string{"http://minio_user:s3cr3t@localhost:9000", "http://minio_user:s3cr3t@localhost:ninety", "http://minio_user@localhost:9000"} {
		body := strings.Replace(validTOML, `public_url="http://localhost:9000"`, `public_url="`+u+`"`, 1)
		_, err := Load(writeConfig(t, body))
		if err == nil || !strings.Contains(err.Error(), "minio.public_url") {
			t.Fatalf("%s: err = %v; want a minio.public_url error", u, err)
		}
		// For MinIO the username is the access key, so neither half may appear.
		if strings.Contains(err.Error(), "s3cr3t") || strings.Contains(err.Error(), "minio_user") {
			t.Errorf("error %q prints a credential from public_url", err)
		}
	}
}

func TestPublicURLAcceptedForms(t *testing.T) {
	for _, u := range []string{"http://localhost:9000", "http://localhost:9000/", "https://minio.example.com", "http://10.0.0.5:9000"} {
		body := strings.Replace(validTOML, `public_url="http://localhost:9000"`, `public_url="`+u+`"`, 1)
		if _, err := Load(writeConfig(t, body)); err != nil {
			t.Errorf("public_url %q rejected: %v", u, err)
		}
	}
}

// compose-demo D5: Load never touches the file system for static_dir. The API checks the folder
// at startup (webui.CheckDir), so the tests and tools that load deploy configs on a host without
// the built UI still work.
func TestStaticDirIsNotStatted(t *testing.T) {
	for _, dir := range []string{"", "/no/such/dir", "/srv/web"} {
		body := strings.Replace(validTOML, "[go.ui]\nstatic_dir=\"\"", "[go.ui]\nstatic_dir=\""+dir+"\"", 1)
		cfg, err := Load(writeConfig(t, body))
		if err != nil {
			t.Fatalf("static_dir=%q: err = %v; want the config accepted without a folder check", dir, err)
		}
		if cfg.Go.UI.StaticDir != dir {
			t.Errorf("static_dir = %q; want %q", cfg.Go.UI.StaticDir, dir)
		}
	}
	body := strings.Replace(validTOML, "[go.ui]\nstatic_dir=\"\"", "", 1)
	if _, err := Load(writeConfig(t, body)); err != nil {
		t.Fatalf("without [go.ui]: err = %v; want static_dir optional", err)
	}
}

// Both PRD 4.5 timing rules are checked on the shared file, so a drift in either service's
// copy fails at startup instead of reclaiming live jobs.
func TestValidateBoundary(t *testing.T) {
	body := strings.Replace(validTOML, `min_idle="20m"`, `min_idle="1021s"`, 1)
	if _, err := Load(writeConfig(t, body)); err != nil {
		t.Fatalf("min_idle just above job_timeout+grace must be valid: %v", err)
	}
	body = strings.Replace(validTOML, `consumer_cleanup_idle="1h"`, `consumer_cleanup_idle="901s"`, 1)
	if _, err := Load(writeConfig(t, body)); err != nil {
		t.Fatalf("cleanup_idle just above job_timeout must be valid: %v", err)
	}
}

// A file written before these tables existed would run the workers with zero timings
// (a zero ticker interval panics), so every key is required.
func TestLoadRejectsMissingWorkerTables(t *testing.T) {
	body := validTOML[:strings.Index(validTOML, "[go.hashing]")]
	_, err := Load(writeConfig(t, body))
	if err == nil {
		t.Fatal("expected error")
	}
	for _, key := range []string{"go.hashing.interval", "go.hashing.stale_threshold", "go.outbox.batch_size", "go.outbox.schema_version"} {
		if !strings.Contains(err.Error(), key) {
			t.Errorf("error %q does not mention %s", err, key)
		}
	}
}

// A file written before [rag.consumer] existed leaves every timing at zero.
func TestLoadRejectsMissingConsumerSection(t *testing.T) {
	start := strings.Index(validTOML, "[rag.consumer]")
	end := strings.Index(validTOML, "[redis]")
	body := validTOML[:start] + validTOML[end:]
	_, err := Load(writeConfig(t, body))
	if err == nil {
		t.Fatal("expected error")
	}
	for _, key := range []string{"rag.consumer.job_timeout", "rag.consumer.min_idle", "rag.consumer.poison_threshold"} {
		if !strings.Contains(err.Error(), key) {
			t.Errorf("error %q does not mention %s", err, key)
		}
	}
}

func TestLoadReportsAllProblemsTogether(t *testing.T) {
	body := strings.Replace(validTOML, `max_attempts=3`, `max_attempts=0`, 1)
	body = strings.Replace(body, `entry_timeout="5s"`, `entry_timeout="0s"`, 1)
	_, err := Load(writeConfig(t, body))
	if err == nil {
		t.Fatal("expected error")
	}
	for _, key := range []string{"ingestion.max_attempts", "go.status_consumer.entry_timeout"} {
		if !strings.Contains(err.Error(), key) {
			t.Errorf("error %q does not mention %s", err, key)
		}
	}
}

// duration_vectors.json is shared with the Python config tests, so both services accept and
// reject exactly the same duration strings.
func TestDurationSharedVectors(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "contracts", "config", "duration_vectors.json"))
	if err != nil {
		t.Fatal(err)
	}
	var vectors struct {
		Valid []struct {
			Text    string `json:"text"`
			Seconds int64  `json:"seconds"`
		} `json:"valid"`
		Invalid []string `json:"invalid"`
	}
	if err := json.Unmarshal(raw, &vectors); err != nil {
		t.Fatal(err)
	}
	if len(vectors.Valid) == 0 || len(vectors.Invalid) == 0 {
		t.Fatal("vector file is empty")
	}
	for _, v := range vectors.Valid {
		var d Duration
		if err := d.UnmarshalText([]byte(v.Text)); err != nil {
			t.Errorf("%q: unexpected error %v", v.Text, err)
			continue
		}
		if got := int64(d.Std() / time.Second); got != v.Seconds {
			t.Errorf("%q = %ds, want %ds", v.Text, got, v.Seconds)
		}
	}
	for _, text := range vectors.Invalid {
		var d Duration
		if err := d.UnmarshalText([]byte(text)); err == nil {
			t.Errorf("%q: expected error, got %v", text, d.Std())
		}
	}
}

// Unknown keys must not fail Load (the Python service adds keys Go does not model), but they
// are reported so a typo is visible.
func TestLoadReportsUnknownKeys(t *testing.T) {
	body := strings.Replace(validTOML, `top_k=5`, "top_k=5\nprompt_template=\"x\"", 1)
	cfg, err := Load(writeConfig(t, body))
	if err != nil {
		t.Fatalf("unknown key must not fail Load: %v", err)
	}
	if len(cfg.UnknownKeys) != 1 || cfg.UnknownKeys[0] != "rag.prompt_template" {
		t.Fatalf("UnknownKeys = %v", cfg.UnknownKeys)
	}
	clean, err := Load(writeConfig(t, validTOML))
	if err != nil || len(clean.UnknownKeys) != 0 {
		t.Fatalf("clean config: err=%v unknown=%v", err, clean.UnknownKeys)
	}
}

func TestPort65535IsValid(t *testing.T) {
	body := strings.Replace(validTOML, `port=6379`, `port=65535`, 1)
	if _, err := Load(writeConfig(t, body)); err != nil {
		t.Fatalf("port 65535 must be valid: %v", err)
	}
}

// The compose and e2e files are separate full copies (decision D6), so each must load on its
// own, hold only keys the services model, and keep the timings the e2e depends on.
func TestDeployConfigsLoad(t *testing.T) {
	// F5 A3: compose hands URLs to a browser on the host; the e2e test PUTs from inside the
	// compose network.
	publicURL := map[string]string{
		"config.compose.toml":          "http://localhost:9000",
		"config.e2e.toml":              "http://minio:9000",
		"config.faults.toml":           "http://minio:9000",
		"config.faults-blackhole.toml": "http://minio:9000",
	}
	for name, wantPublic := range publicURL {
		t.Run(name, func(t *testing.T) {
			cfg, err := Load(filepath.Join("..", "..", "..", "..", "deploy", name))
			if err != nil {
				t.Fatal(err)
			}
			if len(cfg.UnknownKeys) != 0 {
				t.Fatalf("unknown keys: %v", cfg.UnknownKeys)
			}
			// Inside the compose network every dependency is reached by service name.
			if cfg.Minio.URL != "minio:9000" || cfg.Redis.Host != "redis" || cfg.Qdrant.URL != "http://qdrant:6333" {
				t.Errorf("hostnames = %s / %s / %s", cfg.Minio.URL, cfg.Redis.Host, cfg.Qdrant.URL)
			}
			if cfg.RAGGRPC.Host != "rag-server" {
				t.Errorf("rag_grpc.host = %q, compose reaches the RAG server by service name", cfg.RAGGRPC.Host)
			}
			if cfg.Go.Ask.Deadline.Std() != 3*time.Minute {
				t.Errorf("go.ask.deadline = %v", cfg.Go.Ask.Deadline.Std())
			}
			if cfg.Minio.PublicURL != wantPublic {
				t.Errorf("minio.public_url = %q; want %q", cfg.Minio.PublicURL, wantPublic)
			}
			if cfg.Go.Documents.MaxEntries != 500 {
				t.Errorf("go.documents.max_entries = %d; want 500", cfg.Go.Documents.MaxEntries)
			}
			// The center image serves the UI from /srv/web (Dockerfile ui-build stage); the faults
			// runs have no UI to check.
			wantStatic := ""
			if name == "config.compose.toml" || name == "config.e2e.toml" {
				wantStatic = "/srv/web"
			}
			if cfg.Go.UI.StaticDir != wantStatic {
				t.Errorf("go.ui.static_dir = %q; want %q", cfg.Go.UI.StaticDir, wantStatic)
			}
			if cfg.Ingestion.MaxAttempts != 3 {
				t.Errorf("max_attempts = %d, the PRD acceptance checks assume 3", cfg.Ingestion.MaxAttempts)
			}
			// eval-proxy A6: compose and e2e reach analytics by service name (e2e never starts it,
			// which E1 relies on); the faults runs leave it not configured.
			wantAnalytics := AnalyticsConfig{}
			if name == "config.compose.toml" || name == "config.e2e.toml" {
				wantAnalytics = AnalyticsConfig{URL: "http://analytics:8090", Timeout: Duration(15 * time.Second)}
			}
			if cfg.Go.Analytics != wantAnalytics {
				t.Errorf("go.analytics = %+v; want %+v", cfg.Go.Analytics, wantAnalytics)
			}
		})
	}
}

func TestE2EConfigUsesShortTimings(t *testing.T) {
	cfg, err := Load(filepath.Join("..", "..", "..", "..", "deploy", "config.e2e.toml"))
	if err != nil {
		t.Fatal(err)
	}
	c := cfg.RAG.Consumer
	if c.JobTimeout.Std() != 5*time.Second || c.WatchdogGrace.Std() != 2*time.Second ||
		c.MinIdle.Std() != 10*time.Second || c.RecoveryInterval.Std() != 2*time.Second ||
		c.ConsumerCleanupIdle.Std() != 15*time.Second {
		t.Errorf("python consumer timings = %+v", c)
	}
	// Go's min_idle stays long so an injected pending entry is not reclaimed during the test, and
	// its cleanup is short so the cleanup check does not take a minute.
	s := cfg.Go.StatusConsumer
	if s.MinIdle.Std() != 60*time.Second || s.RecoveryInterval.Std() != 2*time.Second || s.ConsumerCleanupIdle.Std() != 5*time.Second {
		t.Errorf("go status consumer timings = %+v", s)
	}
	// Fault e2e (PR 2): two outbox workers retry one row at 0.5-1 attempt/s, so max_retries=20
	// gives a Redis outage 20-40s before BLOCKED; stale_threshold=10s keeps the held claims of
	// the kill scenarios unrecovered until the kill.
	h, o := cfg.Go.Hashing, cfg.Go.Outbox
	if h.Interval.Std() != time.Second || h.JobTimeout.Std() != 3*time.Second || h.MaxRetries != 3 ||
		h.RecoveryInterval.Std() != time.Second || h.StaleThreshold.Std() != 10*time.Second {
		t.Errorf("go hashing timings = %+v", h)
	}
	if o.Interval.Std() != 2*time.Second || o.JobTimeout.Std() != 3*time.Second || o.MaxRetries != 20 ||
		o.RecoveryInterval.Std() != time.Second || o.StaleThreshold.Std() != 10*time.Second {
		t.Errorf("go outbox timings = %+v", o)
	}
	// The consumer's publish budget needs a call_timeout that fits inside min_idle.
	if cfg.RAG.CallTimeout.Std() != 5*time.Second {
		t.Errorf("call_timeout = %v", cfg.RAG.CallTimeout.Std())
	}
}

// [rag].collection became [rag].collection_prefix. A stale file must fail loudly, and an old key
// next to the new one is still stale.
func TestLoadRefusesTheOldCollectionKey(t *testing.T) {
	if _, err := Load(writeConfig(t, validTOML)); err != nil {
		t.Fatalf("the new key must load: %v", err)
	}
	for name, replacement := range map[string]string{
		"old key alone": `collection="pdf-fixed"`,
		"both keys":     "collection=\"pdf-fixed\"\ncollection_prefix=\"pdf-fixed\"",
	} {
		t.Run(name, func(t *testing.T) {
			body := strings.Replace(validTOML, `collection_prefix="pdf-fixed"`, replacement, 1)
			_, err := Load(writeConfig(t, body))
			if err == nil {
				t.Fatal("expected an error")
			}
			for _, want := range []string{"rag.collection_prefix", "rename rag.collection"} {
				if !strings.Contains(err.Error(), want) {
					t.Errorf("error %q does not mention %q", err, want)
				}
			}
		})
	}
}

const analyticsTOML = `
[go.analytics]
url="http://127.0.0.1:8090"
timeout="15s"
`

// C1: [go.analytics] decodes into Go.Analytics.
func TestAnalyticsDecodes(t *testing.T) {
	cfg, err := Load(writeConfig(t, validTOML+analyticsTOML))
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Go.Analytics.URL != "http://127.0.0.1:8090" || cfg.Go.Analytics.Timeout.Std() != 15*time.Second {
		t.Errorf("Go.Analytics = %+v", cfg.Go.Analytics)
	}
	if len(cfg.UnknownKeys) != 0 {
		t.Errorf("unknown keys: %v", cfg.UnknownKeys)
	}
}

// C2: an empty or absent url means "not configured" and is valid, with or without a timeout.
func TestAnalyticsEmptyURLIsValid(t *testing.T) {
	for name, extra := range map[string]string{
		"absent table":          "",
		"empty url, no timeout": "\n[go.analytics]\nurl=\"\"\n",
		"empty url, timeout":    "\n[go.analytics]\nurl=\"\"\ntimeout=\"15s\"\n",
		"empty url, 0s timeout": "\n[go.analytics]\nurl=\"\"\ntimeout=\"0s\"\n",
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := Load(writeConfig(t, validTOML+extra)); err != nil {
				t.Fatalf("expected valid: %v", err)
			}
		})
	}
}

// C3 and C4: each bad url or timeout fails with its own message.
func TestAnalyticsRejectsInvalid(t *testing.T) {
	tests := []struct {
		name, url, timeout, wantErr string
	}{
		{"no scheme", "analytics:8090", "15s", "must start with http:// or https://"},
		{"ftp scheme", "ftp://h:1", "15s", "must start with http:// or https://"},
		{"no host", "http://", "15s", "has no host"},
		{"userinfo", "http://u:p@h:1", "15s", "must not carry credentials"},
		{"query", "http://h:1/?x=1", "15s", "must not have a query or fragment"},
		{"fragment", "http://h:1/#f", "15s", "must not have a query or fragment"},
		{"path", "http://h:1/api", "15s", "must not have a path"},
		{"timeout absent", "http://h:1", "", "go.analytics.timeout must be > 0 when go.analytics.url is set"},
		{"timeout zero", "http://h:1", "0s", "go.analytics.timeout must be > 0 when go.analytics.url is set"},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			extra := "\n[go.analytics]\nurl=\"" + tc.url + "\"\n"
			if tc.timeout != "" {
				extra += "timeout=\"" + tc.timeout + "\"\n"
			}
			_, err := Load(writeConfig(t, validTOML+extra))
			if err == nil {
				t.Fatal("expected error")
			}
			if !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error %q does not mention %q", err, tc.wantErr)
			}
			if !strings.Contains(err.Error(), "go.analytics.") {
				t.Fatalf("error %q does not name the go.analytics key", err)
			}
		})
	}
	// C4 negative: the duration format has no sign, so decoding refuses it.
	extra := "\n[go.analytics]\nurl=\"http://h:1\"\ntimeout=\"-1s\"\n"
	if _, err := Load(writeConfig(t, validTOML+extra)); err == nil || !strings.Contains(err.Error(), "invalid duration") {
		t.Fatalf("negative timeout: err = %v", err)
	}
	// Credentials in the url must not be echoed, like minio.public_url.
	extra = "\n[go.analytics]\nurl=\"http://u:s3cr3t@h:1\"\ntimeout=\"15s\"\n"
	if _, err := Load(writeConfig(t, validTOML+extra)); err == nil || strings.Contains(err.Error(), "s3cr3t") {
		t.Fatalf("userinfo url: err = %v", err)
	}
}

// config.recipe-b.toml mirrors compose outside the recipe keys (analytics test R1), so its center
// proxy settings match compose too.
func TestRecipeBConfigAnalytics(t *testing.T) {
	cfg, err := Load(filepath.Join("..", "..", "..", "..", "deploy", "config.recipe-b.toml"))
	if err != nil {
		t.Fatal(err)
	}
	want := AnalyticsConfig{URL: "http://analytics:8090", Timeout: Duration(15 * time.Second)}
	if cfg.Go.Analytics != want {
		t.Errorf("go.analytics = %+v; want %+v", cfg.Go.Analytics, want)
	}
}
