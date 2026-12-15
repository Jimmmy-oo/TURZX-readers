import io
import struct
from unittest.mock import Mock
import queue
import time
import live_video as v


def test_access_unit_boundaries():
    class Tiny(io.BytesIO):
        def read1(self,n):
            return self.read(3)
    frames=[v.AUD+b"\x10\0\0\1\x65"+bytes([i])*7 for i in range(4)]
    assert list(v.units(Tiny(b"".join(frames))))==frames


def test_packet_sizes(monkeypatch):
    write=Mock(return_value=b"")
    monkeypatch.setattr(v,"_transfer",write)
    v.send(b"abcdefgh",3)
    assert [c.args for c in write.call_args_list]==[(121,b"abc"),(121,b"def"),(121,b"gh")]
    assert [struct.unpack(">IB",c.kwargs["arguments"]) for c in write.call_args_list]==[(3,0),(3,0),(2,0)]


def test_pacing_and_backpressure(monkeypatch):
    enc=Mock(error=None,inputs=queue.Queue(),outputs=queue.Queue())
    enc.proc.poll.return_value=None
    monkeypatch.setattr(v,"Encoder",lambda *a:enc)
    monkeypatch.setattr(v,"begin",lambda:1024)
    sent=[]
    monkeypatch.setattr(v,"send",lambda packet,limit:sent.append((packet,time.perf_counter())))
    depth=[5]
    monkeypatch.setattr(v,"request",lambda *a,**kw:bytes(8)+bytes(depth))
    video=v.Video(None,True)
    try:
        for i in range(3):
            video.push(i)
            enc.outputs.put(i)
        time.sleep(.04)
        assert not sent
        assert not video.slots.acquire(blocking=False)
        depth[0]=0
        video.reserve()
        video.push(3, reserved=True)
        enc.outputs.put(3)
        for _ in range(100):
            if len(sent)==4:
                break
            time.sleep(.01)
        assert [p for p,_ in sent]==list(range(4))
        assert sent[-1][1]-sent[0][1] >= .075
        assert v.FPS>=30
    finally:
        video.close()
    assert not video.sender.is_alive()
    enc.close.assert_called_once()
