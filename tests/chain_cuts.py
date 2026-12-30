"""Replay byte-prefix interruptions of observed writes to the model card.

A real controller can lose, reorder or corrupt additional sectors. These
cuts model only a stopped transfer with all previous writes durable.
"""
import struct
import subprocess
import sys
from pathlib import Path


def replay(disk, boot, *, measured=False):
    """Use actual sectors emitted by the ARM code, before another reboot."""
    trace = list(disk.transfers)
    final = disk.journal()
    assert len(trace) == 27 and trace[0][0] == disk.claim
    before = disk.f.stage[-1024:-512]
    claim = trace[0][1]
    # Different cut positions can leave identical bytes in the slot.
    # Run an actual cold start for every distinct outcome of the claim.
    outcomes = {claim[:k]+before[k:] for k in range(513)}
    for block in outcomes:
        disk.clean()
        disk.changes[disk.claim] = block
        cpu = boot(disk)
        if block == before:
            assert cpu.pc() == 0x130000 and disk.writes == [disk.claim]
        else:
            assert cpu.pc() == 0xc0 and not disk.writes
        assert disk.journal() == disk.f.journal
    disk.clean()
    disk.changes[disk.claim] = claim
    stream = bytearray(disk.f.reference + disk.f.journal + final)
    for sector, data in trace[1:]:
        assert disk.log < sector < disk.log+64
        stream += struct.pack("<I", sector-disk.log) + data
        prev = disk.data(sector)
        # Reboot both halfway through and after each journal write.
        # Nothing may re-enter the stage, even with a torn report.
        for n in (256, 512):
            disk.changes[sector] = data[:n] + prev[n:]
            disk.reboot()
            assert boot(disk).pc() == 0xc0 and not disk.writes
    assert disk.journal() == final
    # Use the same system Python as the independent signature checker.
    command = ["python3", __file__]
    if measured:
        command.append("--timing")
    subprocess.run(command, input=stream, check=True, timeout=60)
    print(f"PASS  All {len(outcomes)} distinct claim outcomes and 52 journal restarts")


def check_frames():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"diagnostics/minimal"))
    from chain_report import REF, SIZE, verify
    if sys.argv[1:] == ["--timing"]:
        from measured import complete as verify

    src = sys.stdin.buffer
    ref = src.read(REF.size)
    state, final = src.read(SIZE), src.read(SIZE)
    assert len(state) == len(final) == SIZE and state != final
    mode = verify(ref, final)

    def check(log):
        try:
            actual = verify(ref, log)
        except ValueError:
            assert log != final
        else:
            assert actual == mode and log == final

    # The 513 claim cuts all leave the same untouched journal.
    check(state)
    cuts = 513
    for _ in range(26):
        start = struct.unpack("<I", src.read(4))[0] * 512
        data = src.read(512)
        assert 0 < start < SIZE and len(data) == 512
        # A byte which is already correct cannot change the verdict.
        for n, value in enumerate(data):
            if state[start+n] != value:
                state = state[:start+n] + bytes([value]) + state[start+n+1:]
                check(state)
        cuts += 513
    assert not src.read(1) and state == final
    print(f"PASS  {mode} journal accepts only the complete result across {cuts} write cuts")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    check_frames()
