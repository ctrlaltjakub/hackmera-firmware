"""Integration test: saved web configurations, local v008 reference, real compiled extension.
No camera access. Storage, sensor transfers, hardware and display I/O are virtual.
"""
from pathlib import Path
import struct,sys,os,hashlib
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_SP,UC_ARM_REG_LR,UC_ARM_REG_PC
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'firmware/tools'))
import fwaddrs
KIT=ROOT.parent/'build'/'hybrid'
PROFILE = sys.argv[1:] if __name__ == "__main__" else []
CANDIDATE = PROFILE == ["--candidate-remote"]
LEGACY = PROFILE == ["--legacy-033"]
REMOTE = not LEGACY
if LEGACY:
    OUTPUT = KIT/"legacy-033"
    MODULE = OUTPUT/"v008.arm"
    FIXTURE_ENV = "HYBRID_033_TEST_OUTPUT"
elif CANDIDATE:
    OUTPUT = KIT/"candidate"
    MODULE = KIT/"remote-candidate.lab"
    FIXTURE_ENV = "REMOTE_TEST_OUTPUT"
else:
    OUTPUT = KIT
    MODULE = KIT/"v008.arm"
    FIXTURE_ENV = "HYBRID_TEST_OUTPUT"
BASE=0x400000
STOP=0x7f0000
def u32(v):return struct.pack('<I',v)
def check(test,label):
    if not test:raise AssertionError(label)
def check_scrollbar(frame,at):
    """Verify the whole margin including arrow direction and both endpoints."""
    for y in range(80):
        pixels=struct.unpack_from('<6H',frame,320*y+308)
        expected=[0]*6
        if 8<=y<72:expected[2:4]=[0x528a]*2
        if 8+3*at<=y<21+3*at:expected[1:5]=[0xffff]*4
        if (at>0 and 2<=y<=4) or (at<17 and 75<=y<=77):
            i=min(y,79-y)-2
            expected[2-i:4+i]=[0xf609]*(2+2*i)
        assert list(pixels)==expected,(at,y,pixels)
