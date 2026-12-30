"""Emit relative clock measurements only from a completed preview run."""
from argparse import ArgumentParser
import json
from pathlib import Path
from struct import unpack_from
from extract import checked


def extract(req, data, kind):
    checked(req, kind+b"Q", 64)
    checked(data, kind+b"I", 512)
    if req[24:60]!=data[24:60] or data[66:68]!=bytes([4,8]):
        raise ValueError("No matching complete timing report")
    pairs = [unpack_from("<IH",data,112+row*48+6*stage) for row in range(8) for stage in range(6)]
    start, fine = pairs[0]
    return [[(n-start)&0xffffffff, (value-fine)&65535] for n,value in pairs]


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    folder=parser.parse_args().directory
    def load(stem, kind):
        return extract((folder/(stem+".REQ")).read_bytes(),(folder/(stem+".ID")).read_bytes(),kind)
    print(json.dumps({"schema":1,"original":load("HMSPEED",b"HMT"),"reduced":load("HMFAST",b"HMF")},indent=2))
