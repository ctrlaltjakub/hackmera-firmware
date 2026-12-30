"""Observe electrical start, stop, turnaround and sample edges independently."""
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
import struct
from board_samples import board
B=0xc0000020
T=0xc0020070
def pack(value):
    return struct.pack("<I",value)

class SensorWire:
    def __init__(self,cpu,sp=True,ov=False,bank=0,fault='',shared=False,shared_timer=False):
        self.cpu=cpu
        self.fault=fault
        self.bank=bank
        self.respond={0x3c:sp,0x36:ov}
        self.timer=0xfffc
        self.reg={B+4*i:value for i,value in
                  enumerate(board["snapshots"][-1]["gpio"][1]) if i}
        if fault=='output': self.reg[B+8]&=~4
        if fault=='function': self.reg[B+16]|=2
        if fault=='idle': self.reg[B+4]&=~2
        self.initial=self.reg.copy()
        self.transaction=None
        self.records=[]
        self.pointers={}
        self.idle=0
        self.bits=0
        self.byte=0
        self.reply=1
        self.nack=False
        self.clock=0
        self.last=0
        if not shared:cpu.mem_map(B&~4095,4096)
        if not shared_timer:
            cpu.mem_map(T&~4095,4096)
            cpu.mem_write(T-16,pack(0 if fault=='divider' else board['snapshots'][-1]['timer_control']))
        for reg,val in self.reg.items():
            cpu.mem_write(reg,pack(val))
        for addr,end in ([(B,B+19)] if shared_timer else [(B,B+19),(T,T+3)]):
            cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,self.handle,None,addr,end)

    def decode(self):
        tx=self.transaction
        assert tx and self.bits==1 and not self.byte
        self.records.append(tuple(tx))
        device=tx[0]>>1
        assert device in (0x3c,0x36)
        if tx[0]&1:
            assert len(tx)==1 and (self.nack or self.last==1)
        elif not self.nack:
            if device==0x3c:
                assert len(tx) in (2,3) and tx[1] in (0xfd,2,3)
                if len(tx)==3:
                    assert tx[1]==0xfd and tx[2]<=2
                    self.bank=tx[2]
                self.pointers[device]=tx[1]
            else:
                assert len(tx)==3 and tx[1]==0x30 and tx[2] in (10,11)
                self.pointers[device]=tx[1]*256+tx[2]
        self.transaction=None
        self.reply=1

    def register(self,device,address):
        if address in (2,3):assert self.bank==0
        return {0xfd:self.bank,2:0x14,3:0x0a,0x300a:0x97,0x300b:0x32}[address]

    def refuse(self,tx):
        return not self.respond[tx[0]>>1] or self.fault=='nack' and len(tx)>1

    def latch(self,value):
        prior=self.reg[B+4]
        self.reg[B+4]=value
        if prior&2 and value&2 and (prior^value)&4:
            if value&4:self.decode()
            else:
                assert self.transaction is None
                self.transaction=[]
                self.bits=self.byte=self.last=0
                self.nack=False
            return
        if prior&2 or not value&2:return
        assert self.transaction is not None
        tx=self.transaction
        inp=not self.reg[B+8]&4
        read=tx and tx[0]&1 and not self.nack
        if self.bits==8:
            if read:
                assert not inp and value&4
                self.last=1
            else:
                assert inp
                tx.append(self.byte)
                self.nack=self.refuse(tx)
                # A peripheral can acknowledge its address but refuse
                # every register. That is not an empty address.
                if len(tx)>1 and self.fault==("ack-sp" if tx[0]>>1==0x3c else "ack-ov"):
                    self.nack=True
                if len(tx)==1 and self.fault=="intermittent" and tx[0]==0x78 and not self.records:
                    self.nack=True
                self.reply=int(self.nack)
            self.byte=self.bits=0
        else:
            if read and not self.last:
                assert inp
                device=tx[0]>>1
                address=self.pointers[device]
                data=self.register(device,address)
                if self.fault=='echo':data=address
                self.reply=(data>>(7-self.bits))&1
            else:
                assert not inp
                self.byte=self.byte*2+bool(value&4)
            self.bits+=1

    def handle(self,cpu,access,addr,size,val,_):
        assert size==4
        if access==UC_MEM_READ:
            if addr==T:
                if self.fault!='stopped':self.timer=(self.timer+4)&0xffff
                cpu.mem_write(addr,pack(self.timer))
            elif addr==B:
                value=self.reg[B+4]
                if not self.reg[B+8]&4:value=(value&~4)|(self.reply<<2)
                if self.fault=='stuck':value&=~4
                cpu.mem_write(B,pack(value))
            return
        assert addr in (B+4,B+8,B+12) and (val^self.initial[addr])&~(6 if addr==B+4 else 4)==0
        if addr==B+4:self.latch(val)
        else:self.reg[addr]=val