class Camera:
    def __init__(self,target,stock,card,symbol_file=None,fault=None):
        self.target=target;self.ticks=100
        self.fw=f=fwaddrs.BUILDS[target]['addr']
        self.symbols={name:BASE+int(k,16) for k,_,name in (row.split() for row in (symbol_file or MODULE.with_suffix('.map')).read_text().splitlines())}
        self.mu=m=Uc(UC_ARCH_ARM,UC_MODE_ARM)
        m.mem_map(0,0x800000)
        m.mem_map(0xc0040000,4096)
        m.mem_map(0xd0000000,4096)
        m.mem_write(0xd0000068,u32(0x20))
        if REMOTE:
            # The remote also samples physical contact pins during local taps.
            m.mem_map(0xc0000000,4096)
            m.mem_write(0xc0000000,u32(28))
            m.mem_write(0xc0000040,u32(255))
        m.mem_write(0,stock[512:0x120000])
        self.card=card
        self.saved=card.copy()
        self.open={}
        self.events=[]
        self.io={}
        self.reg=lambda i:m.reg_read(UC_ARM_REG_R0+i)
        self.get=lambda a,n=4:int.from_bytes(m.mem_read(a,n),'little')
        self.put=lambda a,k:m.mem_write(a,u32(k))
        self.word=lambda name:self.get(self.symbols[name])
        for k in ('OPEN','READ','WRITE','CLOSE','MALLOC','FREE','SPRINTF','DELAY','TICKS','FINDFIRST','FSTAT','LSEEK','LED','PREVIEW_DRAW','SETTER','STOCK_OVERLAY','PHOTO_FINISH','PHOTO_SHUTTER','MKDIR','CARD_SYNC'):
            self.stub(f[k],k)
        for a,k in [(0x25990,'SEND'),(0x60690 if target=='v008' else 0x60a10,'BLOCKED'),(0x1e850,'AUDIO'),(0x8f308 if target=='v008' else 0x8f730,'POST')]:
            self.stub(a,k)
        for off in (4,6,8,12,14):m.mem_write(f['SOUND_TABLE']+off,bytes([off,0]))
        self.stub(0x14444,'STOCK_ICONS')
        self.alloc=BASE
        self.fault=fault
        self.page=1
        self.sensor_reads=[]
        self.put(0x1a8bdc+2*0x110+0x108,0x1a89fc)
        m.mem_write(0x10b4e7,bytes([2]))
        m.mem_write(0x1a89fc,bytes([0 if fault=='unmounted' else 2]))
        panel={'panel':0x9107,'unread':0,'floating':65535}.get(fault,0x9109)
        m.mem_write(0x107dfa,struct.pack('<H',panel))
        self.stub(0x2d85c,'SENSOR')
        self.stub(0x2d834,'PAGE')
        if fault=='bus':self.put(0x10846c,0)
        if fault=='function':self.put(0x2d790,0)
    # Keep the native cable stub and the direct contact reads in agreement.
    @property
    def dc(self):
        return (self.get(0xd0000068)>>2)&1
    @dc.setter
    def dc(self,value):
        self.put(0xd0000068,(self.get(0xd0000068)&~4)|(value<<2))
    def stub(self,a,k):
        self.io[a]=k
        self.mu.hook_add(UC_HOOK_CODE,self.trap,begin=a,end=a)
    def trap(self,m,pc,length,data):
        kind=self.io[pc]
        a,b,c,d=[self.reg(i) for i in range(4)]
        value=0
        def string(addr):return bytes(m.mem_read(addr,100)).split(b'\0')[0].decode('ascii')
        if kind=='CLOCK':m.mem_write(a,struct.pack('<7I',*self.clock))
        if kind=='NATIVE_OK':self.last_stock_id=self.get(a+14,2)
        if kind in ('SENSOR','PAGE'):
            assert a!=0x10846c and self.get(a+12)==128
            assert m.mem_read(a,12)==m.mem_read(0x10846c,12)
            if kind=='PAGE':
                assert b==0xfd and c in (0,1)
                if self.fault=='restore-page' and c==1:value=-1
                else:self.page=c
            else:
                self.sensor_reads.append(b)
                assert b==0xfd or (not self.page and b in (2,3))
                reply={0xfd:self.page,2:0x14,3:0x0a}[b]
                if self.fault=='sensor' and b==3:reply=0x0b
                if self.fault=='unstable' and b==2 and self.sensor_reads.count(2)==3:reply=0
                if self.fault=='no-reply':value=-1
                if self.fault=='panel-change' and b==3:m.mem_write(0x107dfa,bytes(2))
                m.mem_write(c,struct.pack('<H',reply))
        elif kind=='MALLOC':
            value=self.alloc
            self.alloc+=(a+31)&~31
            assert self.alloc<0x700000
        elif kind=='FINDFIRST':
            found=[p for p in self.card if p.startswith('JH_5408202505201029')]
            if found:m.mem_write(b+18,found[0].encode()+b'\0');value=81
            else:value=-1
        elif kind=='CARD_SYNC':
            assert a==2 and not self.open
            self.saved=self.card.copy()
            self.events.append((kind,a,self.word('busy')))
        elif kind=='FSTAT':
            if self.fault=='log-stat' and self.open[a][0]=='HACKLOG.TXT':value=-1
            else:self.put(b+4,len(self.card[self.open[a][0]]))
        elif kind=='LSEEK':
            assert b==c==0 and self.open[a][0]=='HACKLOG.TXT'
            if self.fault=='log-seek':value=-1
            else:self.open[a][1]=0
        elif kind=='NEW':
            name=string(a)[3:]
            if name in self.card:value=-1
            else:
                value=77
                self.card[name]=b''
                self.open[value]=[name,0]
        elif kind=='RETURN':value=a
        elif kind=='OPEN':
            name=string(a)[3:]
            if b==0x602:self.card[name]=b''
            if name in self.card:
                value=next(i for i in range(1,80) if i not in self.open)
                self.open[value]=[name,0]
            else:value=-1
        elif kind=='CLOSE':
            handle=self.open.pop(a,None)
            if handle and handle[0]=='HACKLOG.TXT' and self.fault=='log-close':value=-1
        elif kind in ('READ','WRITE'):
            name,p=self.open[a]
            if kind=='READ':
                if name=='HACKLOG.TXT' and not p:
                    if self.fault=='log-read':c-=1
                    if self.fault=='log-damaged':self.card[name]=self.card[name][:-1]+b'x'
                chunk=self.card[name][p:p+c];value=len(chunk)
                if value:m.mem_write(b,chunk)
            else:
                if self.fault=='short-state' and name.startswith('HMST'):c-=1
                if self.fault=='log-publish' and name=='HACKLOG.TXT' and c==1:c=0
                # A non-truncating open writes at the current position.
                self.card[name]=self.card[name][:p]+bytes(m.mem_read(b,c))+self.card[name][p+c:]
                value=c
            self.open[a][1]+=value
        elif kind=='SPRINTF':
            fmt=string(b)
            if 'RAW+JPEG' in fmt:text='Raw log'
            elif fmt.startswith('Link '):text=fmt%c
            elif fmt.startswith('Photo stamp '):text=fmt%c
            elif fmt.startswith('Mount '):text=fmt%(c,d,self.get(m.reg_read(UC_ARM_REG_SP)),self.get(m.reg_read(UC_ARM_REG_SP)+4))
            elif fmt.startswith('Ready. Films '):text=fmt%(c,d,self.get(m.reg_read(UC_ARM_REG_SP)))
            elif fmt.startswith('Sensor family '):text=fmt%(string(c),d)
            elif fmt.startswith('Volume '):text=fmt%(c,d)
            elif 'DNG' in fmt or fmt.startswith('Applied config '):text=fmt%c
            elif '%s' in fmt and 'Hackmera' in fmt:text=fmt%(string(c),string(d),BASE)
            elif '%s' in fmt:text=fmt.replace('%s',string(c),1)
            else:text=fmt
            m.mem_write(a,text.encode()+b'\0');value=len(text)
        elif kind=='TICKS':value=self.ticks
        elif kind=='DC':value=self.dc
        elif kind=='FRAME_SLOT':value=0x250000+16*sum(k=='POST' for k,a,b in self.events)
        else:self.events.append((kind,a,b))
        m.reg_write(UC_ARM_REG_R0,value&0xffffffff)
        m.reg_write(UC_ARM_REG_PC,m.reg_read(UC_ARM_REG_LR))
    def run(self,fn,*args,end=STOP,budget=15000000):
        m=self.mu
        p=self.symbols[fn] if isinstance(fn,str) else fn
        for i,k in enumerate(args):m.reg_write(UC_ARM_REG_R0+i,k)
        m.reg_write(UC_ARM_REG_SP,0x7d0000)
        m.reg_write(UC_ARM_REG_LR,STOP)
        try:m.emu_start(p,end,count=budget,timeout=45000000 if budget>=200000000 else 10000000)
        except Exception as e: print('PC',hex(m.reg_read(UC_ARM_REG_PC)),fn);raise
        check(m.reg_read(UC_ARM_REG_PC)==end,('timeout',fn,hex(m.reg_read(UC_ARM_REG_PC))))
        return self.reg(0)
    def key(self,screen,ticks,callback=0x78fc):
        self.put(self.get(0x7be4),screen);self.put(0x240000,ticks)
        self.events.clear();self.run(callback,0x240000)
        assert not self.get(0x240000,2)
        return [v for k,_,v in self.events if k=='SEND']
    def handle(self,msg,s=0x102):
        self.put(0x240000,msg)
        return self.run('handle',0x240000,s)
