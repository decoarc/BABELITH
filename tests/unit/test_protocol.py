import pytest

from babelith.engines.protocol import PROTOCOL_VERSION, Message, ProtocolError, decode, encode


def test_roundtrip_unicode() -> None:
    m = Message(protocol_version=1, request_id="r1", type="request", payload={"t": "明暗 ação"})
    line = encode(m)
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    assert decode(line) == m
    assert PROTOCOL_VERSION == 1


@pytest.mark.parametrize(
    "bad",
    [
        b"Loading model...\n",
        b'{"type":"bogus"}\n',
        b"{}\n",
        b'{"protocol_version":2,"request_id":null,"type":"ready","payload":{}}\n',
        b'{"protocol_version":1,"request_id":null,"type":"ready","payload":{}}',  # sem \n
        b'{"protocol_version":1,"request_id":null,"type":"ready","payload":{},"x":1}\n',
        b"\xff\xfe\n",
    ],
)
def test_decode_rejects(bad: bytes) -> None:
    with pytest.raises(ProtocolError) as e:
        decode(bad)
    assert len(e.value.line_preview) <= 200
