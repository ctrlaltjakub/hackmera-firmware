"""Model the observed physical FAT32 layout on a synthetic disk in RAM."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import struct
import subprocess
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_PC)
import checked_boot
from virtual_card import Card, SECTOR, SECTORS, CLUSTER
import mirror

OFFSET = 8192
RESERVED = 1478
SPAN = 7453
FIRST = OFFSET+RESERVED
SECOND = FIRST+SPAN
ROOT = SECOND+SPAN


@contextmanager
def measured():
    original = Card.__init__

    def layout(card, base):
        original(card, base)
        assert card.first == RESERVED and card.length == SPAN
        mbr = bytearray(OFFSET*SECTOR)
        struct.pack_into('<B3xII', mbr, 450, 12, OFFSET, SECTORS-OFFSET)
        mbr[510:512] = bytes.fromhex('55aa')
        card.base = bytes(mbr)+base
        card.partition = OFFSET
        card.root += OFFSET
        card.first += OFFSET
        assert card.root == ROOT and card.first == FIRST

    def blank():
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'fixture.img'
            with path.open('xb') as f:
                f.truncate((SECTORS-OFFSET)*SECTOR)
            subprocess.run(['mkfs.fat', '-a', '-F', '32', '-R', str(RESERVED),
                            '-s', str(CLUSTER), '-h', str(OFFSET), '-i', '12340001', path],
                           capture_output=True, check=True, timeout=30)
            with path.open('rb') as f:
                return f.read(12<<20)

    with patch.object(checked_boot, 'blank', blank), \
         patch.object(checked_boot, 'SECTORS', SECTORS-OFFSET), \
         patch.object(Card, '__init__', layout):
        yield


def relocate(card):
    """Move a real one-cluster log to the final legal cluster on the model."""
    base = bytearray(card.base)
    d = ROOT*SECTOR
    pos = base.index(b'HACKLOG TXT', d, d+CLUSTER*SECTOR)
    cluster = struct.unpack_from('<H', base, pos+26)[0]
    assert 3 <= cluster < 128
    last = (SECTORS-ROOT)//CLUSTER+1
    assert last == 953857 and last//128 == SPAN-1
    struct.pack_into('<H', base, pos+20, last >> 16)
    struct.pack_into('<H', base, pos+26, last & 65535)
    for table in (FIRST, SECOND):
        assert struct.unpack_from('<I',base,table*SECTOR+4*cluster)[0] >= 0x0ffffff8
        assert not struct.unpack_from('<I',base,table*SECTOR+4*last)[0]
        struct.pack_into('<I', base, table*SECTOR+4*cluster, 0)
        struct.pack_into('<I', base, table*SECTOR+4*last, 0xfffffff)
    for i in range(CLUSTER):
        card.changes[ROOT+(last-2)*CLUSTER+i] = card.read(ROOT+(cluster-2)*CLUSTER+i)
    card.base = bytes(base)


ERROR = {'read1':9, 'write1':10, 'silent1':11, 'miss1':11, 'read2':9, 'conflict':12,
         'write2':13, 'silent2':14, 'miss2':14, 'early':10}


def edge(kind):
    """Use actual v008 truncation to evict a page that overlaps both FATs."""
    original = checked_boot.attach_board
    tail = SECOND & ~63
    writes, stale, marks, checks = [], [], [], []

    def observe(g, image):
        result = original(g, image)
        card = g.card
        relocate(card)
        if kind == 'conflict':
            # Pre-existing difference in a separate word of the final sector.
            b = bytearray(card.read(ROOT-1))
            struct.pack_into('<I', b, 0, 0xfffffff)
            card.changes[ROOT-1] = bytes(b)
        if kind != 'conflict':
            mirror.inspect(card)

        def transfer(cpu, pc, n, user):
            block, data, count, lr = (cpu.reg_read(reg) for reg in (
                UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_LR))
            write = pc == 0x26f70
            if write and block < ROOT and block+count > (FIRST & ~63):
                # Include native transfers, so no unhooked full-page write
                # can silently touch FAT2 or the six reserved sectors.
                writes.append((block, count))
                assert ((block == FIRST and count == 58) or
                        (block == tail and count == 35) or
                        (block in (SECOND,ROOT-1) and count == 1)), writes
                if block == tail:
                    # v008 cached this page before updating FAT2's first
                    # sector. Confirm that actually replaying it would lose
                    # the preceding allocation change.
                    stale.append(cpu.mem_read(data+35*SECTOR,SECTOR) != card.read(SECOND))
            if not (result[1] and result[1][0] <= lr < result[1][0]+65536):
                return
            op = None
            if block == tail:
                op = 'write1' if write else 'read1'
            elif block == SECOND-1 and not write:
                op = 'miss1'
            elif block == ROOT-1:
                if write:
                    op = 'write2'
                else:
                    op = 'miss2' if checks else 'read2'
                    checks.append(block)
            elif block == FIRST and write:
                op = 'early'
            if marks or not op:
                return
            if kind == op or (op == 'write1' and kind == 'silent1') or (op == 'write2' and kind == 'silent2'):
                marks.append(op)
                silent = kind.startswith(('silent','miss'))
                cpu.reg_write(UC_ARM_REG_R0, 0 if silent else 1)
                cpu.reg_write(UC_ARM_REG_PC, lr)

        for pc in (0x26f70,0x26d10):
            g.cpu.hook_add(UC_HOOK_CODE, transfer, None, pc, pc)
        return result

    with patch.object(checked_boot, 'attach_board', observe):
        g, _ = checked_boot.check(mirror.LAB.read_bytes(),
                                  {'HACKMERA.DAT':mirror.CFG, 'HACKLOG.TXT':b'z'*4096})
    card = g.card
    assert not any(i in card.changes for i in range(FIRST & ~63,FIRST))
    assert writes.count((tail,35)) == 1 and len(stale) == 1
    if kind != 'early':
        assert stale[0], writes
    counters = mirror.probe(g)
    if kind == 'clean':
        assert not marks and counters[3:8] == (1,4,4,4,4) and not any(counters[8:15])
        assert writes == [(FIRST,58),(SECOND,1),(tail,35),(ROOT-1,1)] + [(FIRST,58),(SECOND,1)]*2
        mirror.inspect(card)
    else:
        assert counters[3] == 3 and counters[ERROR[kind]], counters
        assert len(marks) == int(kind != 'conflict'), marks
        assert writes.count((ROOT-1,1)) == int(kind in ('write2','silent2','miss2')), writes
        assert writes.count((SECOND,1)) == int(kind != 'early')
        if kind == 'conflict':
            assert 953856 in mirror.mismatches(card)
        if kind in ('write1','silent1','miss1','read1','read2','conflict','early'):
            assert (ROOT-1,1) not in writes
    print(f'PASS  measured MBR layout, both FAT edges, {kind}', flush=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions for this test')
    with measured():
        edge('clean')
        for kind in ERROR:
            edge(kind)
        for kind in mirror.CASES:
            mirror.fault(kind)
        assert mirror.shots(mirror.STANDARD) == mirror.shots(mirror.LAB)
        mirror.movie()
        for case in ('writing','recording'):
            mirror.handover(case)
