"""Run a dedicated battery stage with power levels and timing in the journal."""
import tempfile
from chain import Boot, BASE, POWER, pack, fixtures, Volume, HERE
from unicorn import UC_HOOK_CODE
from measured import inspect
from chain_cuts import replay


def run():
    with tempfile.TemporaryDirectory() as work:
        f=fixtures(battery=True,measured=True)
        disk=Volume(work,f)
        link=Boot(disk)
        assert link.pc()==BASE and disk.writes==[disk.claim]
        disk.stage=True
        c=link.cpu
        def release(c,pc,size,user):
            c.mem_write(POWER,pack(32))
        c.hook_add(UC_HOOK_CODE,release,None,f.sym["storage_mount"],f.sym["storage_mount"])
        c.emu_start(BASE,f.sym["mini_stop"],timeout=300000000,count=1500000000)
        assert link.pc()==0xc0 and link.vectors==[BASE]*3 and link.board.calls==[1,2,1]
        assert link.board.history[-1]=="off" and not link.board.timer.reg[0x60]
        assert len(disk.writes)==27 and not link.writes and c.mem_read(0x1fc,8)==pack(0xe034a)+pack(26)
        data=disk.check_host()
        samples,raw=inspect(f.reference,data)
        assert len(samples)==14 and [s["initial"] for s in samples]==[33]*6+[32]*8
        assert all(t["power"]==32 and 14906<=t["reads"]<16000 for t in samples)
        assert raw!=data
        replay(disk,Boot,measured=True)
        disk.reboot()
        assert Boot(disk).pc()==0xc0 and not disk.writes and disk.check_host()==data
        (HERE/"measured.ref").write_bytes(f.reference)
        (HERE/"measured.log").write_bytes(data)
        print("PASS  Timed stage, 3 independent map checks, 14 records and release before first map read")


if __name__=="__main__":
    run()
