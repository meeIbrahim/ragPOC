from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Namespace(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    NAMESPACE_UNSPECIFIED: _ClassVar[Namespace]
    NAMESPACE_USER: _ClassVar[Namespace]
    NAMESPACE_EVAL: _ClassVar[Namespace]

class DocumentStatus(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    DOCUMENT_STATUS_UNSPECIFIED: _ClassVar[DocumentStatus]
    DOCUMENT_STATUS_INDEXED: _ClassVar[DocumentStatus]
    DOCUMENT_STATUS_FAILED: _ClassVar[DocumentStatus]
    DOCUMENT_STATUS_NOT_INDEXED: _ClassVar[DocumentStatus]
NAMESPACE_UNSPECIFIED: Namespace
NAMESPACE_USER: Namespace
NAMESPACE_EVAL: Namespace
DOCUMENT_STATUS_UNSPECIFIED: DocumentStatus
DOCUMENT_STATUS_INDEXED: DocumentStatus
DOCUMENT_STATUS_FAILED: DocumentStatus
DOCUMENT_STATUS_NOT_INDEXED: DocumentStatus

class AskRequest(_message.Message):
    __slots__ = ("query", "user_id", "chat_history", "document_ids", "namespace")
    QUERY_FIELD_NUMBER: _ClassVar[int]
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    CHAT_HISTORY_FIELD_NUMBER: _ClassVar[int]
    DOCUMENT_IDS_FIELD_NUMBER: _ClassVar[int]
    NAMESPACE_FIELD_NUMBER: _ClassVar[int]
    query: str
    user_id: str
    chat_history: _containers.RepeatedScalarFieldContainer[str]
    document_ids: _containers.RepeatedScalarFieldContainer[str]
    namespace: Namespace
    def __init__(self, query: _Optional[str] = ..., user_id: _Optional[str] = ..., chat_history: _Optional[_Iterable[str]] = ..., document_ids: _Optional[_Iterable[str]] = ..., namespace: _Optional[_Union[Namespace, str]] = ...) -> None: ...

class AskResponse(_message.Message):
    __slots__ = ("answer", "context_used")
    ANSWER_FIELD_NUMBER: _ClassVar[int]
    CONTEXT_USED_FIELD_NUMBER: _ClassVar[int]
    answer: str
    context_used: _containers.RepeatedCompositeFieldContainer[Source]
    def __init__(self, answer: _Optional[str] = ..., context_used: _Optional[_Iterable[_Union[Source, _Mapping]]] = ...) -> None: ...

class AskStreamRequest(_message.Message):
    __slots__ = ("query", "user_id", "chat_history", "document_ids", "namespace")
    QUERY_FIELD_NUMBER: _ClassVar[int]
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    CHAT_HISTORY_FIELD_NUMBER: _ClassVar[int]
    DOCUMENT_IDS_FIELD_NUMBER: _ClassVar[int]
    NAMESPACE_FIELD_NUMBER: _ClassVar[int]
    query: str
    user_id: str
    chat_history: _containers.RepeatedScalarFieldContainer[str]
    document_ids: _containers.RepeatedScalarFieldContainer[str]
    namespace: Namespace
    def __init__(self, query: _Optional[str] = ..., user_id: _Optional[str] = ..., chat_history: _Optional[_Iterable[str]] = ..., document_ids: _Optional[_Iterable[str]] = ..., namespace: _Optional[_Union[Namespace, str]] = ...) -> None: ...

class AskStreamResponse(_message.Message):
    __slots__ = ("answer", "context_used")
    ANSWER_FIELD_NUMBER: _ClassVar[int]
    CONTEXT_USED_FIELD_NUMBER: _ClassVar[int]
    answer: str
    context_used: _containers.RepeatedCompositeFieldContainer[Source]
    def __init__(self, answer: _Optional[str] = ..., context_used: _Optional[_Iterable[_Union[Source, _Mapping]]] = ...) -> None: ...

class Source(_message.Message):
    __slots__ = ("document_id", "snippet", "similarity_score", "filename")
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    SNIPPET_FIELD_NUMBER: _ClassVar[int]
    SIMILARITY_SCORE_FIELD_NUMBER: _ClassVar[int]
    FILENAME_FIELD_NUMBER: _ClassVar[int]
    document_id: str
    snippet: str
    similarity_score: float
    filename: str
    def __init__(self, document_id: _Optional[str] = ..., snippet: _Optional[str] = ..., similarity_score: _Optional[float] = ..., filename: _Optional[str] = ...) -> None: ...

class RetrieveRequest(_message.Message):
    __slots__ = ("query", "k", "namespace", "min_score")
    QUERY_FIELD_NUMBER: _ClassVar[int]
    K_FIELD_NUMBER: _ClassVar[int]
    NAMESPACE_FIELD_NUMBER: _ClassVar[int]
    MIN_SCORE_FIELD_NUMBER: _ClassVar[int]
    query: str
    k: int
    namespace: Namespace
    min_score: float
    def __init__(self, query: _Optional[str] = ..., k: _Optional[int] = ..., namespace: _Optional[_Union[Namespace, str]] = ..., min_score: _Optional[float] = ...) -> None: ...

class RetrieveResponse(_message.Message):
    __slots__ = ("hits",)
    HITS_FIELD_NUMBER: _ClassVar[int]
    hits: _containers.RepeatedCompositeFieldContainer[RetrieveHit]
    def __init__(self, hits: _Optional[_Iterable[_Union[RetrieveHit, _Mapping]]] = ...) -> None: ...

class RetrieveHit(_message.Message):
    __slots__ = ("rank", "text", "doc_hash", "score")
    RANK_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    DOC_HASH_FIELD_NUMBER: _ClassVar[int]
    SCORE_FIELD_NUMBER: _ClassVar[int]
    rank: int
    text: str
    doc_hash: str
    score: float
    def __init__(self, rank: _Optional[int] = ..., text: _Optional[str] = ..., doc_hash: _Optional[str] = ..., score: _Optional[float] = ...) -> None: ...

class IndexStatusRequest(_message.Message):
    __slots__ = ("namespace", "hashes")
    NAMESPACE_FIELD_NUMBER: _ClassVar[int]
    HASHES_FIELD_NUMBER: _ClassVar[int]
    namespace: Namespace
    hashes: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, namespace: _Optional[_Union[Namespace, str]] = ..., hashes: _Optional[_Iterable[str]] = ...) -> None: ...

class IndexStatusResponse(_message.Message):
    __slots__ = ("fingerprint", "documents")
    FINGERPRINT_FIELD_NUMBER: _ClassVar[int]
    DOCUMENTS_FIELD_NUMBER: _ClassVar[int]
    fingerprint: str
    documents: _containers.RepeatedCompositeFieldContainer[DocumentState]
    def __init__(self, fingerprint: _Optional[str] = ..., documents: _Optional[_Iterable[_Union[DocumentState, _Mapping]]] = ...) -> None: ...

class DocumentState(_message.Message):
    __slots__ = ("hash", "status", "attempts", "reason", "retryable")
    HASH_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    ATTEMPTS_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    RETRYABLE_FIELD_NUMBER: _ClassVar[int]
    hash: str
    status: DocumentStatus
    attempts: int
    reason: str
    retryable: bool
    def __init__(self, hash: _Optional[str] = ..., status: _Optional[_Union[DocumentStatus, str]] = ..., attempts: _Optional[int] = ..., reason: _Optional[str] = ..., retryable: _Optional[bool] = ...) -> None: ...
