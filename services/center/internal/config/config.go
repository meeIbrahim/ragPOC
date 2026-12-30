// Package config loads the shared config.toml settings for the center service.
package config

import (
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/BurntSushi/toml"
)

type Config struct {
	Minio     MinioConfig     `toml:"minio"`
	SQLite    SQLiteConfig    `toml:"sqlite"`
	Qdrant    QdrantConfig    `toml:"qdrant"`
	Ollama    OllamaConfig    `toml:"ollama"`
	RAGGRPC   RAGGRPCConfig   `toml:"rag_grpc"`
	RAG       RAGConfig       `toml:"rag"`
	Redis     RedisConfig     `toml:"redis"`
	Ingestion IngestionConfig `toml:"ingestion"`
	Go        GoConfig        `toml:"go"`

	// UnknownKeys lists keys in the file that Go does not model, such as ones only the Python
	// service reads. They do not fail Load, so the callers log them to make a typo visible.
	UnknownKeys []string `toml:"-"`

	// staleCollectionKey is set by Load when the file still has [rag].collection, which the
	// decoder no longer models.
	staleCollectionKey bool
}

// durationPattern is the one duration grammar both services accept: an integer and a single
// unit. It is deliberately narrower than time.ParseDuration (no compound, decimal, negative or
// sub-second values) so the Python reader can match it exactly. The shared test vectors in
// contracts/config/duration_vectors.json pin it.
var durationPattern = regexp.MustCompile(`^[0-9]{1,6}(s|m|h)$`)

// maxPort is the largest TCP port. The Python reader enforces the same bound.
const maxPort = 65535

// Duration is a time.Duration written in config.toml as a string such as "15m".
type Duration time.Duration

func (d *Duration) UnmarshalText(text []byte) error {
	if !durationPattern.Match(text) {
		return fmt.Errorf(`invalid duration %q: want an integer and one unit (s, m or h), e.g. "15m"`, text)
	}
	v, err := time.ParseDuration(string(text))
	if err != nil {
		return fmt.Errorf("invalid duration %q: %w", text, err)
	}
	*d = Duration(v)
	return nil
}

func (d Duration) Std() time.Duration {
	return time.Duration(d)
}

type MinioConfig struct {
	URL string `toml:"url"`
	// PublicURL is where browsers reach MinIO. It only signs presigned PUT URLs; Go never dials
	// it, so in compose it can be a host address the container cannot reach.
	PublicURL       string `toml:"public_url"`
	AccessKey       string `toml:"access_key"`
	SecretKey       string `toml:"secret_key"`
	UploadBucket    string `toml:"upload_bucket"`
	IngestionBucket string `toml:"ingestion_bucket"`
}

type SQLiteConfig struct {
	Dir string `toml:"dir"`
}

type QdrantConfig struct {
	URL string `toml:"url"`
}

// OllamaConfig is read only by the Python RAG service. Go models it so the shared file has no
// unknown keys; it is not validated here.
type OllamaConfig struct {
	URL string `toml:"url"`
}

type RAGGRPCConfig struct {
	// Host is where Go dials rag.server: localhost on the host dev loop, rag-server in compose.
	Host string `toml:"host"`
	Port int    `toml:"port"`
	// MaxWorkers is the Python gRPC server's thread pool size. Not used or validated by Go.
	MaxWorkers int `toml:"max_workers"`
}

type RAGConfig struct {
	CollectionPrefix string `toml:"collection_prefix"`
	EmbeddingModel   string `toml:"embedding_model"`
	EmbeddingDim     int    `toml:"embedding_dim"`
	LLMModel         string `toml:"llm_model"`
	TopK             int    `toml:"top_k"`
	ChunkSize        int    `toml:"chunk_size"`
	ChunkOverlap     int    `toml:"chunk_overlap"`
	// CallTimeout bounds each external call the RAG service makes (MinIO, Ollama, Qdrant, Groq).
	CallTimeout Duration `toml:"call_timeout"`

	// Query limits. Python enforces them on every ask; POST /ask checks them too, so bad input
	// gets an HTTP 400 before a stream starts.
	MaxQueryChars  int `toml:"max_query_chars"`
	MaxDocumentIDs int `toml:"max_document_ids"`

	// Read only by the Python RAG service (retrieval, embedding and generation). Go models them
	// so the shared file has no unknown keys; it does not use or validate them.
	MaxK             int     `toml:"max_k"`
	MinScore         float64 `toml:"min_score"`
	EmbedBatchSize   int     `toml:"embed_batch_size"`
	QueryInstruction string  `toml:"query_instruction"`
	ReasoningEffort  string  `toml:"reasoning_effort"`
	SystemPrompt     string  `toml:"system_prompt"`

	Consumer RAGConsumerConfig `toml:"consumer"`
}