def startup_guard(stock,card):
    for fault in ('ok','key','usb','late','timeout','move','unmount','leave','no-drive'):
        c=Camera('v008',stock,dict(card))
        c.stub(0x6d5c,'DC')
        c.ticks=600 if fault=='late' else 150
        c.put(c.get(0x7be4),0x10d)
        c.mu.mem_write(0xffd01,bytes([1]))
        c.run(0x21624)
        c.run('boot_card',255 if fault=='no-drive' else 2)
        assert len([1 for k,a,b in c.events if k=='SEND' and b==0x70e3])==int(fault not in ('late','no-drive'))
        if fault=='key':c.handle(0x7003,0x10d)
        if fault=='leave':c.handle(0x703e,0x101)
        if fault=='unmount':c.handle(0x5014,0x10d)
        if fault=='usb':c.dc=1
        if fault=='timeout':c.ticks+=310
        if fault=='move':c.mu.mem_write(0xffd01,bytes([3]))
        assert c.handle(0x70e3,0x10d)==int(fault!='ok'),fault
        if fault=='ok':assert c.get(0x240000)==0x7001
        assert c.handle(0x70e3,0x10d)==1
        assert c.handle(0x70e3,0x102)==1
    print('PASS  Late startup is single-use, cancels for keys, USB, removal or timeout')

def log_failures(stock,card):
    """No publication after a failed close, validation, seek or final write."""
    name='HACKLOG.TXT'
    old=b'Hackmera 0.3.7-dev v008 at 002da828\r\nLink deadbeef.\r\nReady. Films 4.\r\n'.ljust(512)
    for fault in ('log-stat','log-close','log-read','log-damaged','log-seek','log-publish'):
        c=Camera('v008',stock,{**card,name:old},fault=fault)
        c.run(0x21624)
        assert not c.open and c.card[name]==c.saved[name]
        report=c.saved[name]
        if fault=='log-stat':
            assert report==old
        else:
            assert len(report)==512 and report.startswith(b'!ackmera ') and b'Ready.' in report
            assert report.endswith(b'x')==(fault=='log-damaged')
    # Exercise all 704 bytes of diagnostic capacity, including the last
    # readback block, without changing production formatting or settings.
    c=Camera('v008',stock,dict(card))
    c.run(0x21624)
    report=c.saved[name].ljust(702,b'x')+b'\r\n'
    c.mu.mem_write(c.symbols['log_buf'],report)
    c.put(c.symbols['log_len'],len(report))
    c.run('log_flush',1)
    c.run('hm_commit')
    assert not c.open and c.saved[name]==report
    print('PASS  Failed and damaged reports stay unpublished, full diagnostic capacity retained')

def shortcut_save(stock,card):
    """No exit callback is needed, even for an abrupt mode change."""
    exits=[0x7001,0x70e2,0x70e1,0x7063,0x7006,0x5014,None]
    for key in exits:
        c=Camera('v008',stock,dict(card))
        c.run(0x21624)
        c.run(0x220d8,2)
        assert c.handle(0x70e2)==1
        for _ in range(5):assert c.handle(0x7002)==1
        assert 'HMST1.DAT' not in c.card
        assert c.handle(0x7061)==1 and c.word('menu')==5
        assert c.saved['HMST1.DAT'][27]==3
        committed=dict(c.saved)
        if key is not None:
            c.handle(key)
            assert c.word('menu')==0xffffffff
        assert c.saved==committed and not c.open
        again=Camera('v008',stock,committed)
        again.run(0x21624)
        assert again.run(0x1f07c)==1 and again.get(again.symbols['state']+27,1)==3
    c.fault='short-state'
    assert c.handle(0x7061)==1
    assert len(c.saved['HMST0.DAT'])==27 and c.word('notice')
    assert c.saved['HMST1.DAT']==committed['HMST1.DAT']
    c.fault=None
    assert c.handle(0x7061)==1 and c.saved['HMST0.DAT'][27]==2
    assert c.saved['HMST1.DAT']==committed['HMST1.DAT']
    print('PASS  Shortcut autosave, seven exit paths and short write recovery')

