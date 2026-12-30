"""Independent ARM7 boot with explicit, hypothetical clock and pin wiring.

The first instruction is in RAM. Nothing generates or executes a vendor
container. Test a synthetic partition with the measured card geometry.
"""
from pathlib import Path
import json
import sys
import struct
import subprocess
import tempfile
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC
from virtual_mini import model, HERE, word
from virtual_link import Cable, POWER
from virtual_attach import Initial, exercise
from virtual_tick import TIMER, PLL
from control import status, restart, confirm
from report import card_reports, records

measured = json.loads(Path("diagnostics/observed/startup-9109.json").read_text())
early = measured["early"]
trial = json.loads(Path("diagnostics/observed/first-9109.json").read_text())
after = {k:int(v,16) for k,v in trial["next_normal_power_on"]["after_card_mount"].items()}
assert bytes.fromhex(trial["next_normal_power_on"]["result_hex"])==b"\x74"+bytes(11)
assert int(early["watchdog"],16) == 0x8005
lab = model("standalone")
SECTORS, OFFSET, CLUSTER = 61071360, 8192, 64
SIZE = (SECTORS-OFFSET)*512
GPIO, DMA, CACHE = 0xc0000000, 0xd0300000, 0xff000000
GATES, PULL, ATTR, MUX = 0xd0000010, GPIO+0x44, GPIO+0x4c, GPIO+0x108
CHANNELS = [DMA+64*i for i in range(4)]
SETUP = [(CACHE,0),(0xd0100038,1),*((a,512) for a in CHANNELS),
         (0xd05001fc,0),(0xd07023c0,0)]
# The shared preparation must match every instruction of the separate
# reset-entry fragment through the last hardware write.
reset_at=lab.sym["prepare_cold"]
fragment=(HERE/"first.code").read_bytes()[:76]
assert len(fragment)==76 and (HERE/"standalone.code").read_bytes()[reset_at:reset_at+76]==fragment


def blank():
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)/"test.img"
        with path.open("xb") as f:
            f.truncate(SIZE)
        subprocess.run(["mkfs.fat","-F","32","-s",str(CLUSTER),"-h",str(OFFSET),path],
                       capture_output=True, check=True, timeout=30)
        sample = lab.Medium()
        req = b"".join(sample.read(lab.first+i) for i in range(64))
        for name,data in [("HMBOOT.ID",req), ("HMTEST.HMX",lab.package)]:
            p = Path(work)/name
            p.write_bytes(data)
            subprocess.run(["mcopy","-i",path,p,"::"+name], check=True, timeout=30)
        with path.open("rb") as f:
            raw = f.read(12<<20)
        start = raw.index(req)
        directory = raw.index(b"HMBOOT  ID ")
        assert not start%512 and raw[13]==CLUSTER and raw[16]==2
        mbr = bytearray(512)
        struct.pack_into("<B3sB3sII",mbr,446,0,bytes(3),12,bytes(3),OFFSET,SECTORS-OFFSET)
        mbr[510:] = bytes.fromhex("55aa")
        return raw,bytes(mbr),start//512+OFFSET,directory//512+OFFSET




