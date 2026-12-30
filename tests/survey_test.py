"""A hardware survey must report each observation and the actual RAM result."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"diagnostics/minimal"))
from chain_report import sector
from survey_report import decode


class Survey(unittest.TestCase):
    def setUp(self):
        self.ref=Path("build/survey.ref").read_bytes()
        self.log=Path("build/survey.log").read_bytes()

    def test_complete(self):
        samples=decode(self.ref,self.log)
        self.assertEqual(len(samples),14)
        self.assertEqual([s["power_end"] for s in samples],[32]*7+[36]*7)
        self.assertEqual([s["turn"] for s in samples],[1,1,2,2]+[3]*10)
        self.assertTrue(all(s["usb"] is not None for s in samples))
        self.assertTrue(all(s["irq_hold"]==1 and not s["cache"] for s in samples))
        self.assertGreaterEqual(samples[8]["us"]-samples[7]["us"],99000)
        self.assertGreaterEqual(samples[9]["us"]-samples[7]["us"],999000)
        gated=decode(self.ref,Path("build/survey-gated.log").read_bytes())
        self.assertTrue(all(s["usb"] is None for s in gated))

    def test_partial(self):
        for i in range(14):
            prefix=self.log[:512*(12+i)].ljust(len(self.log),b"\0")
            self.assertEqual(len(decode(self.ref,prefix,partial=True)),i)
            with self.assertRaises(ValueError):
                decode(self.ref,prefix)

    def test_invalid(self):
        for i in range(64):
            data=bytearray(self.log)
            data[512*i+16]^=1
            with self.assertRaises(ValueError):
                decode(self.ref,data)
        for pos in (0,4,8,40,44,72,88,100,112,344,364,507):
            data=bytearray(self.log)
            start=512*12
            data[start+pos]^=1
            data[start:start+512]=sector(data[start:start+508])
            with self.assertRaises(ValueError):
                decode(self.ref,data)


if __name__=="__main__":
    unittest.main()