def photo_stamp(cam):
    """Run the actual v008 photo stamp pipeline using synthetic font data.
    Check guards, date-only equivalence, time fields, and both pixel layouts."""
    m=cam.mu
    cam.stub(0x7d4,'CLOCK')
    font=0x220000
    cam.put(0x110e2c,font)
    for code in range(32,128):
        p=font+code*64
        cam.put(font+code*8-0x174,p)
        m.mem_write(p,bytes([0x80 | code,0x01])*24)
    frame=0x260000
    flag=cam.symbols['state']+27
    assert cam.get(flag,1)==0
    size=0x14ac2c
    def draw(width,height,packed,enabled,date=True):
        length=width*height*(4 if packed else 3)//2
        m.mem_write(frame-4,b'HEAD'+bytes(length)+b'TAIL')
        m.mem_write(0x1108ee,bytes([int(date)]))
        m.mem_write(flag,bytes([4 if enabled else 3]))
        m.mem_write(0x14a7b1,bytes([0x21 if packed else 0x22]))
        cam.put(size+4,width);cam.put(size+8,height);cam.put(size+20,frame)
        cam.run(0x6e0e8,0,0,0,0,size,int(date),end=0x6e120)
        assert m.mem_read(frame-4,4)==b'HEAD' and m.mem_read(frame+length,4)==b'TAIL'
        return m.mem_read(frame,length)
    for width,height in [(800,600),(960,720)]:
        for packed in [True,False]:
            for order in range(3):
                m.mem_write(0x11089c+0x53,bytes([order]))
                cam.clock=(56,34,12,28,12,2026,1)
                assert not any(draw(width,height,packed,True,False))
                date=draw(width,height,packed,False)
                full=draw(width,height,packed,True)
                assert any(date) and any(full) and date!=full
                y=552 if height==600 else 664
                pitch=width*(4 if packed else 3)//2
                assert not any(full[:pitch*y]) and not any(full[pitch*(y+24):])
                for i in range(24):
                    offset=pitch*(y+i-(i%2 if not packed else 0))+(2*width if not packed and i%2 else 0)
                    unit=2 if packed else 1
                    def row(data,left,n):
                        begin=offset+unit*left
                        return data[begin:begin+unit*n]
                    x=width-360
                    assert row(full,x,168)==row(date,616,168)
                    assert any(row(full,x+182,34)) and any(row(full,x+228,34)) and any(row(full,x+274,34))
                cam.clock=(0,0,0,28,12,2026,1)
                assert draw(width,height,packed,False)==date
                assert draw(width,height,packed,True)!=full
    m.mem_write(flag,bytes(1))
    m.mem_write(0x1108ee,bytes(1))
    print("Photo timestamp: 2 sizes x 2 pixel layouts x 3 date orders. Off, date only and date with clock passed.")

def idle_guard(stock,card):
    # A different scanner layout must leave the original disk and screen
    # paths intact. Never infer the idle counter address on another layout.
    for address in (0x7334,0x747c,0x756c,0x75c8):
        cam=Camera('v008',stock,dict(card))
        cam.put(address,cam.get(address)^1)
        before=(cam.get(0x36a00),cam.get(0x16368))
        cam.put(0x10cd88,737)
        cam.run(0x21624)
        log=cam.saved['HACKLOG.TXT']
        assert b'Remote available.' not in log and b'Ready. Films' in log
        assert (cam.get(0x36a00),cam.get(0x16368))==before
        assert cam.get(0x10cd88)==737
    print('PASS  changed scanner base, physical reset, counter and power paths leave Remote disabled')


def usb_status(stock,card):
    sys.path.insert(0,str(ROOT.parent/'migration'))
    from test_live_id import check_usb
    from pack import fingerprint
    for mode in ('usb taken','usb failed','cold','unsettled','differs','ok'):
        cam=Camera('v008',stock,dict(card))
        m=cam.mu
        before=cam.get(0x6730)
        cam.run(0x21624)
        log=cam.saved['HACKLOG.TXT']
        assert b'Link ' in log and cam.get(0x6730)!=before
        cam.clock=(58,59,23,31,12,2026,4)
        cam.stub(0x7d4,'CLOCK')
        cam.put(0x1a2178,1100)
        levels={'cold':[3,1,5], 'unsettled':[3,1,3], 'differs':[3,0,1]}
        m.mem_write(0xffa15,bytes(levels.get(mode,[2,0,2])))
        def assert_link(transfer):
            assert not transfer()
            for bad in ((0x40,0x4b),(0xc0,0x4b,0),(0xc0,0x4b,1,1),
                        (0xc0,0x4b,1,0x484d,63),(0xc0,0x4b,1,0x484d,65)):
                assert not transfer(*bad)
            assert transfer(0xa1,0xfe,0,0,1)==bytes(1)
            assert transfer(0xc0,0x4b)[31]==255
            if mode=='ok':
                cam.stub(0x6d5c,'DC')
                cam.dc=1
                cam.put(0x11fb28,1)
                def sample(count, tick, channel=1):
                    cam.put(0x1a2178,tick)
                    m.mem_write(0x10cd4a,struct.pack('<H',count*16+channel))
                    assert cam.run('usb_detect')==1
                    return transfer(0xc0,0x4b)[31]
                for i,n in enumerate([2480,2482,2478]):
                    assert sample(n,1220+30*i)==255
                assert sample(2480,1340)==2
            cam.put(0x1a2178,1400)
            reply=transfer(0xc0,0x4b)
            assert len(reply)==64 and reply[:4]==b'HLK1'
            words=struct.unpack('<16I',reply)
            assert words[1]==0x140a9109 and words[2]==(0x30f if REMOTE else 0x303)
            assert words[3]==struct.unpack_from('<I',card['HACKMERA.DAT'],4)[0]
            assert words[4] and b'Link %08x.'%words[4] in log
            assert words[5]==1400 and words[10]==1100
            assert reply[24:32]==struct.pack('<H6B',2026,12,31,23,59,58,255 if mode in levels else 2)
            assert words[15]==fingerprint(reply[:60])
            assert transfer(0xc0,0x4b)==reply
            if REMOTE:
                for bad in ((0x40,0x4b,2),(0xc0,0x4b,2,1),(0xc0,0x4b,2,0x484d,63),
                            (0xc0,0x4b,2,0x484d,65),(0xc0,0x4b,3,1),(0xc0,0x4b,4)):
                    assert not transfer(*bad)
                stats=transfer(0xc0,0x4b,3)
                if mode=='ok':
                    assert len(stats)==64 and stats[:4]==b'HFM1'
                    assert stats[4:12]==reply[16:20]+reply[8:12]
                    assert fingerprint(stats[:60])==int.from_bytes(stats[60:], 'little')
                else:
                    assert not stats
                trace=transfer(0xc0,0x4b,2)
                assert len(trace)==64 and trace[:4]==b'HPR2'
                assert fingerprint(trace[:60])==int.from_bytes(trace[60:], 'little')
                assert transfer(0xc0,0x4b)==reply
            else:
                assert not transfer(0xc0,0x4b,2)
            if mode=='ok':
                assert sample(2480,1550)==255  # repeated stale conversion
                assert sample(2479,1580,2)==255  # wrong channel
                for level,value in enumerate([2080,2250,2480,2710]):
                    for i in range(4):
                        assert sample(value+i%2,1600+level*200+i*50)==(255 if i<3 else level)
                assert sample(0,2351)==255
                for n in range(4): assert sample(2700+n,2400+195*n)==255
                for n in range(4): assert sample(2700+n,3200+25*n)==(255 if n<3 else 3)
                assert sample(2702,3276,2)==255
                cam.put(0x11fb28,0)
                assert sample(2710,3300)==255
            m.mem_write(0x107dfa,bytes(2))
            assert not transfer(0xc0,0x4b)
            if mode=='ok': (OUTPUT/'status.bin').write_bytes(reply)
        check_usb(m,stock,mode,BASE,0x7d0000,STOP,None,before,assert_link)
        assert not cam.open and set(cam.saved)==set(card)|{'HACKLOG.TXT'}
    from clock_link import test_clock
    test_clock(Camera('v008',stock,dict(card)),stock,BASE,STOP,OUTPUT)
    print('PASS  Hybrid status, busy and unavailable USB callbacks, disk passthrough')

