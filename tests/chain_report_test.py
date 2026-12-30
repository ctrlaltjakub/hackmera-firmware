"""A salvageable prefix must not be enough to accept the entire test."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"diagnostics/minimal"))
from chain_report import verify, sector
from report import card_reports


def replace(data, offset, part):
    return data[:offset]+part+data[offset+len(part):]


def flip(data, offset):
    return replace(data, offset, bytes([data[offset]^1]))


class CompleteJournal(unittest.TestCase):
    def test_runs(self):
        for name, mode in (("battery", "battery"), ("chain", "USB")):
            with self.subTest(name=name):
                host = Path("build",name+".ref").read_bytes()
                log = Path("build",name+".log").read_bytes()
                self.assertEqual(verify(host,log),mode)

                # Even in a damaged file the permissive decoder can
                # reconstruct every record from the last three prefixes.
                holes = log
                for n in range(12,26):
                    if n not in (17,21,25):
                        holes = replace(holes,n*512,bytes(512))
                self.assertEqual(card_reports(log),card_reports(holes))

                def reject(data, ref=host):
                    with self.assertRaises(ValueError):
                        verify(ref,data)
                reject(holes)
                reject(log[:-1])
                reject(log+b"\0")
                reject(log,host[:-1])
                reject(log,flip(host,6))
                reject(log,replace(host,4,b"\2" if name=="battery" else b"\1"))
                reject(replace(log,512,b"\xff"*5120))
                for n in range(64):
                    reject(flip(log,512*n))
                for n in range(12,26):
                    off = n*512
                    reject(replace(log,off,bytes(512)))
                    reject(replace(log,off,sector(flip(log[off:off+508],44))))
                for off in (511,600,708,795,1063,1294,1537,4343,5631,7000,13100,32767):
                    reject(flip(log,off))

                # Signature verification must stand even if the caller
                # accidentally saved a digest of a damaged update.
                damaged = flip(log,711)
                digest = sha256(damaged[512:768]+damaged[1536:5632]).digest()
                with self.assertRaisesRegex(ValueError,"signature"):
                    verify(host[:-32]+digest,damaged)


if __name__=="__main__":
    unittest.main()
