"""ARM synchronization between the audio interrupt and the media worker."""
from pathlib import Path
import os,subprocess
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_LR,UC_ARM_REG_SP,UC_ARM_REG_PC
from virtual_audio import Audio,BASE,DMA,IRQ,ROUTE,MIC,DAC,samples
binary=Path('build/audio.code').read_bytes()
sym=subprocess.check_output([os.getenv("CROSS","arm-none-eabi-")+"nm","build/audio.elf"],text=True)
entry=int(next(i.split()[0] for i in sym.splitlines() if i.endswith(' T exercise_arm')),16)

class Trial(Audio):
    def __init__(self,mode=7):
        cpu=Uc(UC_ARCH_ARM,UC_MODE_ARM)
        cpu.mem_map(0x10000,0x7f0000)
        cpu.mem_write(0x10000,binary)
        super().__init__(cpu,mode)

    def call(self,op,v=0):
        c=self.cpu
        c.reg_write(UC_ARM_REG_SP,0x7efff8)
        c.reg_write(UC_ARM_REG_LR,0x7ff000)
        c.reg_write(UC_ARM_REG_R0,ord(op))
        c.reg_write(UC_ARM_REG_R1,v&0xffffffff)
        c.emu_start(entry,0x7ff000,timeout=2000000,count=1000000)
        assert c.reg_read(UC_ARM_REG_PC)==0x7ff000
        return c.reg_read(UC_ARM_REG_R0)

    def play(self,i):
        self.cpu.mem_write(0x400000,samples(i))
        return self.call('w')

    def check(self,i):
        assert self.call('r')
        assert self.cpu.mem_read(0x400000,1024)==samples(i)

for mode in (0,1,3,7):
    t=Trial(mode)
    for record in (1,0,1):
        assert t.call('p',record)
        assert not t.call('p',1-record)
        origin=0xfffffffe
        if not record:
            assert not t.call('s')
            for n in range(8):assert t.play(n)
            assert not t.play(8)
        assert t.call('s',origin) and t.call('?')==2
        assert not t.call('w') and not t.call('r')
        t.received.clear()
        for i in range(48):
            assert not t.call('i',origin)
            t.advance(samples(i) if record else None)
            assert t.call('i',origin+32*(i+1))
            if i%6==5:
                for j in range(i-5,i+1):
                    if record:t.check(j)
                    else:assert t.play(j+8)
                assert not t.call('r') and not t.call('w')
            assert t.call('t',origin+32*(i+1)+7)
        if not record:
            assert t.received==[samples(i) for i in range(48)]
        assert t.call('x') and t.call('?')==0 and not t.started
        assert t.reg[ROUTE]==0x76543218 and t.reg[IRQ]==8
    print(f'PASS  audio DMA cache {mode}, 144 blocks, 6-block media delays, no duplicated samples, exact signed microphone and speaker bytes')

for bad in ('cache','owner','divider','mic','speaker','timer','pending','busy','route'):
    t=Trial(2 if bad=='cache' else 7)
    if bad=='owner':t.call('l',0)
    if bad=='busy':t.reg[DMA]=2
    if bad=='pending':t.reg[IRQ]|=1
    if bad=='route':t.reg[DMA+0x1f8]&=~1
    for desc,addr in [('mic',MIC-4),('speaker',DAC-4),('timer',0xc0020088),('divider',0xd0000070)]:
        if bad==desc:t.hardware[addr]^=8
    assert not t.call('p',bad not in ('speaker','timer')) and not t.regwrites,bad

for bad in ('error','latency','early','stopped','front','back','stale','route','cache','owner','gap','late','full','dry'):
    t=Trial()
    assert t.call('p',bad!='dry')
    if bad=='dry':
        for i in range(2):assert t.play(i)
    assert t.call('s')
    if bad=='stopped':
        assert not t.call('t',53)
    elif bad=='stale':
        t.reg[IRQ]|=1
        assert not t.call('i',32)
    elif bad=='full':
        for n in range(7):
            t.advance(samples(n))
            assert t.call('i',32*(n+1))==(n<6)
    else:
        at=t.advance(samples(1) if t.input else None)
        if bad=='error':t.reg[IRQ]|=16
        if bad=='owner':t.call('l',0)
        if bad=='route':t.reg[ROUTE]^=1
        if bad=='cache':t.mode=3
        if bad=='gap':t.buffers.clear()
        if bad=='late':t.fault='late'
        if bad in ('front','back'):
            t.cpu.mem_write(at+(-4 if bad=='front' else 1024),b'bad!')
            assert t.call('i',32) and not t.call('r')
        else:assert not t.call('i',70 if bad=='latency' else 5 if bad=='early' else 32),bad
    assert t.call('?')==3 and not t.call('s') and not t.call('p',1)
    assert not t.call('r') and not t.call('w') and not t.call('x')
    assert not t.started or bad=='owner'
print('PASS  audio DMA rejects 9 startup and 14 transfer faults, isolated reset and buffer quarantine')

# Model both hypotheses. Only a separate physical measurement could
# determine whether either of these rates matches the microphone.
for cycles in [9000,64*141]:
    s=Trial()
    assert s.call('p',1) and s.call('s')
    blocks=60*144000000//(cycles*512)
    data=samples(3)
    for n in range(1,blocks+1):
        instant=round(n*512*cycles/144000)
        s.advance(data)
        assert s.call('i',instant) and s.call('r')
        assert s.cpu.mem_read(0x400000,1024)==data
    assert s.call('x')
    drift=instant-blocks*32
    assert abs(drift-(160 if cycles==9024 else 0))<=1
    print(f"PASS  projected sound under both clock models, {cycles} cycles/sample, {blocks} blocks, {drift} ms drift in about a minute")

# Reconstruct the intervals across counter wraps using only the two
# observed timebases. Feed each corresponding number of samples to ARM.
from board_samples import audio
assert audio['core_hz']==144000000 and audio['timer']==0xa061
assert audio['divider']&0x7ff==0x48c and audio['requested_rate']==16000
assert audio['samples_per_block']==16000 and audio['word_count']==8000
assert audio['channel']==0 and audio['channel_control']==0xe98f
assert audio['route']&15==15 and audio['extension']&1
observed=audio['observations']
t=Trial()
t.hardware[MIC-4]=0x284820
assert t.call("p",1)
t.hardware[MIC-4]=audio["input"]
assert t.call("s")
t.cpu.mem_write(0x400000,samples(17))
prior=made=0
for point in observed[1:]:
    count=point['sample_delta']-prior
    assert count>0
    while count:
        block=min(count,512)
        made+=t.call("m",block)
        count-=block
    prior=point["sample_delta"]
    nominal=point["coarse_delta"]*5625
    ticks=nominal+((point["fine"]-observed[0]["fine"]-nominal+32768)&65535)-32768
    assert abs(ticks-prior*141/4)<24
    assert abs(made*562500/16000-ticks)<500
made+=t.call("f")
assert made==96256 and prior==96000 and abs(made/16000-ticks/562500)<0.00005
assert not t.call("f")
print("PASS  7 measured microphone handoffs, ARM clock correction from 96000 to 96256 samples, under 50 microseconds total residual")