// RAGConsumerConfig is the Python ingest consumer's tuning. Go does not run it but validates
// the shared file at startup, so a bad timing combination fails fast in either service.
type RAGConsumerConfig struct {
	JobTimeout          Duration `toml:"job_timeout"`
	WatchdogGrace       Duration `toml:"watchdog_grace"`
	MinIdle             Duration `toml:"min_idle"`
	RecoveryInterval    Duration `toml:"recovery_interval"`
	PoisonThreshold     int      `toml:"poison_threshold"`
	ConsumerCleanupIdle Duration `toml:"consumer_cleanup_idle"`
	// Python-only: the ingest size cap and the fault-runbook marker. Not validated by Go.
	MaxFileBytes      int64 `toml:"max_file_bytes"`
	AllowSkipDimCheck bool  `toml:"allow_skip_dim_check"`
}

type RedisConfig struct {
	Host          string `toml:"host"`
	Port          int    `toml:"port"`
	Stream        string `toml:"stream"`
	ConsumerGroup string `toml:"consumer_group"`
	// StreamMaxLen caps the stream length (entries). XADD trims the oldest entries beyond it,
	// whether or not a consumer has read them, so size it above the worst-case backlog.
	StreamMaxLen        int64  `toml:"stream_max_len"`
	StatusStream        string `toml:"status_stream"`
	StatusConsumerGroup string `toml:"status_consumer_group"`
}

type IngestionConfig struct {
	// MaxAttempts is how many times one document is ingested before it is marked FAILED.
	// It is independent of the outbox and hash worker retry limits ([go.outbox] and
	// [go.hashing] max_retries).
	MaxAttempts       int      `toml:"max_attempts"`
	AllowedExtensions []string `toml:"allowed_extensions"`
}

type GoConfig struct {
	Port           int                  `toml:"port"`
	SQLiteDir      string               `toml:"sqlite_dir"`
	Ask            AskConfig            `toml:"ask"`
	Documents      DocumentsConfig      `toml:"documents"`
	UI             UIConfig             `toml:"ui"`
	Analytics      AnalyticsConfig      `toml:"analytics"`
	StatusConsumer StatusConsumerConfig `toml:"status_consumer"`
	Hashing        WorkerConfig         `toml:"hashing"`
	Outbox         OutboxConfig         `toml:"outbox"`
}

type AskConfig struct {
	// Deadline bounds one whole AskStream: retrieval plus the full streamed answer. Each
	// external call inside it is bounded by [rag].call_timeout, so it must be longer.
	Deadline Duration `toml:"deadline"`
}

type DocumentsConfig struct {
	// MaxEntries caps GET /documents; past it the response says truncated.
	MaxEntries int `toml:"max_entries"`
}

type UIConfig struct {
	// StaticDir is the built web UI, served at /. Empty means no UI is served. A relative path
	// resolves against the process's working directory, not the config file's. Load does not
	// stat it: the API checks the folder at startup (webui.CheckDir).
	StaticDir string `toml:"static_dir"`
}

// AnalyticsConfig is the upstream behind center's /eval/* proxy.
type AnalyticsConfig struct {
	// URL is the analytics API base, for example http://127.0.0.1:8090. Empty means not
	// configured: /eval/* stays mounted and answers 503, with no outbound connection.
	URL string `toml:"url"`
	// Timeout bounds the wait for analytics' response headers; past it /eval/* answers 504.
	// Ignored when URL is empty.
	Timeout Duration `toml:"timeout"`
}

// WorkerConfig tunes a polling worker pool and its recovery sweep ([go.hashing], [go.outbox]).
type WorkerConfig struct {
	Interval         Duration `toml:"interval"`
	BatchSize        int      `toml:"batch_size"`
	JobTimeout       Duration `toml:"job_timeout"`
	MaxRetries       int      `toml:"max_retries"`
	RecoveryInterval Duration `toml:"recovery_interval"`
	// StaleThreshold must exceed JobTimeout, so a live claim is never recovered.
	StaleThreshold Duration `toml:"stale_threshold"`
}

type OutboxConfig struct {
	WorkerConfig
	SchemaVersion int `toml:"schema_version"`
}

type StatusConsumerConfig struct {
	EntryTimeout        Duration `toml:"entry_timeout"`
	MinIdle             Duration `toml:"min_idle"`
	RecoveryInterval    Duration `toml:"recovery_interval"`
	PoisonThreshold     int      `toml:"poison_threshold"`
	ConsumerCleanupIdle Duration `toml:"consumer_cleanup_idle"`
}

