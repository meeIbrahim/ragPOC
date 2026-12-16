"""The committed gRPC stubs import cleanly and carry the Phase 1 fields (PRD 4.4)."""

from generated import rag_pb2, rag_pb2_grpc


def test_the_grpc_module_imports_the_messages_from_the_generated_package():
    # protoc's default `from rag.v1 import rag_pb2` would resolve to this service's `rag` package.
    assert rag_pb2_grpc.rag__pb2 is rag_pb2


def test_requests_carry_document_ids():
    for message in (rag_pb2.AskRequest, rag_pb2.AskStreamRequest):
        request = message(query="q", document_ids=["a" * 64])
        assert list(request.document_ids) == ["a" * 64]


def test_source_carries_filename():
    source = rag_pb2.Source(document_id="h", snippet="s", similarity_score=0.5, filename="guide.md")
    assert source.filename == "guide.md"


def test_the_service_keeps_its_full_name():
    assert rag_pb2.DESCRIPTOR.services_by_name["RagEngineService"].full_name == "rag.v1.RagEngineService"


# Slice 1a recipe contract (rag-eval PRD rev 3.1, S23, section 6.4; spec recipe-contract-proto).


def _enum_values(enum_name):
    return {v.name: v.number for v in rag_pb2.DESCRIPTOR.enum_types_by_name[enum_name].values}


def test_T1_the_service_offers_retrieve_and_index_status_next_to_ask():
    methods = rag_pb2.DESCRIPTOR.services_by_name["RagEngineService"].methods_by_name
    shapes = {name: (m.input_type.name, m.output_type.name, m.server_streaming) for name, m in methods.items()}
    assert shapes == {
        "Ask": ("AskRequest", "AskResponse", False),
        "AskStream": ("AskStreamRequest", "AskStreamResponse", True),
        "Retrieve": ("RetrieveRequest", "RetrieveResponse", False),
        "IndexStatus": ("IndexStatusRequest", "IndexStatusResponse", False),
    }


def test_T2_namespace_is_unspecified_user_eval():
    assert _enum_values("Namespace") == {"NAMESPACE_UNSPECIFIED": 0, "NAMESPACE_USER": 1, "NAMESPACE_EVAL": 2}


def test_T3_ask_requests_carry_namespace_as_field_5_defaulting_to_unspecified():
    for message in (rag_pb2.AskRequest, rag_pb2.AskStreamRequest):
        field = message.DESCRIPTOR.fields_by_name["namespace"]
        assert field.number == 5
        assert field.enum_type.name == "Namespace"
        # A caller built before the field existed (center before feature 3) sends nothing: user.
        assert message(query="q").namespace == rag_pb2.NAMESPACE_UNSPECIFIED


def test_T4_retrieve_messages_round_trip():
    request = rag_pb2.RetrieveRequest(query="q", k=10, namespace=rag_pb2.NAMESPACE_EVAL, min_score=0.25)
    assert rag_pb2.RetrieveRequest.FromString(request.SerializeToString()) == request
    response = rag_pb2.RetrieveResponse(
        hits=[
            rag_pb2.RetrieveHit(rank=1, text="best chunk", doc_hash="a" * 64, score=0.75),
            rag_pb2.RetrieveHit(rank=2, text="next chunk", doc_hash="b" * 64, score=0.5),
        ]
    )
    decoded = rag_pb2.RetrieveResponse.FromString(response.SerializeToString())
    assert [(h.rank, h.text, h.doc_hash, h.score) for h in decoded.hits] == [
        (1, "best chunk", "a" * 64, 0.75),
        (2, "next chunk", "b" * 64, 0.5),
    ]


def test_T5_index_status_messages_round_trip_with_failure_details():
    assert _enum_values("DocumentStatus") == {
        "DOCUMENT_STATUS_UNSPECIFIED": 0,
        "DOCUMENT_STATUS_INDEXED": 1,
        "DOCUMENT_STATUS_FAILED": 2,
        "DOCUMENT_STATUS_NOT_INDEXED": 3,
    }
    request = rag_pb2.IndexStatusRequest(namespace=rag_pb2.NAMESPACE_EVAL, hashes=["a" * 64, "b" * 64])
    assert rag_pb2.IndexStatusRequest.FromString(request.SerializeToString()) == request
    response = rag_pb2.IndexStatusResponse(
        fingerprint="9c2e41b07d3a",
        documents=[
            rag_pb2.DocumentState(hash="a" * 64, status=rag_pb2.DOCUMENT_STATUS_INDEXED),
            rag_pb2.DocumentState(
                hash="b" * 64,
                status=rag_pb2.DOCUMENT_STATUS_FAILED,
                attempts=2,
                reason="DEPENDENCY_UNAVAILABLE",
                retryable=True,
            ),
        ],
    )
    assert rag_pb2.IndexStatusResponse.FromString(response.SerializeToString()) == response


def test_T6_an_unknown_namespace_number_survives_decoding():
    # proto3 enums are open: rejecting it is the handler's job (INVALID_ARGUMENT), not the decoder's.
    wire = rag_pb2.RetrieveRequest(query="q", k=1, namespace=7).SerializeToString()
    assert rag_pb2.RetrieveRequest.FromString(wire).namespace == 7


def test_the_new_messages_keep_their_field_numbers():
    # buf breaking only guards fields already on main; pin the slice 1a numbers before they freeze.
    expected = {
        "RetrieveRequest": {"query": 1, "k": 2, "namespace": 3, "min_score": 4},
        "RetrieveResponse": {"hits": 1},
        "RetrieveHit": {"rank": 1, "text": 2, "doc_hash": 3, "score": 4},
        "IndexStatusRequest": {"namespace": 1, "hashes": 2},
        "IndexStatusResponse": {"fingerprint": 1, "documents": 2},
        "DocumentState": {"hash": 1, "status": 2, "attempts": 3, "reason": 4, "retryable": 5},
    }
    actual = {
        name: {f.name: f.number for f in rag_pb2.DESCRIPTOR.message_types_by_name[name].fields} for name in expected
    }
    assert actual == expected
