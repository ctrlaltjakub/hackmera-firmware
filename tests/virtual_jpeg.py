"""GP video register model, shared RAM, actual UVC packets and a scratch AVI."""
from board_samples import shutter
import copy
import struct
import subprocess
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from pathlib import Path

BASE=0xd0700000
CACHE=0xff000000
PLANE=1440*1088*3//2
GUARD=16384
PREFIX=GUARD+1024
LIMIT=shutter["jpeg"]["output_limit"]
SIZES=[(1440,1080),(1280,720),(320,240)]
def word(x):return struct.pack("<I",x)
def scene(w,h,phase=0):
    # Horizontal gradients, blue and amber edges, vertical brightness changes.
    chroma=b"".join(bytes((80,170)) if i<w//4 else bytes((154,110)) for i in range(w//2))
    line=bytes(45+(x*120//w) for x in range(w))
    return b"".join(bytes(min(v+phase+level,240) for v in line)+chroma+
        bytes(min(v+phase+level,240) for v in line) for level in
        (y*90//h for y in range(h//2)))

class Encoder:
    def __init__(self,cpu,base,photo=False):
        self.photo=photo
        self.cpu=cpu
        self.base=base
        self.dest=base+PLANE+PREFIX
        assert base%32==0 and base>=0x40000 and self.dest+LIMIT+GUARD<=0x500000,hex(base)
        for a,handler in ((BASE,self.io),(CACHE,self.cache)):
            length=0x5000 if a==BASE else 4096
            cpu.mem_map(a,length)
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,handler,None,a,a+length-1)
        self.configure(0)
    def configure(self,mode,fault="",phase=0):
        self.mode=mode
        self.w,self.h=SIZES[mode]
        self.plane=b"" if self.photo else scene(self.w,self.h,phase)
        self.source=self.plane
        if not self.photo:self.cpu.mem_write(self.base,self.plane)
        self.fault=fault
        self.mode_cache=(7,3,1)[mode]
        self.reg={0x23c0:1 if fault=="occupied" else 0,0x23e0:0,0x23e4:0,0x23dc:0}
        self.started=False
        self.total=self.once=0
        self.cache_ops=[]
        self.length=0
        self.fence=False
        self.drains=0
        self.count_reads=0
        self.scan=b""
    def cache(self,cpu,access,addr,size,value,_):
        if getattr(self,"sound",None) is not None:
            return self.sound.cache(cpu,access,addr,size,value,_)
        k=addr-CACHE
        assert size==4 and k in (0,16,28,32)
        if access!=UC_MEM_WRITE:
            assert k==0
            mode=7 if self.fault=="cache" and self.started else self.mode_cache
            cpu.mem_write(addr,word(mode))
        elif k==28:
            assert not self.fence and not self.length
            self.length=value
        elif k==32:
            assert value&0x80000000 and self.length>0
            self.cache_ops.append((value&~0x80000003,self.length,value&3))
            self.length=0
            self.fence=self.mode_cache in (3,7)
        else:
            assert k==16 and (self.fence or self.mode_cache==3) and value==1
            self.drains+=1
            self.fence=False
    def codec(self,*args):
        return subprocess.check_output(["python3","tests/model_scan.py",str(self.w),str(self.h),*args],
            input=self.tables+self.source+(self.result if args else b""))
    def start(self):
        r=self.reg
        assert not self.started and not self.fence
        assert self.drains==(4 if self.mode_cache in (3,7) else 0)
        w,h=self.w,self.h
        padded=w*((h+15)&~15)*3//2
        if self.mode==0:
            still=shutter["jpeg"]
            assert (w,h,padded)==(still["width"],still["height"],still["input_bytes"])
            expected_h=(h+15)&~15 if self.fault=="padded" else still["extended_height"]
            assert r[0x12d8]==still["extended_width"] and r[0x12e0]==expected_h
            assert still["control"]==0x50a1 and int(still["base"],16)==BASE
        expected={0x12c4:w,0x12cc:h,0x2380:self.base,0x2384:0,0x2388:0,0x238c:0,
                  0x23cc:self.dest,0x23c4:LIMIT,0x23d8:padded,0x23e4:0,0x23e0:0,
                  0x23d0:0,0x23d4:0,0x1220:0,0x1238:0,0x1210:1}
        assert all(r[k]==v for k,v in expected.items())
        assert self.cache_ops==[(ptr,n,op) for ptr,n in [
            (self.base,padded),(self.base+PLANE,PREFIX+LIMIT+GUARD)]
            for op in ([2,1] if self.mode_cache==7 else [1])]
        self.started=True
        raw=bytes(self.cpu.mem_read(self.base,padded))
        self.source=raw[:self.w*self.h*3//2]
        if self.photo:
            assert self.mode==0 and len(set(self.source))>64
        else:
            assert self.source[:len(self.plane)//2]==self.plane[:len(self.plane)//2]
        for i in range(len(self.source),padded,3*w):assert raw[i:i+3*w]==self.source[-3*w:]
        self.tables=bytes(r[4*i] for i in range(128))
        if self.photo:
            assert self.tables[:64]==self.tables[64:] and self.tables[0]==5
        self.scan=self.codec()
        assert self.scan.endswith(b"\xff\xd9") and 4<len(self.scan)<LIMIT
    def io(self,cpu,access,addr,size,value,_):
        assert size==4 and not addr%4
        k=addr-BASE
        r=self.reg
        if access==UC_MEM_WRITE:
            self.once+=1
            if k==0x23dc and value==16:
                value=16 if self.fault=="reset" else 0
            elif k==0x23e4:
                value=r[k]&~value
            elif k==0x23c0 and value&1:
                assert value==0x50a1
                self.start()
            elif k==0x12c4:r[0x12d8]=value
            elif k==0x12cc:
                # The running camera exposed active geometry even with a
                # padded input byte count. Exercise that reading at setup.
                capture=shutter["jpeg"]
                extended=capture["extended_height"] if self.mode==0 else value
                r[0x12e0]={"short":extended-1,"tall":extended+1,
                           "padded":(value+15)&~15,"shape":1}.get(self.fault,extended)
            elif k==0x23c4 and self.fault=="capacity":value=0
            r[k]=value
            return
        if k==0x23e4 and self.started and r[0x23c0]&1:
            self.total+=1
            if self.total==3 and self.fault!="timeout":
                stream=self.scan
                if self.fault=="marker":stream=stream[:-2]+b'\xff\xff'
                if self.fault=="foreign":stream=b'\xff\xd8'+stream[2:]
                if self.fault=="gap":
                    cpu.mem_write(self.dest,stream[:64])
                    cpu.mem_write(self.dest+96,stream[96:])
                elif self.fault not in ("stale","missing"):
                    cpu.mem_write(self.dest,stream)
                if self.fault=="prefix":cpu.mem_write(self.dest-PREFIX,b'X')
                if self.fault=="overrun":cpu.mem_write(self.dest+LIMIT,b'X')
                r[0x23e4]=65 if self.fault=="overflow" else 1
                r[0x23f4]=LIMIT+1 if self.fault=="oversize" else len(stream)
        if k==0x23f4:
            self.count_reads+=1
            if self.fault=="changing":r[k]+=1
        cpu.mem_write(addr,word(r[k]))
    def validate(self,image):
        assert image.endswith(self.scan) and image[:2]==b"\xff\xd8"
        assert not self.fence and self.cache_ops[-1]==(self.base+PLANE,PREFIX+LIMIT+GUARD,1)
        self.result=image
        print("PASS  Camera photo" if self.photo else "PASS  Camera video",self.codec("verify").decode().strip())

def check(cpu,run,ep,changed):
    def event(key,value=0):return run(ord(key),value)
    assert not event("i")
    mode=event("v")
    assert mode==5,mode
    base=event("h")
    codec=Encoder(cpu,base)
    assert event("i",0)==base and not event("i",1)
    assert event("e",0)
    from virtual_audio import Audio,samples
    device=Audio(cpu,shared=True)
    codec.sound=device
    assert event("b")
    codec.sound=None
    frames=[copy.copy(codec)]
    # Use quiet signed values for the test AVI. The isolated controller
    # test uses the full signed range without writing any playable file.
    source=[struct.pack("<512h",*(v//128 for v in struct.unpack("<512h",samples(i))))
            for i in range(6)]
    for phase in (16,32):
        codec.sound=device
        for data in source[0:3] if phase==16 else source[3:]:
            device.advance(data)
            assert event("t")
        codec.sound=None
        codec.configure(0,"padded" if phase==16 else "",phase)
        assert event("e",0)
        frames.append(copy.copy(codec))
    codec.sound=device
    assert event("l")
    # Compute ideal sample positions directly, independently of the
    # streaming history and quantized coefficients in the ARM program.
    import math
    raw=struct.unpack("<3072h",b"".join(source))
    ideal=[]
    for i in range(math.ceil(len(raw)*376/375)):
        at=i*375/376
        total=weight=0
        for position in range(math.floor(at)-11,math.floor(at)+13):
            x=math.pi*(position-at)
            scale=(math.sin(x)/x if x else 1)*(.42+.5*math.cos(x/12)+.08*math.cos(x/6))
            total+=scale*raw[min(max(position,0),len(raw)-1)]
            weight+=scale
        ideal.append(total/weight)
    blocks=math.ceil(len(ideal)/512)
    for n in range(blocks):
        device.advance()
        assert event("a",int(n==blocks-1)),n
    played=b"".join(device.received)
    assert played[2*len(ideal):]==bytes(blocks*1024-2*len(ideal))
    played=played[:2*len(ideal)]
    assert max(abs(y-d) for y,d in zip(ideal,struct.unpack(f"<{len(ideal)}h",played)))<1
    mode=event("c",1)
    codec.sound=None
    assert mode==15,mode
    # The real storage code writes on a private overlay. Read the actual
    # index and frame bytes across sector boundaries.
    stream=b"".join(changed[k] for k in sorted(changed))
    start=stream.rfind(b'RIFF')
    assert start>=0 and stream[start+8:start+12]==b'AVI '
    movi=stream.index(b'movi',start+12)
    end=start+8+int.from_bytes(stream[start+4:start+8],"little")
    assert end<=len(stream)
    clip=stream[start:end]
    Path("build/arm-clip.avi").write_bytes(clip)
    chunk=movi+4
    sounds=bytearray()
    while stream[chunk:chunk+4]!=b'idx1':
        code=stream[chunk:chunk+4]
        length=int.from_bytes(stream[chunk+4:chunk+8],"little")
        assert chunk+length+8<=end and code in (b"00dc",b"01wb")
        if code==b"00dc" and length:frames.pop(0).validate(stream[chunk+8:chunk+8+length])
        if code==b"01wb":sounds+=stream[chunk+8:chunk+8+length]
        chunk+=8+length+(length&1)
    assert not frames and sounds==played
    print(f"PASS  3072 microphone samples, {len(ideal)} clock-corrected samples, exact AVI to speaker round trip")
    for profile in (1,2):
        if profile==2:assert event("c",0)==15
        assert not event("i",profile)
        assert ep.write(0,9,1)
        probe=ep.read(0xa1,0x81,0x100,1,34)
        assert ep.write(0x21,1,0x100,1,probe) and ep.write(0x21,1,0x200,1,probe)
        assert ep.write(1,11,1,1)
        assert event("i",profile)==base and not event("i",3-profile)
        assert not event("i",0)
        ptr=event("p")
        for phase in (0,25):
            codec.configure(profile,phase=phase)
            assert event("e",profile)
            result=bytearray()
            while True:
                assert not event("i",profile) and not event("e",profile)
                n=event("d")
                assert 2<n<=1024,n
                packet=cpu.mem_read(ptr,n)
                assert packet[0]==2 and packet[1]&0xc0==0x80
                result+=packet[2:]
                if packet[1]&2:break
            assert not event("d")
            codec.validate(bytes(result))
        assert ep.write(1,11,0,1)
        assert not event("i",profile)
    for fault in ("short","tall"):
        codec.configure(0,fault)
        assert event("f",2)==2 and not codec.started
    for fault in ("lease","occupied","shape","capacity","reset","timeout","oversize","changing",
                  "cache","overflow","prefix","overrun","marker","foreign","missing","gap","stale"):
        codec.configure(2,fault)
        if fault=="missing":cpu.mem_write(codec.dest,bytes(LIMIT))
        elif fault in ("stale","gap"):
            codec.configure(2)
            assert event("f")==0
            codec.configure(2,fault)
        verdict=event("f",int(fault=="lease"))
        assert verdict==(1 if fault in ("occupied","lease") else 2),(fault,verdict)
        if fault in ("occupied","lease"):assert not codec.once
    print("PASS  AVI and USB consumers, busy buffer, measured + padded geometry, both USB speeds and 19 controller faults")
