"""Shared native SD command, response, data and status model.
A supplied medium can persist only complete writes across fresh CPUs.
"""
import struct
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from board_samples import board


# Replay only the observed enable word, never physical contents.
OCCUPIED = {"enabled": (board["snapshots"][0]["sd_control"], 0),
            "active": (0, 1), "programming": (0, 2),
            "response": (0, 64), "unread": (0, 128)}


def attach(unit, channel, gb, blocks, inject="", medium=None, *, read_only=False, trial=False):
    base=0xc0250000+channel*0x10000
    unit.mem_map(base,4096)
    sectors=getattr(medium,"sectors",gb*2097152)
    assert 0<sectors<2**32 and sectors%1024==0
    responses=[]
    data=[]
    history=[]
    offset=arg=draining=drains=0
    program_wait=0
    config,status=OCCUPIED.get(inject,(0,0))
    def in_trial():
        # A first-stage loader may hand the same idle slot to the regular
        # card driver. Only the loader may use the restricted trial mode.
        return trial() if callable(trial) else trial
    def on_io(uc,access,address,size,value,_):
        nonlocal arg,config,status,offset,draining,drains,program_wait
        assert size==4
        reg=address-base
        if access==UC_MEM_READ:
            if reg==0x14:
                if program_wait:
                    program_wait-=1
                    if not program_wait:
                        status&=~2
                        if inject=="write-crc": status|=1024
                if draining:
                    draining-=1
                    if not draining:
                        drains+=1
                        if inject!="stuck": status|=256
                        if inject=="late": status|=1024
                reply=status | (64 if responses else 0) | (128 if data else 0)
                if history and history[-1]==17 and len(data)==67:
                    # Report a one-sample fault with a ready word. Reading
                    # STATUS again instead of acting on it would lose it.
                    if inject in ("word-crc","word-index","word-timeout","word-wait") and not drains:
                        drains+=1
                        reply|={"word-crc":1024,"word-index":16,"word-timeout":512,"word-wait":0}[inject]
                        if inject=="word-wait": reply&=~128
            elif reg==0x18: reply=config
            elif reg==0x1c: reply=0
            elif reg==0x10: reply=responses.pop(0)
            elif reg==0x04:
                reply=data.pop(0)
                if not data:
                    status|=8
                    if history[-1]==17 and inject in ("delay","late","stuck"):
                        draining=9
                    else: status|=256
            else: raise AssertionError(hex(reg))
            uc.mem_write(address,struct.pack("<I",reply))
        elif inject in OCCUPIED:
            raise AssertionError(("write to occupied slot", inject, hex(reg), hex(value)))
        elif reg==0x18:
            if config&0x800 and not value&0x800:
                assert value==config&~0x800 and not blocks
                if not (read_only or in_trial()):
                    assert not data and not responses and history[-1]==13 and not status&3
                if program_wait: history.append("busy at shutdown")
                history.append("off")
                if inject=="held-enable": return
            config=value
        elif reg==0x1c: assert not value
        elif reg==0x14:
            assert value==0xffff
            status=0
            draining=0
        elif reg==0x0c: arg=value
        elif reg==0:
            assert not read_only and status&256
            blocks[offset].append(value)
            if len(blocks[offset])==128:
                if medium is not None:
                    medium.write(offset,struct.pack("<128I",*blocks.pop(offset)))
                status=12
                if in_trial() and inject in ("write-delay","write-crc","write-stuck"):
                    # For the returning fixture the timer advances by 80 us
                    # per read. There are two reads per 32 status polls.
                    program_wait={"write-delay":48000,"write-crc":6400,
                                  "write-stuck":500000}[inject]
                    status|=2
        elif reg==8:
            assert config&0x800 and not config&0x200
            assert not responses and not data
            if value==0x800:
                assert config&255==179
                history.append("clock")
                return
            cmd=value&63
            if read_only or in_trial():
                assert cmd in (0,2,3,7,8,9,13,17,41,55) or (in_trial() and cmd==24)
                assert bool(value&512)==(cmd==24) and not config&256 and config&255==179
            assert value&128
            history.append(cmd)
            status=4
            if cmd==0:
                assert history[-2:]==["clock",0]
                assert len(history)==2 or history[-3]=="off"
            elif inject=="absent":
                assert cmd in (8,55)
                status=512
            elif cmd==8:
                if inject=="crc": status=32
                elif gb<=1: status=512
                elif inject=="silence": status=0
                else: responses.append(0x1aa)
            elif cmd==55: responses.append(32)
            elif cmd==41:
                assert history[-2]==55
                responses.append(0x80ff8000 if gb<=2 else 0xc0ff8000)
            elif cmd==2:
                changed=in_trial() and inject=="swap" and medium.pass_id==1
                responses.extend([0]*4 if inject=="bad_id" else [0x1234+int(changed),2,3,4])
            elif cmd==3: responses.append(0xcafe0000)
            elif cmd==9:
                assert arg==0xcafe0000
                if gb<=2:
                    responses.extend([0x32,0x903ff if gb==1 else 0xa03ff,0xc0038000,0])
                else:
                    k=sectors//1024-1
                    responses.extend([0x40000032,0x90000|(k>>16),(k&65535)<<16,0])
            elif cmd==7: responses.append(0)
            elif cmd==13: responses.append(0x900)
            elif cmd==16:
                assert gb<=2 and arg==512
                responses.append(0)
            elif cmd==51:
                assert config>>16==8 and history[-2]==55
                responses.append(0)
                data.extend([0x502,0])
            elif cmd==6:
                assert arg==2 and history[-2]==55
                responses.append(0)
            elif cmd in (17,24):
                assert config>>16==512 and value&256
                if not (read_only or in_trial()): assert config&255==5 and config&0x100
                offset=arg if gb>2 else arg//512
                assert (sectors-2 if medium is None else 0)<=offset<sectors
                responses.append(0)
                if cmd==24:
                    assert (medium is not None or offset not in blocks) and value&512
                    blocks[offset]=[]
                    status|=256
                elif inject.startswith("read-timeout-") and medium.reads==int(inject.split("-")[-1]):
                    status=512
                elif inject=="data":
                    status=1024
                elif medium is not None:
                    data.extend(struct.unpack("<128I",medium.read(offset)))
                else: data.extend(blocks[offset])
            else: raise AssertionError((cmd,hex(value)))
        else: raise AssertionError(hex(reg))
    unit.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,on_io,begin=base,end=base+4095)
    return history, lambda: drains
