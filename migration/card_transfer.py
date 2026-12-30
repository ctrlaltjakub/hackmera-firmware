"""Exercise the SD transfer limits with synthetic sectors and empty emulated RAM."""
from types import SimpleNamespace
from unittest import TestCase, main

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from virtual_card import Card, DMA, SECTOR, SECTORS, SLOT, blank

LOW, END = 0x100000, 0x800000
WORDS = SECTOR // 4
FIRST = SECTORS - 256


class CardTransfer(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = blank()

    def setUp(self):
        self.card = Card(self.base)
        self.sectors = {FIRST+i: bytes([i])*SECTOR for i in range(256)}
        self.card.changes.update(self.sectors)
        self.ram = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.ram.mem_map(LOW, END-LOW)
        self.board = SimpleNamespace(cpu=self.ram, preview=SimpleNamespace(queued=0))

    def transfer(self, count, address=LOW, extra_words=0):
        write = self.card.operation in (24, 25)
        src, dst = (address, SLOT) if write else (SLOT+4, address)
        self.board.get = {DMA+4:src, DMA+8:dst, DMA+12:count*WORDS+extra_words}.__getitem__
        return self.card.transfer(self.board, DMA, 0x2654d if write else 0x2698d)

    def test_playback(self):
        data = b"".join(self.sectors.values())
        for address, sizes in ((LOW, (153, 103)), (END-len(data), (256,))):
            self.card.command(18, FIRST)
            start = FIRST
            for count in sizes:
                self.board.preview.queued = 0
                self.assertTrue(self.transfer(count, address+(start-FIRST)*SECTOR))
                start += count
                self.assertEqual((self.card.operation, self.card.block), (18, start))
                self.assertEqual(self.board.preview.queued, 1)
            self.assertEqual(self.ram.mem_read(address, len(data)), data)
            self.assertEqual(self.card.changes, self.sectors)
            self.card.command(12, 0)
            self.assertIsNone(self.card.operation)

    def test_bounds(self):
        for command, count, address, block, extra in (
                (18, 257, LOW, 0, 0), (18, 0, LOW, 0, 0), (18, 153, LOW, 0, 1),
                (18, 153, LOW+2, 0, 0), (18, 153, LOW-4, 0, 0),
                (18, 153, END-153*SECTOR+4, 0, 0), (18, 153, LOW, SECTORS-152, 0),
                (17, 2, LOW, 0, 0), (24, 2, LOW, 0, 0), (25, 129, LOW, 0, 0)):
            with self.subTest(command=command, count=count, address=address, block=block, extra=extra):
                self.card.command(command, block)
                with self.assertRaises(AssertionError):
                    self.transfer(count, address, extra)
                self.assertEqual(self.card.block, block)
                self.assertEqual(self.board.preview.queued, 0)
                self.assertEqual(self.card.changes, self.sectors)
        self.card.command(25, 0)
        self.assertTrue(self.transfer(128))
        self.assertEqual(self.card.block, 128)
        self.assertEqual(len(self.card.changes), len(self.sectors)+128)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    main()
