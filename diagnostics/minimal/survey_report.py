"""Validate the one-use hardware survey. No device I/O."""
import json
from pathlib import Path
import struct
from chain_report import REF, SIZE, sector, snapshots, read

PHASES=("start 1","staged","start 2","trial returned","start 3","fallback returned",
        "awaiting cable","cable detected","100 ms","1 s","before slot",
        "before mount","after mount","before saving")
OFFSETS={
    "system":(8,12,16,20,32,40,80,88,92,100,104,172,224),
    "gpio":tuple(32*b+i for b in range(4) for i in (0,4,8,12,16))+(0x108,0x10c,0x114),
    "sd":(20,24,28), "display":(0,4,12,20), "flash":(0,4,8,44), "adc":(0,4,24),
    "usb":(0,16,128,320,816,1280,944,948,32,36,960,844,848,956,1024,1028),
}


def decode(ref,data,*,partial=False):
    if len(ref)!=REF.size or len(data)!=SIZE:
        raise ValueError("Wrong length")
    tag,mode,key,_=REF.unpack(ref)
    if (tag!=b"HMC1" or mode!=1 or len(set(key))<2 or data[:512]!=sector(b"HMD1"+key)
            or data[512:5632]!=b"\xff"*5120 or any(data[5632:6144]) or any(data[26*512:])):
        raise ValueError("Wrong test or changed data outside the assigned rows")
    out=[]
    for i,expected in enumerate(snapshots(key,True)):
        start=(12+i)*512
        row=data[start:start+512]
        if partial and not any(data[start:]):
            break
        turn=min(3,1+i//2)
        step=i-(0 if i<6 else 6 if i<10 else 10)
        if (row!=sector(row[:508]) or row[:44]!=struct.pack("<4sI32sI",b"HMO1",i,key,turn)
                or row[44:76]!=expected[44+32*step:76+32*step] or any(row[364:508])):
            raise ValueError(f"Bad sample or startup record in row {i}")
        time=struct.unpack_from("<I",row,76)[0]
        usb,hold,cache,power,end=struct.unpack_from("<5I",row,344)
        sample=dict(phase=PHASES[i],turn=turn,us=time,end_us=end,
                    irq_hold=hold,cache=cache,power_end=power)
        at=80
        for group,offsets in OFFSETS.items():
            n=len(offsets)
            fields=struct.unpack_from(f"<{n}I",row,at)
            sample[group]=dict(zip(map(hex,offsets),fields))
            at+=4*n
        assert at==344
        sys=sample["system"]
        if usb not in (0,1) or (not usb and any(row[280:344])):
            raise ValueError(f"Invalid USB sample marker in row {i}")
        if not usb:
            sample["usb"]=None
        if (sys["0x10"]!=0xffff or sys["0x28"]!=0x8005 or sys["0x5c"]!=0x8c1d
                or end<time or (i and out[-1]["turn"]==turn and time<out[-1]["end_us"])):
            raise ValueError(f"Invalid profile or time in row {i}")
        out.append(sample)
    return out


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference",type=Path)
    parser.add_argument("copy",type=Path)
    args=parser.parse_args()
    try:
        rows=decode(read(args.reference,REF.size),read(args.copy,SIZE))
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(rows,indent=2))
