from pathlib import Path
import struct
import threading
import time

import sd_theme as sd
import pytest


def test_background_groups_and_stops(monkeypatch,tmp_path):
    packet = sd.PacedStream.AUD + b"\x10\0\0\1\x65" + bytes(50)
    asset = tmp_path/'loop.h264'
    asset.write_bytes(packet*6)
    sent = []
    done = threading.Event()
    def transfer(cmd,data=b"",**kwargs):
        if cmd == 121:
            assert kwargs['raw_reply']
            assert struct.unpack(">IB",kwargs['arguments']) == (len(data),0)
            sent.append(data.count(sd.PacedStream.AUD))
            if len(sent)>=3:
                done.set()
        elif cmd == 15:
            assert kwargs['arguments']==bytes([32])
        return bytes([cmd,200])+bytes(12)
    monkeypatch.setattr(sd,'_transfer',transfer)
    writes=[]
    monkeypatch.setattr(sd,'display_image',writes.append)
    player=sd.Player()
    try:
        for key in ['first','first','next']:
            assert player.present(asset,key,lambda:key,fps=32)
        assert writes==['first','next']
        stream=player.stream
        assert done.wait(2)
        assert sent[:3]==[4,2,4]
        assert stream.total>=6
    finally:
        player.suspend()
    assert not stream.worker.is_alive()
    assert stream.file.closed


def test_broken_video_releases_thread(monkeypatch,tmp_path):
    path=tmp_path/'broken.h264'
    path.write_bytes(b"\x00\x00\x00\x01\x67broken")
    monkeypatch.setattr(sd,'request',lambda *args,**kwargs:bytes(12))
    stream=sd.PacedStream(path,32)
    try:
        stream.pump()
        stream.worker.join(1)
        with pytest.raises(ValueError):
            stream.pump()
    finally:
        stream.close()


@pytest.mark.parametrize("flip",[True,False])
def test_transparent_plane_exact_roundtrip(flip):
    from PIL import Image,ImageDraw
    import io, reader
    im=Image.new('RGBA',(1920,480))
    draw=ImageDraw.Draw(im)
    for i in range(0,1920,17):
        draw.rectangle((i,i%409,i+6,i%409+45),fill=(i%256,56,173,(i*3)%256))
    data=reader.encode_overlay(im,flip)
    with Image.open(io.BytesIO(data)) as decoded:
        assert decoded.size==(480,1920)
        assert decoded.tobytes()==reader.wire_image(im,flip).tobytes()



def test_late_frame_recovery_is_bounded():
    s = sd.PacedStream.__new__(sd.PacedStream)
    s.fps = 32
    assert s.next_deadline(0, 4, .01) == .125
    assert s.next_deadline(0, 4, .18) == .125
    assert s.next_deadline(0, 4, 2) == 1.875
