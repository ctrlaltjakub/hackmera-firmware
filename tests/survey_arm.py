"""Passive USB observation and three RAM starts on one disposable device."""
import tempfile
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_PROT_READ
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR
from chain import Boot, BASE, POWER, pack, fixtures, Volume, HERE, SYS, CONTACTS, TABLE, SPAN
from board_samples import board,registers
from virtual_attach import measured, OBSERVED
from report import fingerprint

USB=0xd1100000
EXTRA=(0xc0010000,0xc0090000,0xc00d0000)
def execute(disk, fault=""):
    f=disk.f
    link=Boot(disk)
    c=link.cpu
    assert link.pc()==BASE and disk.writes==[disk.claim]
    disk.stage=True
    count=disk.reads
    # Use known post-start register values for the transport test only.
    # An unmodeled, powered-down USB page must never be touched.
    allowed=registers(board["snapshots"][0])
    fixed=measured(OBSERVED["before_drive_start"])
    for a in EXTRA:
        c.mem_map(a,4096,UC_PROT_READ)
        for k,v in allowed.items():
            if a<=k<a+4096:
                c.mem_write(k,pack(v))
    gated=fault=="gated"
    if not gated:
        c.mem_map(USB,4096,UC_PROT_READ)
        for k,v in fixed.items():
            c.mem_write(USB+k,pack(v))
    c.mem_write(SYS+20,pack(0 if gated else 0xcf5d))
    seen=[]
    def watch(cpu,kind,addr,size,value,_):
        assert size==4 and (addr in allowed or addr-USB in fixed),hex(addr)
        seen.append(addr)
    for page in (*EXTRA,USB):
        c.hook_add(UC_HOOK_MEM_READ,watch,None,page,page+4095)
    c.mem_write(POWER,pack(0x20))
    visits=[]
    def record(cpu,pc,n,_):
        k=cpu.reg_read(UC_ARM_REG_R0)
        visits.append(k)
        if k<=10: assert disk.reads==count and disk.writes==[disk.claim]
        if k==6:
            assert link.board.calls==[1,2,1] and link.vectors==[BASE]*3
            if fault=="timer":link.board.timer.fault="frozen"
            else:
                link.board.timer.fast_skip=450
                if fault!="missing": link.board.timer.wait=1
        if k==8 and fault=="drop":cpu.mem_write(POWER,pack(32))
        if k==11 and fault=="different maps":
            page=TABLE+SPAN+825//128
            off=4*(825%128)
            orig=disk.data(page)
            disk.changes[page]=orig[:off]+pack(0xfffffff)+orig[off+4:]
        if k==12 and fault=="used":
            disk.changes[disk.log+24]=b"x"+bytes(511)
        if k==13 and fault=="lost before save":cpu.mem_write(POWER,pack(32))
    c.hook_add(UC_HOOK_CODE,record,None,f.sym["survey_record"],f.sym["survey_record"])
    if fault=="ram":
        def corrupt(cpu,pc,n,_):
            if len(link.vectors)==2:
                cpu.mem_write(f.sym["run"]+12,b"\xaa\x55\xaa\x55")
        c.hook_add(UC_HOOK_CODE,corrupt,None,BASE,BASE+3)
    c.emu_start(BASE,link.sym["mini_stop"],timeout=160000000,count=950000000)
    if fault not in ("","gated"):
        assert link.pc()==link.sym["mini_stop"],(hex(link.pc()),visits)
        assert not link.writes and not link.low and disk.writes==[disk.claim]
        assert link.board.calls==([1] if fault=="ram" else [1,2,1]),(fault,link.board.calls)
        assert len(visits)=={"timer":7,"missing":7,"drop":9,"ram":2,"different maps":12,
                              "used":13,"lost before save":14}[fault],(fault,visits)
        assert disk.journal()==f.journal or fault=="used"
        return
    assert link.pc()==0xc0,(hex(link.pc()),visits,link.board.calls,disk.writes)
    assert visits==list(range(14))
    assert link.board.history[-1]=="off" and not link.board.timer.reg[0x60] and not link.writes
    assert link.board.history.count("off")==3 and len(disk.writes)==15
    assert c.mem_read(0x1fc,8)==pack(0xe034a)+pack(26)
    assert c.reg_read(UC_ARM_REG_SP)==0x99770000 and c.reg_read(UC_ARM_REG_LR)==0x99771111
    assert all(c.mem_read(a,4)==pack(v) for a,v in CONTACTS.items())
    assert seen.count(USB)==(0 if gated else 14)
    log=disk.check_host()
    assert c.mem_read(0x204,4)==pack(fingerprint(b"".join(log[n*512+44:n*512+76] for n in range(22,26))))
    disk.reboot()
    assert Boot(disk).pc()==0xc0 and not disk.writes and disk.check_host()==log
    return log


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as work:
        f=fixtures(battery=True,survey=True)
        for fault in ("ram","timer","missing","drop","different maps","used","lost before save","gated",""):
            with tempfile.TemporaryDirectory(dir=work) as folder:
                disk=Volume(folder,f)
                journal=execute(disk,fault)
                if journal:
                    (HERE/"survey.ref").write_bytes(f.reference)
                    (HERE/("survey-gated.log" if fault else "survey.log")).write_bytes(journal)
                print("PASS  Survey",fault or "14 passive observations and RAM restarts, one full mount",flush=True)
