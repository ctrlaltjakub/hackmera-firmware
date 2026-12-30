"""Copy only allocated extents from a regular disk image, with no mounts."""
import errno
import os

def partition(source,dest,start,count,at=0):
    assert source.is_file() and start>=0 and count>0
    base=start*512
    limit=base+count*512
    assert limit<=source.stat().st_size
    with source.open("rb") as src, dest.open("r+b" if at else "wb") as target:
        if at: assert (at+count)*512<=dest.stat().st_size
        else: target.truncate(count*512)
        pos=base
        while pos<limit:
            try: pos=os.lseek(src.fileno(),pos,os.SEEK_DATA)
            except OSError as e:
                if e.errno==errno.ENXIO: break
                raise
            if pos>=limit: break
            end=min(os.lseek(src.fileno(),pos,os.SEEK_HOLE),limit)
            target.seek(at*512+pos-base)
            while pos<end:
                data=os.pread(src.fileno(),min(262144,end-pos),pos)
                assert data
                target.write(data)
                pos+=len(data)
