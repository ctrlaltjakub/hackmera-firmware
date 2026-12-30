"""USB packet, restart and cancellation tests with a running ARM target."""
import struct
import sys
from functools import partial
from virtual_mini import model, word, HERE
from virtual_link import Cable as LabCable, POWER
from virtual_tick import TIMER as TICK_BASE
from virtual_usb import header, RESET, SETUP, TIMER, PENDING, STALL
from control import status, restart, confirm, TAG, RESTART
from report import fingerprint, card_reports

lab = model("mini-usb")
sym = lab.sym
Cable = partial(LabCable,lab)


if sys.argv[1:]==["--android"]:
    from virtual_link import android
    android(Cable())
    raise SystemExit(0)


link = Cable()
link.enumerate()
initial = status(link,link.session)
assert initial.ready and initial.returned==1 and initial.steps[-1]["step"]=="staged"
assert link.board.history[-1]=="off" and initial.cycle==0
print("PASS  USB control-only enumeration and verified first report",flush=True)
restart(link,initial,link.ticket)
trial = confirm(initial,status(link,link.session),2)
restart(link,trial,link.ticket)
back = confirm(trial,status(link,link.session),1)
assert link.board.calls==[1,2,1] and link.vectors==[0,0,0]
assert link.board.history.count("off")==link.board.history.count("clock")==3
assert link.board.timer.writes.count((TICK_BASE+0x60,0x8000))==2
contents = link.medium.check_host()
assert card_reports(contents)=={"starts":[initial.steps,trial.steps,back.steps],"damaged":[]}
(HERE/"mini-usb.log").write_bytes(contents)
print("PASS  Two USB restart commands, three vector entries and matching independent SD reports",flush=True)

# A prior receipt cannot authorize another start. Test stale or corrupt
# requests while still on the same connection and with a valid ticket.
def packet(boot, ticket):
    b = struct.pack("<4s8sII16s",b"HMRB",boot.session,boot.cycle,boot.next_sector,ticket)
    return b+word.pack(fingerprint(b))


def queue(cable, body):
    assert cable.start(header(0x40,RESTART,1,TAG,len(body)))==PENDING
    assert cable.push(body)==PENDING and cable.pending=="in"


old = packet(trial,link.ticket)
current = packet(back,link.ticket)
assert current!=old and not link.write(0x40,RESTART,1,TAG,old)
for at in (0,4,12,16,20,36):
    broken=bytearray(current)
    broken[at]^=17
    if at<36: broken[36:]=word.pack(fingerprint(broken[:36]))
    assert not link.write(0x40,RESTART,1,TAG,bytes(broken))
for op,ver,tag,data in ((RESTART,0,TAG,current),(RESTART,1,TAG^1,current),
                         (RESTART+1,1,TAG,current),(RESTART,1,TAG,b""),
                         (RESTART,1,TAG,current[:-1]),(RESTART,1,TAG,current+b"\x00")):
    assert not link.write(0x40,op,ver,tag,data)
for n in range(40):
    assert link.start(header(0x40,RESTART,1,TAG,40))==PENDING
    assert link.push(current[:n])==STALL

# A complete OUT packet is still revocable until the status handshake.
queue(link,current)
assert status(link,link.session)==back  # superseding SETUP
queue(link,current)
link.extra=1   # bus reset coincident with status acknowledgement
link.sent()
link.enumerate()
queue(link,current)
for i in range(22):
    link.board.timer.flash.ticks+=28125
    if link.event(TIMER)==STALL: break
else: raise AssertionError("pending request survived a timeout")
assert status(link,link.session)==back and len(link.vectors)==3
print("PASS  Stale, malformed and short commands, replacement SETUP, timeout and bus reset")

def refused(cable):
    cable.enumerate()
    before = status(cable,cable.session)
    assert not before.ready
    assert not cable.write(0x40,RESTART,1,TAG,packet(before,cable.ticket))
    assert len(cable.vectors)==1
    assert status(cable,cable.session)==before


for fault in ("enabled","programming","absent","held-enable"):
    refused(Cable(fault))
refused(Cable(medium=lab.Medium(fault="bad stage report")))
assert not Cable(enabled=False).visits
print("PASS  No restart on occupied, missing or unclosed storage, torn report or unassigned link")

for fault in ("disconnect","mode","held-timer"):
    c=Cable(fault)
    c.enumerate()
    before=status(c,c.session)
    queue(c,packet(before,c.ticket))
    if fault=="disconnect": c.cpu.mem_write(POWER,word.pack(0x20))
    if fault=="mode": c.board.watchdog.change(c.cpu)
    c.sent()
    assert len(c.vectors)==1 and c.pc()==sym["mini_stop"]
    assert c.board.calls==[1]
print("PASS  Cable loss before status, changed watchdog and timer shutdown failure prevent restart")

# Waiting for the user's restart should make bounded progress. Avoid
# exactly 50 ms because the timer itself also increments on every read.
def wait_50ms(c):
    c.board.timer.flash.ticks+=28124
    c.event(TIMER)


late=Cable()
late.enumerate()
report=status(late,late.session)
previous=late.board.watchdog.refreshes
for _ in range(599):
    wait_50ms(late)
pulses=late.board.watchdog.refreshes-previous
assert 199<=pulses<=299 and late.board.history[-1]=="off"
queue(late,packet(report,late.ticket))
late.board.timer.flash.ticks+=40000
late.sent()
assert late.pc()==sym["mini_stop"] and late.vectors==[0] and late.board.calls==[1]
assert late.board.watchdog.refreshes==previous+pulses

for fault in ("enabled","absent","held-enable"):
    c=Cable(fault)
    before=c.board.watchdog.refreshes
    for _ in range(12): wait_50ms(c)
    assert c.board.watchdog.refreshes==before
c=Cable()
before=c.board.watchdog.refreshes
c.board.timer.fault="frozen"
for _ in range(4098):
    c.event(TIMER)
    if c.pc()==sym["mini_stop"]: break
assert c.pc()==sym["mini_stop"] and c.board.watchdog.refreshes==before
assert c.vectors==[0]
print("PASS  Bounded wait on idle USB, late handshake, frozen timer and failed card")

# Stop after a bounded number of deliberate restarts. A latched command
# or repeated report read cannot drive an unbounded restart loop.
while back.ready:
    restart(link,back,link.ticket)
    back=confirm(back,status(link,link.session),1)
assert back.cycle==6 and link.board.calls==[1,2,1,1,1,1,1]
assert not link.write(0x40,RESTART,1,TAG,packet(back,link.ticket))
assert not card_reports(link.medium.check_host())["damaged"]
print("PASS  Seven boots in one session, one trial and bounded restart count")
