"""Never let diagnostic measurements hide an invalid or partial trace."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"diagnostics/minimal"))
from chain_report import verify, sector
from measured import inspect, complete


class Measurements(unittest.TestCase):
    def setUp(self):
        self.ref = Path("build/measured.ref").read_bytes()
        self.data = Path("build/measured.log").read_bytes()

    def test_require_complete(self):
        self.assertEqual(complete(self.ref,self.data),"battery")
        with self.assertRaises(ValueError):
            verify(self.ref,self.data)
        for n in range(14):
            prefix = self.data[:512*(12+n)].ljust(len(self.data),b"\0")
            self.assertEqual(len(inspect(self.ref,prefix)[0]),n)
            with self.assertRaises(ValueError):
                complete(self.ref,prefix)

    def test_damaged(self):
        for i in [0,511,650,800,1024,1800,5632,26*512,32767]:
            changed = bytearray(self.data)
            changed[i] ^= 1
            with self.assertRaises(ValueError):
                complete(self.ref,bytes(changed))
        for i in range(12,26):
            a=i*512
            for pos in [44,480,484,488,492,496,500,504]:
                changed = bytearray(self.data)
                changed[a+pos:a+pos+4] = bytes(4)
                for reseal in [False,True]:
                    if reseal:
                        changed[a:a+512] = sector(changed[a:a+508])
                    with self.assertRaises(ValueError):
                        complete(self.ref,bytes(changed))
        changed = bytearray(self.data)
        changed[13*512+480:14*512] = self.data[12*512+480:13*512]
        changed[13*512:14*512] = sector(changed[13*512:13*512+508])
        with self.assertRaisesRegex(ValueError,"Discontinuous"):
            complete(self.ref,bytes(changed))


if __name__=="__main__":
    unittest.main()
