"""Exercise the actual v008 calendar, RTC driver and USB setup dispatcher.
Only the device registers and scheduler lock are simulated. No hardware I/O.
"""
from datetime import datetime
import struct
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC


def test_clock(c, stock, base, stop, output):
    from test_live_id import check_usb
    from pack import fingerprint
    m=c.mu
    m.mem_map(0xc0050000,4096)
    before=c.get(0x6730)
    c.run(0x21624)
    c.put(0x11f7fc,0x120100)
    c.put(0x11fb28,1)
    c.put(0x1a2178,1100)
    c.put(0xff938,2460677)
    c.put(0xff93c,2460677)
    c.put(0x10b2ac,0)
    c.put(0x10b2b0,0)
    m.mem_write(0xffa15,bytes([2,0,2]))
    for addr,op in [(0x2e750,'LOCK'),(0x2e76c,'RELEASE'),(0x36214,'IRQ'),(0x323fc,'WAIT')]:
        c.stub(addr,op)
    c.stub(0x6d5c,'DC')
    c.dc=1
    bank=bytearray(6)
    writes=[]
    drop=False
    def io(uc,kind,addr,size,value,_):
        p=0xc0050000
        assert size==4
        if kind==UC_MEM_WRITE:
            assert addr in (p+4,p+8,p+12)
            if addr==p+12:
                reg=c.get(p+4)
                if value&1:
                    assert 0x10<=reg<=0x15
                    writes.append(reg)
                    if not drop:bank[reg-0x10]=c.get(p+8)
                else:
                    assert reg==0 or 0x30<=reg<=0x35
                    c.put(p+20,0 if not reg else bank[reg-0x30])
        elif addr==p+16:c.put(addr,1)
        elif addr==p+12:c.put(addr,0)
        else:assert addr==p+20,(hex(addr),hex(uc.reg_read(UC_ARM_REG_PC)))
    m.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,io,None,begin=0xc0050000,end=0xc0050fff)
    def cases(transfer):
        nonlocal drop
        def call(op=0x4b,arg=0x484d0001):
            response=transfer(0xc0,op,arg&65535,arg>>16,64)
            if not response:return None
            assert len(response)==64 and response[:4]==b'HLK1'
            words=struct.unpack('<16I',response)
            assert words[-1]==fingerprint(response[:60])
            return words
        def service(delta=4):
            c.put(0x1a2178,c.get(0x1a2178)+delta)
            assert c.run('usb_detect')==c.dc
        assert call()[12]==0
        service()
        assert call()[12]==1
        assert not call(0x4c,2366755200)
        assert not call(0x4d,1)
        a=call(0x4c,1)
        assert a[12:15]==(2,0,1)
        assert not call(0x4d,a[-1]^1)
        service(151)
        assert not call(0x4d,a[-1]) and not writes
        a=call(0x4c,3)
        assert call(0x4d,a[-1])[12]==3
        c.dc=0
        service()
        assert not writes
        c.dc=1
        service()
        assert call()[12]==4
        epoch=datetime(2025,1,1)
        examples=(datetime(2026,12,31,23,59,58),datetime(2028,2,29,1,2,3),
                  datetime(2099,12,31,23,59,59),datetime(2025,1,1),datetime(2027,3,1,12,34,56))
        for t in examples:
            n=int((t-epoch).total_seconds())
            initial=call()
            writes.clear()
            ask=call(0x4c,n)
            assert ask[12]==2 and ask[14]==n
            ack=call(0x4d,ask[-1])
            assert ack[12]==3 and not writes
            assert not call(0x4c,n) and not call(0x4d,ask[-1])
            assert call()[12]==3
            service()
            result=call()
            assert writes==list(range(0x10,0x16)),writes
            assert int.from_bytes(bank,'little')==n<<15,(t,bank)
            assert result[12:15]==(1,ask[-1],0),result
            assert result[6]==t.year+(t.month<<16)+(t.day<<24)
            # A clock transaction must never revive the cached connection level.
            assert result[7]==t.hour+(t.minute<<8)+(t.second<<16)+(255<<24)
            assert not call(0x4d,ask[-1])
            if t==examples[-1]:
                (output/'clock-link.bin').write_bytes(b''.join(
                    struct.pack('<16I',*v) for v in (initial,ask,ack,result)))
        drop=True
        last=call()[13]
        a=call(0x4c,1900)
        assert call(0x4d,a[-1])[12]==3
        service()
        assert call()[12:14]==(4,last)
        assert len([e for e in c.events if e[0]=='LOCK'])==len([e for e in c.events if e[0]=='RELEASE'])==12
        assert not c.open and c.card==c.saved
    check_usb(m,stock,'ok',base,0x7d0000,stop,None,before,cases)
    print("PASS  USB clock, native date setter, five dates, expired and dropped writes")
