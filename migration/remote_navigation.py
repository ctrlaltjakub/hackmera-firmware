"""Use the normal virtual host, physical buttons and an in-memory FAT32 card.

The host never sends an event number. Only the displayed screen can
authorize a key. The guest owns screen transitions and settings writes.
"""
from remote_usb import bridge, menu, settle, module_path, cursor
from shooting import MENU, PHOTO
from preview import ROTATE


def symbols(g):
    offset = {name:int(value,16) for value, _, name in
              (row.split() for row in module_path("candidate").with_suffix(".map").read_text().splitlines())}
    call = g.get(0x1d614)
    assert call >> 24 == 0xeb
    base = 0x1d61c + ((call & 0xffffff) << 2) - offset['receive']
    return {key:base + value for key,value in offset.items()}


def press(h, key, mode, *, held=0, ticks=100, result=2):
    h.send(h.packet(key,held))
    acknowledge(h,key,mode,ticks=ticks,result=result)


def acknowledge(h, key, mode, *, ticks=100, result=2):
    started=h.g.get(h.g.clock)
    h.g.advance(ticks)
    h.status(mode)
    # The camera can still be writing the previous setting. As in the
    # app, poll for acknowledgement without sending the gesture twice.
    # A busy (but already acknowledged) first save can also include the
    # startup report. It must not be presented as ready during the write.
    for _ in range(max(0,(560-ticks)//9)):
        if h.result==1 and h.g.get(h.g.clock)-started>280:
            raise AssertionError("Phone gesture timed out")
        if h.result!=1 and not h.locked:
            break
        h.g.advance(9)
        h.status(mode)
    assert h.result==result and not h.locked, (key,mode,h.result,h.locked,h.controls)


def watch_settings(g):
    rotate=g.preview.rotate
    drawn=set()
    def overlay(board):
        src=board.reg[ROTATE]
        # Quick settings replace the numbered stripes that Preview
        # normally verifies. Confirm the opaque page and highlighted row.
        if src in board.preview.patterns:
            data=bytes(board.cpu.mem_read(src,160*80*2))
            if data[79*320:]==b'\x09\xf6'*160:
                assert data[:320]==bytes(320)
                bars=[y for y in range(15,80) if data[y*320+4:y*320+6]==bytes(2)]
                assert len(bars) in (8,12,18),bars
                drawn.add(bars[0])
                del board.preview.patterns[src]
        rotate(board)
    g.preview.rotate=overlay
    return drawn


def settings():
    h=menu(trial="candidate")
    g=h.g
    addr=symbols(g)
    drawn=watch_settings(g)
    h.snapshot(2)
    h.send(h.packet(4))
    settle(h,4)
    h.status(3)
    assert h.navigation and h.controls==0xbe
    before=g.card.changes.copy()
    press(h,2,11,held=1)
    h.snapshot(11)
    assert h.controls==0xbc
    def row():
        return g.get(addr['menu'])
    def state():
        return bytes(g.cpu.mem_read(addr['state'],28))
    initial=state()
    assert row()==0
    for key,hold in ((0,0),(1,int(bool(h.shortcuts&2))),(2,1),(3,1),(4,1),(5,1)):
        press(h,key,11,held=hold,result=5,ticks=15)
        assert row()==0 and state()==initial
    for expected in [10,*range(11),0]:
        press(h,2 if expected==10 and row()==0 else 3,11,ticks=58)
        assert row()==expected
    assert state()==initial and before==g.card.changes
    assert drawn=={15,24,33,42,51,70,28,41,54,67},drawn
    # A real button wins, even if an old phone frame is still displayed.
    stale=h.packet(4)
    g.button(3,22,82)
    assert row()==1
    h.send(stale)
    g.advance(80)
    h.status(11)
    assert h.result in (3,4) and state()==initial
    press(h,4,11)
    assert row()==1 and state()[23]==1-initial[23]
    press(h,4,11)
    assert row()==1 and state()[23]==initial[23] and g.get(addr["usb_shot"])==0
    assert state()[16:]==initial[16:] and g.card.changes!=before
    press(h,5,3)
    assert row()==0xffffffff and g.mode==PHOTO
    h.send(h.packet(5))
    settle(h,5)
    h.status(2)
    assert g.mode==MENU and cursor(g)==1
    press(h,2,2,ticks=160)
    assert cursor(g)==3 and h.controls==0x9e
    h.send(h.packet(4))
    settle(h,4)
    h.snapshot(11)
    assert h.result==2 and row()==0 and g.mode==PHOTO
    press(h,5,3)
    assert not g.stopped and not h.transitions and g.mode==PHOTO
    print("PASS  both settings entries, all rows, physical input wins, RAW toggle, safe Back",flush=True)


def empty():
    h=menu(trial="candidate")
    g=h.g
    h.send(h.packet(4))
    settle(h,4)
    h.status(3)
    before=g.card.changes.copy()
    g.stream=False
    h.send(h.packet(4))
    g.advance(330)
    h.snapshot(6)
    assert h.navigation and h.gallery==0x40000
    assert h.controls==0xa0 and not h.locked and h.result==2,(h.controls,h.result)
    for key,held in ((4,1),(0,0),(1,0),(2,0),(4,0)):
        press(h,key,6,held=held,ticks=10,result=5)
    press(h,5,2,ticks=300)
    assert before==g.card.changes and g.mode==MENU and not h.transitions
    print("PASS  Photo to empty Gallery and Back, no writes or destructive gestures")


def linked(h, packets):
    """The Kotlin test sends every gesture. Only peripheral events and time
    advance here. Verify the camera changed the setting and selected the file."""
    from remote_gallery_controls import PLAY, UP, DOWN, BACK, SHUTTER, thumbnail

    g = h.g
    addr = symbols(g)
    watch_settings(g)

    def expect(key, mode, held=0):
        packet = next(packets)
        assert tuple(packet[16:19]) == (key, held, mode)

    expect(PLAY, 2)
    settle(h, PLAY)
    before = g.get(addr["state"]+23) & 255
    expect(UP, 3, held=1)
    acknowledge(h, UP, 11)
    assert g.get(addr["menu"]) == 0
    expect(DOWN, 11)
    acknowledge(h, DOWN, 11)
    assert g.get(addr["menu"]) == 1
    for raw in (1-before, before):
        expect(PLAY, 11)
        acknowledge(h, PLAY, 11)
        assert g.get(addr["state"]+23) & 255 == raw
    expect(BACK, 11)
    acknowledge(h, BACK, 3)
    assert not g.get(addr["usb_shot"])
    for i in range(2):
        expect(SHUTTER, 3)
        g.preview.sent, g.preview.strips = False, 0
        settle(h, SHUTTER)
        dcim, _ = g.card.entry(g.card.root, b"DCIM       ")
        assert g.card.read_file(dcim, f"PICT{i:04d}JPG".encode(), 200000)
    saved, start = g.card.changes.copy(), len(g.card.commands)
    g.stream = False
    for key, index in ((PLAY, 1), (UP, 0), (DOWN, 1)):
        expect(key, 3 if key == PLAY else 6)
        thumbnail(g, lambda: g.advance(325 if key == PLAY else 145))
        h.status(6)
        assert h.gallery == (1 << 16 | index) and h.controls == 0xac
        assert g.get(g.get(0x9b74)+2) & 65535 == index
    expect(BACK, 6)
    acknowledge(h, BACK, 2, ticks=300)
    assert next(packets, None) is None
    assert g.mode == MENU and not h.transitions and not g.stopped
    assert saved == g.card.changes and not {24, 25}.intersection(g.card.commands[start:])
    print("PASS  Android settings, two JPEGs, Gallery browsing, Back and no gallery writes")


if __name__=="__main__":
    import argparse
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    args = argparse.ArgumentParser(allow_abbrev=False)
    args.add_argument("--bridge", action="store_true")
    args.add_argument("--candidate-remote", action="store_true")
    options = args.parse_args()
    if options.bridge:
        assert options.candidate_remote
        bridge("candidate", navigation=linked)
    else:
        settings()
        empty()
