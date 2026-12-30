"""Non-identifying observations. Use only in tests on simulated hardware."""
from pathlib import Path
import json

root = Path(__file__).resolve().parents[1] / "diagnostics" / "observed"
board = json.loads((root / "v008-9109.json").read_text())
usb = json.loads((root / "usb-9109.json").read_text())
shutter = json.loads((root / "shutter-9109.json").read_text())
assert board["schema"] == usb["schema"] == shutter["schema"] == 1
assert shutter["host"] == board["host"]
assert board["host"] == "legacy-v008"


audio = json.loads((root / "audio-9109.json").read_text())
assert audio["host"]==board["host"] and audio["schema"]==1


preview = json.loads((root / "preview-9109.json").read_text())
assert preview["host"] == board["host"] and preview["schema"] == 1


def registers(sample):
    def group(base, indices, values):
        assert len(indices) == len(values)
        return {base+i: v for i, v in zip(indices, values)}

    data = {
        0xc0020070: sample["timer"],
        0xc0020060: sample["timer_control"],
        0xc0250018: sample["sd_control"],
    }
    data.update(group(0xd0000000, (8,12,16,20,32,40,80,88,92,100,104,172,224), sample["power"]))
    for index, pins in enumerate(sample["gpio"]):
        data.update(group(0xc0000000 + 32*index, (0,4,8,12,16), pins))
    data.update(group(0xc0090000, (0,4,12,20), sample["display"]))
    data.update(group(0xc00d0000, (0,4,24), sample["adc"]))
    data.update(group(0xc0010000, (0,4,8,44), sample["flash"]))
    return data


def connected():
    # Keep untouched fields from the last startup snapshot for the model.
    sample = board["snapshots"][-1]
    result = registers(sample)
    live = usb["idle"]
    for offset, value in zip((8,12,16,20,40,92,100,104), live["power"]):
        result[0xd0000000+offset] = value
    for i, bank in enumerate(live["gpio"]):
        for j, value in enumerate(bank):
            result[0xc0000000+32*i+4*j] = value
    for offset, value in zip((0,4,24), live["adc"]):
        result[0xc00d0000+offset] = value
    for offset, value in zip((0,4,20), live["display"]):
        result[0xc0090000+offset] = value
    result[0xc0020060] = live["timer_control"]
    result[0xc0250018] = live["sd_control"]
    return result