class Card:
    sectors = SECTORS

    def __init__(self):
        self.changes = {}
        self.reads = 0
        self.writes = []

    def data(self,s):
        if s in self.changes:
            return self.changes[s]
        if not s:
            return mbr
        i = (s-OFFSET)*512
        assert 0<=i<len(raw),s
        return raw[i:i+512]

    def read(self,s):
        self.reads += 1
        return self.data(s)

    def write(self,s,data):
        before = self.data(s)
        if s==folder:
            assert data[:11]==b"HMBOOT  ID " and data[32:]==before[32:]
        elif s==OFFSET+1:  # FatFs may refresh the free space hint
            assert data[:488]==before[:488] and data[496:]==before[496:]
        else:
            assert first<s<first+64 and s!=first+11,s
        self.writes.append(s)
        self.changes[s]=data

    def check_host(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/"checked.img"
            with path.open("xb") as f:
                f.truncate(SIZE)
                f.write(raw)
                for s,data in self.changes.items():
                    f.seek((s-OFFSET)*512)
                    f.write(data)
            subprocess.run(["fsck.fat","-n",path],capture_output=True,check=True,timeout=30)
            def get(name):
                return subprocess.check_output(["mtype","-i",path,"::"+name],timeout=30)
            report = get("HMBOOT.ID")
            assert get("HMTEST.HMX")==lab.package
            assert report==b"".join(self.data(first+i) for i in range(64))
            return report


class Cold:
    """The edges below describe the hypothesis. Preserve unrelated bits."""
    def __init__(self,card,fault="",*,observed=False):
        self.observed=observed
        self.card=card
        self.fault=fault
        self.setup=[]
        self.pending={}
        self.writes=[]
        self.pets=[]
        self.library_pulses=0

    def __call__(self,board):
        c = board.cpu
        for base in (GPIO,DMA,CACHE,0xd0500000,0xd0702000):
            c.mem_map(base,4096)
        levels = {GATES:0x200, PLL:0x8e1d, PULL:0x80, ATTR:0x40, MUX:0x8000, POWER:0x21}
        if self.observed:
            levels.update({GATES:int(early["gates"],16), PLL:int(early["clock"],16),
                           POWER:int(early["power"],16)})
        if c.mem_read(POWER,4)!=bytes(4):
            levels.pop(POWER)  # supplied by the USB cable
        if self.fault=="clock": levels[PLL]=0x8e1c
        if self.fault=="other divider": levels[PLL]=0x821d
        if self.fault=="missing gate": levels[GATES]=0xffef
        if self.fault=="cache": levels[CACHE]=3
        if self.fault=="dma": levels[DMA+0x80]=1
        if self.fault=="pin": levels[GPIO+0x48]=1
        if self.fault=="mixed": levels[MUX]=0x208000
        if self.fault=="power": levels[POWER]=0
        for address,value in levels.items():
            c.mem_write(address,word.pack(value))
        self.expected={PLL:0x8f1d,GATES:0x8214,ATTR:0x42,PULL:0xbd,MUX:0x608000}
        if self.observed:
            self.expected.update({PLL:0x8d1d,GATES:0xffff})
        assert self.expected[MUX]&(3<<21)==after["mux_masked"]
        assert self.expected[PULL]&63==after["contact_output_masked"]
        assert self.expected[ATTR]&63==after["contact_attribute_masked"]
        assert after["contact_direction_masked"]==0 and after["timer_control"]==0xa061
        for address in (0xd0100038,0xd05001fc,0xd07023c0):
            c.hook_add(UC_HOOK_MEM_WRITE,self.setup_write,None,address,address)
        self.transitions=[a for a in self.expected if levels[a]!=self.expected[a]]
        for a,b in ((GPIO,GPIO+4095),(DMA,DMA+255),(CACHE,CACHE+4095),
                    (0xd0000000,0xd00000ff),(TIMER,TIMER+255),
                    (0xc0250018,0xc025001b)):
            c.hook_add(UC_HOOK_MEM_WRITE|UC_HOOK_MEM_READ,self.check,None,a,b)

    def setup_write(self,c,kind,a,size,v,_):
        # The timer setup later also writes the interrupt hold register.
        if a==0xd0100038 and not (reset_at<=c.reg_read(UC_ARM_REG_PC)<reset_at+76):
            return
        assert self.observed and size==4 and not self.writes
        assert (a,v)==SETUP[len(self.setup)]
        self.setup.append((a,v))
        if a in CHANNELS: self.pending[a]=3

    def check(self,c,kind,a,size,v,_):
        def read(k): return word.unpack(c.mem_read(k,4))[0]
        if a==CACHE or a in CHANNELS:
            if kind!=UC_MEM_READ:
                self.setup_write(c,kind,a,size,v,_)
            elif a in self.pending:
                if self.fault=="reset occupied" and a==CHANNELS[-1]:
                    c.mem_write(a,word.pack(1))
                elif self.fault!="reset stuck":
                    self.pending[a]-=1
                    if not self.pending[a]:
                        del self.pending[a]
                        c.mem_write(a,word.pack(0))
            return
        if TIMER<=a<TIMER+256:
            if kind!=UC_MEM_READ: assert read(GATES)&16
            return
        if a==0xc0250018:
            assert read(GATES)&0x8000
            if kind!=UC_MEM_READ and v&0x800:
                assert all(read(k)==n for k,n in self.expected.items())
            return
        if kind==UC_MEM_READ:
            if a==GATES and self.fault=="gate" and GATES in self.writes:
                c.mem_write(a,word.pack(0x200))
            return
        if a==0xd000002c:
            pc=c.reg_read(UC_ARM_REG_PC)
            if lab.sym["__gnu_mcount_nc"]<=pc<lab.sym["service_end"]:
                self.library_pulses+=1
                return
            self.pets.append(self.card.reads)
            return
        assert a in self.expected and v==self.expected[a] and size==4,(hex(a),hex(v))
        assert a in self.transitions and a not in self.writes
        self.writes.append(a)


def start(card, fault="", *, direct=False, update=True, sd="", observed=False):
    board=lab.boot(card,update=update,direct=direct,invalid=sd)
    cold=Cold(card,fault,observed=observed)
    cold(board)
    if fault=="changed back":
        def drop(c,pc,size,ctx):
            state_at_change.append((len(card.writes),len(board.history)))
            c.mem_write(PLL,word.pack(0x8e1d))
        board.cpu.hook_add(UC_HOOK_CODE,drop,None,lab.app,lab.app)
    board.cpu.emu_start(board.entry,lab.sym["mini_stop"],timeout=120000000,count=500000000)
    assert board.cpu.reg_read(UC_ARM_REG_PC)==lab.sym["mini_stop"]
    return board,cold,records(bytes(board.cpu.mem_read(lab.sym["progress"],192)))


if sys.argv[1:]==["--android"]:
    from virtual_link import android
    usb=Initial(lab, Cold)
    starts=android(usb)
    assert len(usb.commands)==12
    assert usb.cold.setup==SETUP and not usb.cold.pending
    assert [boot[0]["clock"] for boot in starts]==[0x8c1d,0x8d1d,0x8d1d]
    raise SystemExit(0)


exercise(lab, Cold)
if sys.argv[1:]==["--attach-only"]:
    raise SystemExit(0)

raw,mbr,first,folder = blank()

# Exercise a physical-sized mirrored FAT32 partition, then two live
# software restarts on that same virtual card without reloading RAM.
large=Card()
cold=Cold(large)
link=Cable(lab, medium=large, prepare=cold)
assert cold.writes==list(cold.expected) and not cold.setup
def check_budget(link,cold):
    calls=word.unpack(link.cpu.mem_read(lab.sym["service_count"],4))[0]
    assert 0<calls<131072 and cold.library_pulses==(calls+3)//4
    cold.library_pulses=0
check_budget(link,cold)
link.enumerate()
one=status(link,link.session)
assert one.ready and one.returned==1 and one.steps[-1]["step"]=="staged"
assert one.steps[0]["clock"]==0x8e1d and large.reads>14900
print("PASS  Independent vector startup and staged request on 61,071,360-sector FAT32 model",flush=True)
restart(link,one,link.ticket)
two=confirm(one,status(link,link.session),2)
check_budget(link,cold)
restart(link,two,link.ticket)
three=confirm(two,status(link,link.session),1)
check_budget(link,cold)
assert link.board.calls==[1,2,1] and len(link.vectors)==3
assert two.steps[0]["clock"]==three.steps[0]["clock"]==0x8f1d
assert cold.writes==list(cold.expected) and not cold.setup
assert max(y-x for x,y in zip(cold.pets,cold.pets[1:]+[large.reads]))<=64
data=large.check_host()
assert card_reports(data)=={"starts":[one.steps,two.steps,three.steps],"damaged":[]}
(HERE/"standalone.log").write_bytes(data)
print("PASS  Full FAT32 map checks, bounded progress, two USB restarts and host readback",flush=True)

# Bring the same card back from a new copy with no warm state.
board,second,last=start(large,direct=True,observed=True)
assert board.calls==[1] and last[-1]["step"]=="ran" and second.writes==second.transitions
assert last[0]["clock"]==0x8c1d and GATES not in second.writes
assert second.setup==SETUP and not second.pending
assert word.unpack(board.cpu.mem_read(PLL,4))[0]==0x8d1d
assert card_reports(large.check_host())["starts"][-1]==last
print("PASS  Measured early clock and gates, divider preserved, direct entry and cold fallback",flush=True)
for name in ("clock","other divider","dma","cache","pin","mixed","power","gate","enabled","programming"):
    # No large-volume scan is needed to reject these incompatible inputs.
    medium=Card()
    board,state,last=start(medium,name,sd=name)
    assert not board.calls and not board.history and not medium.writes and medium.reads==0
    assert last[-1]["result"]=="unknown"
    if name in ("clock","other divider","dma","cache","power"): assert not state.writes
    else: assert not set(state.writes)&{PULL,ATTR,MUX}
print("PASS  Incompatible inherited hardware stops before card commands")

# On a second independent, small volume, repeat the measured start
# through the vector and two software restarts. The upper divider must
# remain the one we inherited. Re-entry must leave open gates alone.
observed=Cold(lab.Medium(),observed=True)
observed.card.reads=0
test=Cable(lab,medium=observed.card,prepare=observed)
test.enumerate()
report=status(test,test.session)
assert report.steps[0]["clock"]==0x8c1d and report.returned==1
for expected in [2,1]:
    restart(test,report,test.ticket)
    report=confirm(report,status(test,test.session),expected)
    assert report.steps[0]["clock"]==0x8d1d
assert observed.writes==observed.transitions and GATES not in observed.writes
assert observed.setup==SETUP and not observed.pending
for fault in ("reset occupied","reset stuck","missing gate","pin","enabled","dma","cache"):
    medium=Card()
    board,state,last=start(medium,fault,observed=True,sd=fault)
    assert not board.calls and not board.history and not medium.writes and medium.reads==0
    assert last[-1]["result"]=="unknown" and not state.writes
    assert state.setup==(SETUP if fault.startswith("reset ") else [])
print("PASS  Measured entry sequence once, busy hardware and unacknowledged resets rejected")
print("PASS  Clock divider preserved over both requested restarts")

# A transaction stalled partway through an eight-sector comparison
# cannot be counted as progress. Neither path writes a partial result.
for n in (63,71):
    damaged=Card()
    board,state,last=start(damaged,sd=f"read-timeout-{n}")
    assert damaged.reads==n and not damaged.writes and board.calls==[1]
    assert last[-1]["step"]=="skipped" and last[-1]["result"]=="storage"
    assert max(state.pets)==(0 if n<64 else 64)
print("PASS  An incomplete map read never counts as forward progress")

# Changing back to the original selector just before entering the program
# must still fail. The cold input sample and the running target differ.
state_at_change=[]
small=lab.Medium()
small.reads=0
board,state,last=start(small,"changed back")
assert state_at_change==[(len(small.writes),len(board.history))]
assert board.calls==[1] and last[0]["clock"]==0x8e1d
assert last[-1]["step"]=="ran" and last[-1]["result"]=="self-test"
assert not set(small.writes).intersection(range(lab.first+1,lab.first+11))
print("PASS  Check the running clock independently of the reported initial value")
