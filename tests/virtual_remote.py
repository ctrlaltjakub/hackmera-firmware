"""Camera LCD + buttons over the real ARM control pipe, using an in-memory card overlay."""
import struct
import sys
from virtual_usb import checksum, RESET, COMPLETE

POWER, SHUTTER, UP, DOWN, PLAY = range(5)


def begin(run, ep):
    assert ep.read(0xc0,0x55,1) is None  # ordinary storage never exposes the LCD
    assert run(ord("R"),0)==1
    assert ep.event(RESET)==COMPLETE
    assert ep.read(0x80,6,0x302,0x409,255)[2:].decode("utf-16le")=="Hackmera Remote"
    assert ep.read(0x80,6,0x200,n=255)[9:]==bytes([9,4,0,0,0,255,72,1,0])
    assert ep.read(0xc0,0x55,1) is None
    assert ep.write(0,5,45) and ep.write(0,9,1)
    assert ep.read(0xa1,0xfe,n=1) is None and not ep.write(0x21,0xff)
    assert ep.read(0xc0,0x48,1) is None and ep.read(0xc0,0x49,1) is None
    assert not ep.write(0x40,0x54,1,0,bytes(32))
    assert ep.read(0xc0,0x56,0,0,512) is None


def info(ep):
    b=ep.read(0xc0,0x55,1)
    assert b and b[:4]==b"HMR1" and b[60:]==checksum(b[:60])
    assert struct.unpack_from("<3H",b,16)==(1,160,80) and b[34]==3
    return b


def number(b):
    return int.from_bytes(b[8:10],"little")


def key(b,button,held=False):
    serial=struct.unpack_from("<I",b,28)[0]+1
    msg=b"HMK1"+b[4:12]+struct.pack("<IBBBB",serial,button,held,b[22],0)
    return msg+checksum(msg)


def commit(ep,msg):
    return ep.write(0x40,0x57,1,0,msg)


def check(unit,run,ep):
    begin(run,ep)
    def event(k,arg=0):
        return run(ord(k),arg)
    def pixels():
        return bytes(unit.mem_read(event("L"),25600))
    def compare(b,expected):
        n=number(b)
        assert ep.read(0xc0,0x56,n,50,512) is None
        assert ep.read(0xc0,0x56,n,0,511) is None
        data=b"".join(ep.read(0xc0,0x56,n,i,512) for i in range(50))
        assert data==expected and checksum(data)==b[12:16]
    def tap(button,mode,held=False,code=2):
        before=info(ep)
        assert before[23]==0
        gesture=key(before,button,held)
        assert commit(ep,gesture) and not commit(ep,gesture)
        assert ep.read(0xc0,0x56,number(before),0,512) is None
        assert info(ep)[32]==1
        assert event("J")==mode
        after=info(ep)
        assert (after[22],after[32])==(mode,code), after.hex()
        return after

    b=info(ep)
    assert b[22:24]==bytes([2,0]) and event("N")==1
    old=pixels()
    assert event("B",UP)==2 and pixels()!=old
    compare(b,old)  # all 50 pages come from one snapshot even if the screen moved
    assert commit(ep,key(b,SHUTTER)) and event("J")==2 and info(ep)[32]==3
    assert event("B",DOWN)==2
    b=info(ep)
    gesture=key(b,SHUTTER)
    assert event("J",1600<<8)==2
    assert commit(ep,gesture) and event("J")==2 and info(ep)[32]==4
    b=info(ep)
    assert not commit(ep,gesture)
    for wrong in (4,8,12,16,17,18,19,20):
        bad=bytearray(key(b,SHUTTER))
        bad[wrong]^=128
        if wrong<20:
            bad[20:]=checksum(bad[:20])
        assert not commit(ep,bytes(bad))
    assert commit(ep,key(b,SHUTTER))
    assert event("J",1<<UP)==2
    assert info(ep)[32]==3
    for _ in range(3): event("J")
    b=info(ep)
    assert commit(ep,key(b,SHUTTER))
    assert ep.event(RESET)==COMPLETE and ep.write(0,9,1)
    assert event("J")==2 and info(ep)[32]==4
    tap(SHUTTER,3)
    assert event("F",1)==1
    compare(info(ep),pixels())
    tap(PLAY,3,True)
    tap(UP,11,True)
    tap(SHUTTER,3)
    tap(SHUTTER,3)
    assert event("N")==2
    tap(PLAY,6)
    compare(info(ep),pixels())
    tap(PLAY,12,True)
    tap(SHUTTER,13)
    tap(DOWN,13)
    tap(SHUTTER,13,code=5)
    tap(PLAY,13,code=5)
    assert event("N")==2
    assert event("B",SHUTTER)==6 and event("N")==1
    assert info(ep)[23]==1  # physical deletion queued a fresh playback load
    assert event('J')==6
    tap(POWER,3)
    tap(POWER,2)
    tap(DOWN,2)
    tap(SHUTTER,4)
    tap(SHUTTER,5)
    assert event("F")==1
    tap(SHUTTER,4)
    assert event("N")==2
    b=info(ep)
    assert commit(ep,key(b,SHUTTER))
    assert event("Z")==1 and event("J")==4 and event("N")==2
    assert event("B",POWER)==2
    print("PASS  ARM remote, LCD pages, live preview, shutter + video on local card, physical priority, local confirmation, stale commands, bus reset and cable loss")


def bridge(unit,run,ep):
    begin(run,ep)
    from virtual_jpeg import Encoder
    encoder=Encoder(unit,run(ord("s"),0),photo=True)
    src=sys.stdin.buffer
    dst=sys.stdout.buffer
    serial=0
    while packet:=src.read(7):
        op,value,index,size=struct.unpack(">BHHH",packet)
        assert (op,size) in ((0x55,64),(0x56,512),(0x57,24))
        if op==0x57:
            data=src.read(size)
            ok=ep.write(0x40,op,value,index,data)
            if ok:
                if data[18]==3 and data[16]==SHUTTER:
                    encoder.configure(0)
                    before=run(ord("N"),0)
                mode=run(ord("J"),0)
                if data[18]==3 and data[16]==SHUTTER:
                    assert encoder.started and run(ord("N"),0)==before+1
                if mode==3:
                    serial+=1
                    assert run(ord("F"),serial)
                if mode==5:
                    assert run(ord("F"),0)
            reply=bytes([ok])
        else:
            reply=ep.read(0xc0,op,value,index,size)
            assert reply and len(reply)==size
            if op==0x55:
                assert reply[12:16]==checksum(bytes(unit.mem_read(run(ord("L"),0),25600)))
        dst.write(reply)
        dst.flush()
    assert run(ord("Z"),0)