// Load reads, parses and validates the TOML config file at path.
func Load(path string) (*Config, error) {
	var cfg Config
	md, err := toml.DecodeFile(path, &cfg)
	if err != nil {
		return nil, fmt.Errorf("config: load %s: %w", path, err)
	}
	for _, key := range md.Undecoded() {
		cfg.UnknownKeys = append(cfg.UnknownKeys, key.String())
	}
	cfg.staleCollectionKey = md.IsDefined("rag", "collection")
	if err := cfg.Validate(); err != nil {
		return nil, fmt.Errorf("config: %s: %w", path, err)
	}
	return &cfg, nil
}

// Validate rejects combinations that would make the stream consumers misbehave.
func (c *Config) Validate() error {
	var problems []string
	add := func(format string, args ...any) { problems = append(problems, fmt.Sprintf(format, args...)) }

	// Keys Go itself reads. A missing or misspelled key decodes to a zero value and would
	// otherwise fail late and vaguely (for example XADD into a stream named "").
	for _, f := range []struct{ name, v string }{
		{"minio.url", c.Minio.URL},
		{"minio.access_key", c.Minio.AccessKey},
		{"minio.secret_key", c.Minio.SecretKey},
		{"minio.upload_bucket", c.Minio.UploadBucket},
		{"minio.ingestion_bucket", c.Minio.IngestionBucket},
		{"redis.host", c.Redis.Host},
		{"rag_grpc.host", c.RAGGRPC.Host},
		{"redis.stream", c.Redis.Stream},
		{"go.sqlite_dir", c.Go.SQLiteDir},
	} {
		if f.v == "" {
			add("%s must not be empty", f.name)
		}
	}
	if c.Redis.Port < 1 || c.Redis.Port > maxPort {
		add("redis.port must be between 1 and %d", maxPort)
	}
	if c.Redis.StreamMaxLen <= 0 {
		add("redis.stream_max_len must be > 0")
	}

	// Renamed keys ([server] -> [rag_grpc], rag.model -> embedding_model) decode to zero values
	// from a stale file, so require them explicitly.
	if c.RAGGRPC.Port < 1 || c.RAGGRPC.Port > maxPort {
		add("rag_grpc.port must be between 1 and %d", maxPort)
	}
	if c.Go.Port < 1 || c.Go.Port > maxPort {
		add("go.port must be between 1 and %d", maxPort)
	}
	if c.RAG.CollectionPrefix == "" {
		add("rag.collection_prefix must not be empty")
	}
	if c.staleCollectionKey {
		add("rag.collection was renamed: rename rag.collection to rag.collection_prefix")
	}
	if c.RAG.EmbeddingModel == "" {
		add("rag.embedding_model must not be empty")
	}
	if c.RAG.CallTimeout <= 0 {
		add("rag.call_timeout must be > 0")
	}
	if c.RAG.MaxQueryChars < 1 {
		add("rag.max_query_chars must be >= 1")
	}
	if c.RAG.MaxDocumentIDs < 1 {
		add("rag.max_document_ids must be >= 1")
	}
	if err := checkPublicURL(c.Minio.PublicURL); err != nil {
		add("minio.public_url %v", err)
	}
	if a := c.Go.Analytics; a.URL != "" {
		if err := checkBaseURL(a.URL); err != nil {
			add("go.analytics.url %v", err)
		}
		if a.Timeout <= 0 {
			add("go.analytics.timeout must be > 0 when go.analytics.url is set")
		}
	}
	if c.Go.Documents.MaxEntries < 1 {
		add("go.documents.max_entries must be >= 1")
	}
	if c.Go.Ask.Deadline <= 0 {
		add("go.ask.deadline must be > 0")
	} else if c.Go.Ask.Deadline <= c.RAG.CallTimeout {
		add("go.ask.deadline (%v) must exceed rag.call_timeout (%v)", c.Go.Ask.Deadline.Std(), c.RAG.CallTimeout.Std())
	}

	rc := c.RAG.Consumer
	for _, f := range []struct {
		name string
		d    Duration
	}{
		{"rag.consumer.job_timeout", rc.JobTimeout},
		{"rag.consumer.watchdog_grace", rc.WatchdogGrace},
		{"rag.consumer.min_idle", rc.MinIdle},
		{"rag.consumer.recovery_interval", rc.RecoveryInterval},
		{"rag.consumer.consumer_cleanup_idle", rc.ConsumerCleanupIdle},
	} {
		if f.d <= 0 {
			add("%s must be > 0", f.name)
		}
	}
	if rc.PoisonThreshold < 1 {
		add("rag.consumer.poison_threshold must be >= 1")
	}
	// A live job must never look idle enough to be reclaimed by XAUTOCLAIM.
	if rc.JobTimeout+rc.WatchdogGrace >= rc.MinIdle {
		add("rag.consumer.min_idle (%v) must exceed job_timeout + watchdog_grace (%v)",
			rc.MinIdle.Std(), (rc.JobTimeout + rc.WatchdogGrace).Std())
	}
	// A consumer still running a job must not be deleted as idle.
	if rc.ConsumerCleanupIdle <= rc.JobTimeout {
		add("rag.consumer.consumer_cleanup_idle (%v) must exceed job_timeout (%v)",
			rc.ConsumerCleanupIdle.Std(), rc.JobTimeout.Std())
	}

	sc := c.Go.StatusConsumer
	for _, f := range []struct {
		name string
		d    Duration
	}{
		{"go.status_consumer.entry_timeout", sc.EntryTimeout},
		{"go.status_consumer.min_idle", sc.MinIdle},
		{"go.status_consumer.recovery_interval", sc.RecoveryInterval},
		{"go.status_consumer.consumer_cleanup_idle", sc.ConsumerCleanupIdle},
	} {
		if f.d <= 0 {
			add("%s must be > 0", f.name)
		}
	}
	if sc.PoisonThreshold < 1 {
		add("go.status_consumer.poison_threshold must be >= 1")
	}

	validateWorker("go.hashing", c.Go.Hashing, add)
	validateWorker("go.outbox", c.Go.Outbox.WorkerConfig, add)
	if c.Go.Outbox.SchemaVersion < 1 {
		add("go.outbox.schema_version must be >= 1")
	}

	if c.Ingestion.MaxAttempts < 1 {
		add("ingestion.max_attempts must be >= 1")
	}
	if len(c.Ingestion.AllowedExtensions) == 0 {
		add("ingestion.allowed_extensions must not be empty")
	}
	for _, ext := range c.Ingestion.AllowedExtensions {
		// The upload check matches filepath.Ext, which is only the text after the last dot,
		// so ".tar.gz" or an entry with whitespace could never match.
		if !strings.HasPrefix(ext, ".") || len(ext) < 2 || strings.ContainsAny(ext[1:], "./\\ \t") {
			add("ingestion.allowed_extensions entry %q must be one extension such as \".pdf\"", ext)
		}
	}

	if c.Redis.StatusStream == "" {
		add("redis.status_stream must not be empty")
	}
	if c.Redis.StatusConsumerGroup == "" {
		add("redis.status_consumer_group must not be empty")
	}

	if len(problems) > 0 {
		return fmt.Errorf("invalid config: %s", strings.Join(problems, "; "))
	}
	return nil
}