def exercise(reference,exercise):
    target='v008'
    module=MODULE.read_bytes()
    if REMOTE:
        assert hashlib.sha256(module).hexdigest()=="afb9213ea84fe125b22b9a963c027c004a44f8db85ce9ef2ee3953300a424633"
    if CANDIDATE:
        assert module==(KIT/"v008.arm").read_bytes()
    loader=(KIT/'loader.arm').read_bytes()
    mode='exercise' if exercise else 'normal'
    fixture=Path(__file__).parent/'fixtures'/f'web-{mode}.cfg'
    card={'HACK.BIN':module, 'HACKMERA.DAT':fixture.read_bytes()}
    # Reference builds stay in memory. An Android package can be supplied
    # instead to exercise the exact bytes produced on the phone.
    original=reference.read_bytes()[:0x169000]
    assert hashlib.sha256(original).hexdigest()=='5b352e46f1f52175cb4da2278be8db32ecc36be4943424d58cfd8e2cc9c4386f'
    image=bytearray(original)
    image[0x21824:0x218d0]=loader
    image[0x218d0:0x218dc]=b'202612250101'
    image[0x1fae8:0x1faec]=u32(0xe1a00000)
    if exercise:image[0x63bc:0x63c0]=u32(0xe3a00001)
    stock=bytes(image)
    if FIXTURE_ENV in os.environ:
        phone=Path(os.environ[FIXTURE_ENV])
        assert stock==(phone/f'{mode}.image').read_bytes()
        assert original==(phone/'restore.image').read_bytes()
        assert module==(phone/'extension.arm').read_bytes()
        assert card['HACKMERA.DAT']==(phone/f'{mode}.cfg').read_bytes()
        stamped=dict(card)
        stamped['HACKMERA.DAT']=(phone/f'{mode}-time.cfg').read_bytes()
        first=Camera(target,stock,stamped)
        first.run(0x21624)
        assert first.get(first.symbols['state']+27,1)==4 and first.run(0x1f07c)==1
        first.put(0x210100+14,0xe5)
        first.run('date_ok',0x210100,1,0,0)
        assert first.get(first.symbols['state']+27,1)==2 and first.run(0x1f07c)==0
        second=Camera(target,stock,dict(first.card))
        second.run(0x21624)
        assert second.get(second.symbols['state']+27,1)==2 and second.run(0x1f07c)==0
        assert first.card['HACKMERA.DAT']==stamped['HACKMERA.DAT']
    cam=Camera(target,stock,dict(card)); m=cam.mu
    # Run the native drive geometry routine on a mounted FAT32 volume.
    drive=cam.get(0xe15cc if target=='v008' else 0xe19f4)+2*0x60
    cam.put(cam.get(cam.fw['CARD_GEOMETRY']+0x6c)+2*0x110+0x108,drive)
    m.mem_write(drive,struct.pack('<BBHH',2,0,512,63))
    cam.put(drive+0x34,900000)
    # Mount and UI notification are separate stock tasks. At loader entry
    # the drive is available but the UI can still report "no card".
    cam.run(0x220d8,255)
    check(cam.run(0x3064,0,0,0,0,0,0,cam.get(0x2170),end=0x3074)==0,'loader')
    assert cam.get(cam.get(0x31ac),1)==2 and cam.run(0x21ea0)==255
    cam.run(0x30a4,end=0x30ac)
    cam.run(0x220d8,2)
    assert [r for r in cam.sensor_reads if r!=0xfd]==[2,3,3,2,2,3] and cam.page==1
    check(b'Ready' in cam.card['HACKLOG.TXT'],cam.card['HACKLOG.TXT'])
    applied=struct.unpack_from('<I',card['HACKMERA.DAT'],4)[0]
    assert b'Ready. Films 4. RAW support 1. Startup %d.'%int(exercise) in cam.saved['HACKLOG.TXT']
    assert b'Sensor family SP140A. Deferred power sound %d.'%int(exercise) in cam.saved['HACKLOG.TXT']
    assert b'Applied config %08x.'%applied in cam.saved['HACKLOG.TXT']
    assert b'Volume 900000 clusters of 32768 bytes.' in cam.saved['HACKLOG.TXT'],cam.saved['HACKLOG.TXT']
    assert cam.get(cam.symbols['state']+26,1)==(target=='v008')
    assert cam.get(cam.symbols['state']+23,1)==(exercise and target=='v008')
    assert (b'Remote available.' in cam.saved['HACKLOG.TXT']) == REMOTE
    # Config, grade workspace, RAW log, display slots and the FAT comparison page with readback.
    extra = 8864+2880+12*112+((3*25616+1024+31)&~31)+33824 if REMOTE else 0
    check(cam.run(0x21624)==0 and cam.alloc==BASE+65536+extra,'once')
    assert cam.get(0x6514)==(0x102 if exercise else 0x10d)
    if exercise:
        startup_guard(stock,card)
        cam.run(0x6378)
        assert ('AUDIO',2,cam.get(0x6514)) in cam.events or any(e[:2]==('AUDIO',2) for e in cam.events)
        assert cam.get(cam.fw['SOUND_TABLE']+14,2)==65535
    if not exercise:
        if REMOTE:
            idle_guard(stock,card)
            log_failures(stock,card)
        shortcut_save(stock,card)
        photo_stamp(cam)
        usb_status(stock,card)
    # Page 1 and Format retain their native draw and OK handlers. All
    # other rows can be changed without entering Photo or arming USB.
    ui=cam.get(0x16ff4)
    cam.put(ui+24,0x210000);cam.put(0x210000,0x300000)
    # Use the real built-in photo toggle and confirm that it updates the
    # shortcut and card. Preserve the separate video preference.
    cam.put(0x210100+14,0x90)
    m.mem_write(0x1108ee,bytes(1))
    video=cam.run(0x1f054)
    for expected in [1,0]:
        assert cam.run('date_ok',0x210100,1,0,0)==255
        assert cam.run(0x1f07c)==expected and cam.run(0x1f054)==video
        assert cam.get(cam.symbols['state']+27,1)==2+expected
    cam.stub(0x17404,'NATIVE_DRAW');cam.stub(0x19270,'NATIVE_OK')
    cam.put(cam.get(0x7be4),0x10d)
    ids=m.mem_read(cam.get(0x1a56c),18)
    assert ids[:6]==bytes.fromhex('90918d8e8f92') and ids[17]==0x38
    for i,ident in enumerate(ids):
        cam.events.clear()
        cam.put(0x210080,i)
        m.mem_write(0x300000-4,b'HEAD'+bytes(25600)+b'TAIL')
        cam.run('date_page',0x10d,0x210100,0x210080)
        assert cam.get(cam.get(0x16ff0)+1,1)==18
        assert m.mem_read(0x300000-4,4)==b'HEAD' and m.mem_read(0x300000+25600,4)==b'TAIL'
        custom=6<=i<17
        frame=m.mem_read(0x300000,25600)
        check_scrollbar(frame,i)
        assert any(any(frame[y*320:y*320+308]) for y in range(80))==custom
        cam.put(0x210100+14,ident)
        for _ in range(3 if i in (6,9,11) else 2 if custom else 1):
            result=cam.run('date_ok',0x210100,1,0,0)
            if custom:assert result==255
        assert bool([e for e in cam.events if e[0]=='NATIVE_OK'])!=custom
        assert bool([e for e in cam.events if e[0]=='NATIVE_DRAW'])!=custom
    assert cam.get(cam.symbols['state']+23,1)==(exercise and target=='v008')
    # Nonzero back buffer offset, invalid saved cursor, and a patterned
    # background on both native pages. Only the six rightmost columns change.
    cam.put(0x210004,0x10000)
    for i in [0,5,17,255]:
        cam.put(0x210080,i)
        m.mem_write(0x310000-4,b'HEAD'+b'AB'*12800+b'TAIL')
        cam.run('date_page',0x10d,0x210100,0x210080)
        frame=m.mem_read(0x310000,25600)
        check_scrollbar(frame,i if i<18 else 0)
        assert all(frame[y*320:y*320+308]==b'AB'*154 for y in range(80))
        assert m.mem_read(0x310000-4,4)==b'HEAD' and m.mem_read(0x310000+25600,4)==b'TAIL'
    cam.put(0x210004,0)
    # Drive the reference firmware's actual cursor and OK dispatch. Stub
    # only display calls and stop at the original date / format handlers.
    for address in [0x17000,0x17070,0x1f60c,0x4ac,0xf0a24,0xf0a60]:
        cam.stub(address,'DISPLAY')
    cam.put(cam.get(0x1a574),0x10d)
    row,option=0x218000,0x218020
    cam.put(row,0);cam.put(option,255);cam.put(0x7d0000,0)
    cam.run(0x17900,0x10d,0,row)
    assert cam.get(cam.get(0x16ff0)+1,1)==18
    for pos in range(1,19):
        cam.run(0x1a03c,row,option,0x7002,0x10d)
        assert cam.get(row,1)==pos%18,(pos,cam.get(row,1))
        check_scrollbar(m.mem_read(0x300000,25600),pos%18)
        if 5<=pos<=17:
            initial_bytes=m.mem_read(cam.symbols['state']+20,8)
            for _ in range(3 if pos in (6,9,11) else 2 if pos not in (5,17) else 1):
                cam.events.clear()
                previous=cam.get(cam.symbols['state']+12)
                cam.run(0x1a260,row,option,0x10d,0)
                if pos in (5,17):
                    assert cam.last_stock_id==(0x92 if pos==5 else 0x38)
                    assert any(e[0]=='NATIVE_OK' for e in cam.events)
                    cam.put(option,255)
                else:
                    locked=pos==12 and cam.get(0x61bc)!=0xe3a00001
                    assert cam.get(cam.symbols['state']+12)==previous+int(not locked),pos
                    if locked:assert not any(e[0]=='CARD_SYNC' for e in cam.events)
                    assert cam.get(option,1)==255
                    assert not any(e[0]=='NATIVE_OK' for e in cam.events)
            assert m.mem_read(cam.symbols['state']+20,8)==initial_bytes
    cam.run(0x1a03c,row,option,0x7003,0x10d)
    assert cam.get(row,1)==17
    for s,k in [(0x102,0x70e1),(0x101,0x70e1),(0x10d,0x70e1),(0x104,0x7008)]:
        check(cam.key(s,48)==[k],(hex(s),cam.events))
    assert cam.key(0x102,4)==[0x7061]
    assert cam.key(0x102,48,0x778c)==[0x70e2]
    assert cam.key(0x102,48,0x7834)==[0x7064]
    assert cam.handle(0x70e1,0x10d)==0 and cam.get(0x240000)==0x7001
    cam.run('enter')
    assert cam.word('menu')==0
    # A complete round trip through every row using only arrows cannot edit
    # a preference. Play changes just the selected item. Shutter closes.
    prior=bytes(m.mem_read(cam.symbols['state'],28))
    for k in (0x7003,0x7002):
        for j in range(1,12):
            assert cam.handle(k)==1
            assert cam.word('menu')==(j if k==0x7002 else -j)%11
            assert m.mem_read(cam.symbols['state'],28)==prior
    assert cam.handle(0x7003)==1 and cam.word('menu')==10
    assert cam.handle(0x7061)==1 and cam.get(cam.symbols['state']+24,1)==prior[24]^16
    assert cam.handle(0x7061)==1 and cam.get(cam.symbols['state']+24,1)==prior[24]
    for _ in range(5):assert cam.handle(0x7003)==1
    assert cam.word('menu')==5
    for stamp in [3,4,2]:
        assert cam.handle(0x7061)==1 and cam.word('menu')==5
        assert cam.get(cam.symbols['state']+27,1)==stamp and cam.run(0x1f07c)==int(stamp!=2)
    assert cam.handle(0x7001)==1 and cam.word('menu')==0xffffffff
    assert cam.handle(0x7061)==0
    assert b'Mount ' in cam.saved['HACKLOG.TXT']
    before=cam.get(cam.symbols['state']+21,1)
    assert cam.handle(0x70e1)==1
    assert cam.get(cam.symbols['state']+21,1)==(before+1)%3
    for mode in range(3):
        m.mem_write(cam.symbols['state']+21,bytes([mode]))
        for dark in range(2):
            cam.put(0x210000,dark)
            assert cam.run('decide',0x210000)==[dark,1,0][mode]
    for name in ('up','down'):
        expected=0
        for _ in range(15 if exercise else 16):
            expected=(expected+(1 if name=='up' else -1))%16
            if exercise and expected==1:expected=2 if name=='up' else 0
            cam.run(name)
            assert cam.word('active')==expected and cam.get(cam.fw['MODE_BYTE'],1)==(expected if expected<12 else 0)
    cam.run('down')
    assert cam.word('active')==15
    cam2=Camera(target,stock,dict(cam.card));cam2.run(0x21624)
    assert cam2.word('active')==15
    assert cam.run('raw_probe_hooked')==(target=='v008')
    if target=='v008':
        cam.stub(0x6d5c,'DC')
        assert cam.get(0x7a20)!=0xebfffccd
        cam.put(cam.symbols['menu'],1)
        if not exercise:assert cam.handle(0x7061)==1
        assert cam.handle(0x7061)==1 and cam.word('usb_shot')==1
        assert cam.handle(0x7001)==1
        cam.dc=1
        assert cam.run('usb_detect')==0
        # Run the actual cable debounce logic in the stock firmware.
        ctrl=cam.get(0x7a24+8-0x6f8)
        for i in range(20):cam.run(0x7a18,end=0x7a70)
        assert cam.get(ctrl+0x64)==0
        cam.put(cam.symbols['busy'],1)
        cam.ticks+=10000
        assert cam.run('usb_detect')==0
        cam.put(cam.symbols['busy'],0)
        cam.run('usb_saved')
        cam.ticks+=49;assert cam.run('usb_detect')==0
        cam.ticks+=1;assert cam.run('usb_detect')==1
        for i in range(20):cam.run(0x7a18,end=0x7a70)
        assert cam.get(ctrl+0x64)==1 and cam.word('usb_shot')==0
        cam.run('usb_arm',1);assert cam.word('usb_shot')==0
        cam.dc=0;cam.run('usb_arm',1)
        cam.dc=1;cam.ticks+=9001;assert cam.run('usb_detect')==1 and cam.word('usb_shot')==0
    m.mem_write(0x300000,b'\x80'*720000+b'END')
    cam.run('capture',0x300000,800,600,budget=200000000)
    assert m.mem_read(0x300000,4)!=b'\x80'*4 and m.mem_read(0x300000+720000,3)==b'END'
    # Sidecar metadata works independently of DNG capture.
    m.mem_write(cam.fw['PHOTO_PATH'],b'C:\\DCIM\\PICT0072.jpg\0')
    cam.card['DCIM\\PICT0072.jpg']=bytes(19234)
    cam.ticks=1200
    m.mem_write(cam.get(0x7344)+5,b'\x02')
    if target=='v008':cam.run('record_start',1077)
    cam.run('finish',0,0)
    assert cam.events[-1]==('CARD_SYNC',2,1) and cam.word('busy')==0
    rec=cam.saved['HMETA\\PICT0072.HMR']
    assert len(rec)==100 and rec[:4]==b'HMR1' and rec[16]==15
    assert rec[20:30]==b'AFTER DARK' and rec[96]==2 and rec[97]==int(target[1:])
    assert int.from_bytes(rec[8:12],'little')==19234
    assert int.from_bytes(rec[98:100],'little')==(123 if target=='v008' else 0)
    # A missing card or unexpected native call site must disable the flush.
    before=len(cam.events)
    m.mem_write(cam.fw['CARD_STATE']+4,b'\xff')
    cam.run('hm_commit')
    m.mem_write(cam.fw['CARD_STATE']+4,b'\0')
    instruction=cam.get(0x1d2d8)
    cam.put(0x1d2d8,0)
    cam.run('hm_commit')
    cam.put(0x1d2d8,instruction)
    assert len(cam.events)==before
    cam.run('record_select',0,800)
    m.mem_write(cam.fw['PHOTO_PATH'],b'C:\\DCIM\\PICT0073.jpg\0')
    cam.run('finish',0,0)
    assert 'HMETA\\PICT0073.HMR' not in cam.saved
    assert b'Ready.' in cam.saved['HACKLOG.TXT'] and b'failed at JPEG open' in cam.saved['HACKLOG.TXT']
    # The warning covers the middle of the viewfinder for 90 display frames.
    # It expires on draws, independently of the clock-based selector label.
    assert cam.word('notice')==90
    cam.put(cam.symbols['menu'],0xffffffff)
    for _ in range(90):cam.run('hm_hud',0x300000)
    assert cam.word('notice')==0
    for k in range(-1,11):
        cam.put(cam.symbols['menu'],k&0xffffffff)
        m.mem_write(0x300000-4,b'HEAD'+bytes(25600)+b'TAIL')
        cam.run('hm_screen',0x300000,1,2,3)
        cam.run('hm_hud',0x300000)
        assert m.mem_read(0x300000-4,4)==b'HEAD' and m.mem_read(0x300000+25600,4)==b'TAIL'
        assert any(m.mem_read(0x300000,25600))
        if k>=0:assert cam.get(0x300000+320*79,2)==0xf609
    # Protect every stock pixel in the right gutter, occupied rows in the
    # left gutter and all of the viewfinder once the transient label fades.
    cam.put(cam.symbols['menu'],0xffffffff)
    cam.ticks+=300
    for flash in range(3):
        m.mem_write(cam.symbols['state']+21,bytes([flash]))
        cam.run('hm_hud',0x300000)
        cam.ticks+=300
        gutter=b''.join((bytes(32)+b'X'*16 if 56<=y<72 else b'X'*48 if y<13 or y>=65 else bytes(48))+b'P'*224+b'R'*48 for y in range(80))
        m.mem_write(0x300000,gutter);cam.run('hm_hud',0x300000)
        final=m.mem_read(0x300000,25600)
        assert all(final[i]==v for i,v in enumerate(gutter) if v)
        icon=b''.join(final[y*320:y*320+32] for y in range(56,72))
        assert icon==card['HACKMERA.DAT'][32+3*552+40:32+4*552]
        assert final!=gutter
    restore='JH_5408202505201029_0852C329.bin'
    for fault in ('panel','panel-change','unread','floating','bus','function','unmounted',
                  'sensor','unstable','no-reply','restore-page'):
        tmp={**card,restore:original}
        c=Camera(target,stock,tmp,fault=fault)
        assert c.run(0x21624)==0 and c.card==c.saved and not c.open, fault
        assert c.get(0x216ac)==0xe3a00000 and c.get(0x7984)==0xea000018, fault
        if fault in ('panel','unread','floating','bus','function','unmounted'):
            assert not c.sensor_reads, fault
        if fault!='restore-page':assert c.page==1, fault
    print('PASS 11 simulated identity faults blocked before restore, settings or card writes')
    for test in ('missing','truncated','corrupt','bad-config','wrong-id','damaged-restore','wrong-restore','short-restore','restore'):
        tmp=dict(card)
        if test=='missing':del tmp['HACK.BIN']
        if test=='truncated':tmp['HACK.BIN']=tmp['HACK.BIN'][:1024]
        if test=='corrupt':tmp['HACK.BIN']=tmp['HACK.BIN'][:600]+b'BAD!'+tmp['HACK.BIN'][604:]
        if test=='bad-config':tmp['HACKMERA.DAT']=tmp['HACKMERA.DAT'][:-1]
        if test.endswith('restore'):
            tmp.pop('HACKMERA.DAT',None)
            data=bytearray(original)
            if test=='damaged-restore':
                data[400],data[899]=data[899],data[400]
                if data==original:data[0]^=1
            if test=='wrong-restore':
                data[0x200+0xDE760]^=1
            if test=='short-restore':data=data[:-512]
            tmp[restore]=bytes(data)
        c=Camera(target,stock,tmp)
        if test=='wrong-id':c.put(fwaddrs.BUILDS[target]['id'][0],0)
        check(c.run(0x21624,budget=40000000)==(1 if test=='restore' else 0),test)
        assert c.get(0x6514)==0x10d and c.get(0x7984)==0xea000018
    print('PASS',target,'custom settings' if exercise else 'defaults','loader, fallback, settings, keys, flash, all looks, JPEG hook, LCD bounds, restore',flush=True)

if __name__=='__main__':
    if not __debug__:raise SystemExit('Run tests with assertions enabled')
    if PROFILE and not (CANDIDATE or LEGACY):
        raise SystemExit("Expected --candidate-remote, --legacy-033 or no flags")
    OUTPUT.mkdir(exist_ok=True)
    for custom in (False,True):
        exercise(Path(os.environ['LEGACY8']),custom)