// validateWorker checks one [go.hashing] or [go.outbox] table. A zero interval would panic the
// worker's ticker, and a job that can outlive the stale threshold gets recovered while it runs.
func validateWorker(table string, w WorkerConfig, add func(format string, args ...any)) {
	for _, f := range []struct {
		name string
		d    Duration
	}{
		{"interval", w.Interval},
		{"job_timeout", w.JobTimeout},
		{"recovery_interval", w.RecoveryInterval},
		{"stale_threshold", w.StaleThreshold},
	} {
		if f.d <= 0 {
			add("%s.%s must be > 0", table, f.name)
		}
	}
	if w.BatchSize < 1 {
		add("%s.batch_size must be >= 1", table)
	}
	if w.MaxRetries < 1 {
		add("%s.max_retries must be >= 1", table)
	}
	if w.StaleThreshold > 0 && w.JobTimeout >= w.StaleThreshold {
		add("%s.stale_threshold (%v) must exceed job_timeout (%v)", table, w.StaleThreshold.Std(), w.JobTimeout.Std())
	}
}

// checkPublicURL accepts only a scheme, host and optional port: presigned URLs are built on it,
// so anything more would end up in every upload_url.
func checkPublicURL(raw string) error {
	if raw == "" {
		return fmt.Errorf("must not be empty")
	}
	return checkBaseURL(raw)
}

// checkBaseURL accepts an absolute http(s) URL with a host and nothing after it but an optional
// "/": no credentials, path, query or fragment.
func checkBaseURL(raw string) error {
	// The value may hold the MinIO keys by mistake, so no message echoes it raw: a parse error
	// (which quotes the input) and userinfo are reported without the value. u.Redacted() would
	// still show the username, which for MinIO is the access key.
	u, err := url.Parse(raw)
	if err != nil {
		return fmt.Errorf("is not a valid URL")
	}
	if u.User != nil {
		return fmt.Errorf("must not carry credentials (user:password@)")
	}
	shown := u.String()
	switch {
	case u.Scheme != "http" && u.Scheme != "https":
		return fmt.Errorf("%q must start with http:// or https://", shown)
	case u.Hostname() == "":
		return fmt.Errorf("%q has no host", shown)
	case u.Path != "" && u.Path != "/":
		return fmt.Errorf("%q must not have a path", shown)
	case u.RawQuery != "" || u.ForceQuery || u.Fragment != "":
		return fmt.Errorf("%q must not have a query or fragment", shown)
	}
	return nil
}
