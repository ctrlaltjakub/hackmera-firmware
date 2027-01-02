CC ?= cc
CROSS ?= arm-none-eabi-
PYTHON ?= python3
INC := -Iinclude -Isrc/imaging -Ibuild
CFLAGS := -std=c11 -O2 -Wall -Wextra -Werror -fno-common $(INC)
ARM := -mcpu=arm7tdmi -marm -mfloat-abi=soft -ffreestanding -fno-builtin -Os -ffunction-sections -fdata-sections
CODE := $(wildcard src/*.c src/imaging/*.c)
HEADERS := $(wildcard include/*.h src/imaging/*.h port/gp/*.h) build/mark.inc
SAN := -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=all
.PHONY: all clean screens
all: screens
build:
	mkdir -p $@
build/mark.inc: src/mark.pixels tools/pack.py | build
	$(PYTHON) tools/pack.py $< > $@
build/screens: tests/screens.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $< $(CODE) -o $@
screens: build/screens
	./build/screens
clean:
	rm -rf build
.PHONY: test test-arm
build/control: tests/control.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< $(CODE) -o $@
test: build/control screens
	./build/control
build/test.elf: tests/arm.c tests/arm.ld $(CODE) $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(CODE) -lgcc -o $@
	$(CROSS)size $@
build/host: tests/arm.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) -DHOST_TEST $< $(CODE) -o $@
test-arm: build/test.elf build/host
	$(CROSS)objcopy -O binary $< build/test.code
	$(PYTHON) tests/arm.py
.PHONY: enlarge
build/enlarge: tests/enlarge.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< $(CODE) -o $@
enlarge: build/enlarge
	./build/enlarge
test: enlarge
.PHONY: capture
build/capture: tests/capture.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< $(CODE) -o $@
capture: build/capture
	./build/capture
	python3 tests/readback.py
test: capture
.PHONY: movie
build/movie: tests/movie.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< $(CODE) -o $@
movie: capture build/movie
	./build/movie
	ffmpeg -v error -xerror -i build/MOVI0099.AVI -f null -
test: movie
.PHONY: migration
migration: build/snapshot-8.module build/snapshot-12.module
build/snapshot-%.module: migration/start.S migration/snapshot.c migration/legacy.h migration/extension.ld migration/pack.py include/base.h | build
	$(CROSS)gcc $(CFLAGS) $(ARM) -fPIE -nostdlib -Wl,-T,migration/extension.ld -DPROFILE=$* migration/start.S migration/snapshot.c -o build/snapshot-$*.elf
	$(CROSS)objcopy -O binary build/snapshot-$*.elf build/snapshot-$*.code
	$(PYTHON) migration/pack.py build/snapshot-$*.code $@
.PHONY: test-startup
test-startup:
	$(PYTHON) migration/startup.py
	$(PYTHON) migration/display.py
	$(PYTHON) migration/shooting.py
	$(PYTHON) migration/virtual_card.py
	$(PYTHON) migration/usb_start.py

.PHONY: test-migration
test-migration: migration identify build/checks-8.module build/reserved-8.module
	$(PYTHON) migration/test.py
.PHONY: sensor
build/sensor: tests/sensor.c src/sensor.c $(HEADERS) | build
	$(CC) $(CFLAGS) $(SAN) $< src/sensor.c -o $@
sensor: build/sensor
	./build/sensor
test: sensor
.PHONY: identify
identify: build/identify-8.module build/identify-12.module
build/identify-%.module: migration/start.S migration/identity.c migration/identity_bus.h migration/legacy.h src/sensor.c include/sensor.h migration/extension.ld migration/pack.py include/base.h | build
	$(CROSS)gcc $(CFLAGS) $(ARM) -fPIE -nostdlib -Wl,-T,migration/extension.ld -DPROFILE=$* migration/start.S migration/identity.c src/sensor.c -o build/identify-$*.elf
	$(CROSS)objcopy -O binary build/identify-$*.elf build/identify-$*.code
	$(PYTHON) migration/pack.py build/identify-$*.code $@
# Separate single-board test target. Select and restore the active bank on a
# working v008 installation. Never used by cold detection or an unverified port.
build/running-8.module: migration/start.S migration/identity.c migration/identity_bus.h migration/legacy.h src/sensor.c include/sensor.h migration/extension.ld migration/pack.py include/base.h | build
	$(CROSS)gcc $(CFLAGS) $(ARM) -fPIE -nostdlib -Wl,-T,migration/extension.ld -DPROFILE=8 -DOWNER_SP_BENCH migration/start.S migration/identity.c src/sensor.c -o build/running-8.elf
	$(CROSS)objcopy -O binary build/running-8.elf build/running-8.code
	$(PYTHON) migration/pack.py build/running-8.code $@
# checks-8 reproduces the previous create-on-camera behavior for comparison.
# New Android checks reserve all outputs on the host.
build/reserved-8.module: CHECK_MODE=-DRESERVED_OUTPUTS
build/reserved-8.module build/checks-8.module: migration/start.S migration/batch.c migration/live_id.c migration/snapshot.c migration/identity.c migration/identity_bus.h migration/legacy.h src/sensor.c include/sensor.h migration/extension.ld migration/pack.py include/base.h | build
	$(CROSS)gcc $(CFLAGS) $(ARM) -fPIE -nostdlib -Wl,-T,migration/extension.ld -DPROFILE=8 -DOWNER_SP_BENCH -DCOMBINED_CHECKS $(CHECK_MODE) migration/start.S migration/batch.c migration/live_id.c migration/identity.c migration/snapshot.c src/sensor.c -o $(@:.module=.elf)
	$(CROSS)objcopy -O binary $(@:.module=.elf) $(@:.module=.code)
	$(PYTHON) migration/pack.py $(@:.module=.code) $@
FS := vendor/fatfs/ff.c vendor/fatfs/ffunicode.c storage/block.c
HEADERS += $(wildcard vendor/fatfs/*.h)
FS_INC := -Ivendor/fatfs
.PHONY: storage
build/storage: tests/storage.c tests/block_image.h $(FS) $(HEADERS) src/settings.c | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $< $(FS) src/settings.c -o $@
storage: build/storage
	./build/storage
test: storage
LIBRARY := $(FS) storage/catalog.c
.PHONY: library
build/library: tests/library.c tests/block_image.h $(LIBRARY) $(HEADERS) $(CODE) | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $< $(LIBRARY) $(CODE) -o $@
library: build/library
	./build/library
test: library
.PHONY: test-card
build/volume.elf: tests/volume_arm.c tests/arm.ld usb/disk.c $(LIBRARY) $(HEADERS) $(CODE) port/libc/string.h
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) -Iport/libc -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(CODE) $(LIBRARY) usb/disk.c -lgcc -o $@
build/volume.code: build/volume.elf
	$(CROSS)objcopy -O binary $< $@
.PHONY: test-cards
test-cards: build/library build/volume.code
	$(PYTHON) tests/card_matrix.py
test-card: library build/volume.code
	python3 tests/verify_volume.py
	$(PYTHON) tests/volume_arm.py
test-arm: test-card
PLAY := playback/avi.c playback/preview.c vendor/tjpgd/tjpgd.c
PLAY_INC := -Ivendor/tjpgd
.PHONY: playback
build/playback: tests/playback.c $(PLAY) $(HEADERS) $(wildcard vendor/tjpgd/*.h)
	$(CC) $(CFLAGS) $(SAN) $(PLAY_INC) $< $(PLAY) -o $@
playback: movie build/playback
	./build/playback
test: playback
build/preview.elf: tests/preview_arm.c tests/arm.ld $(PLAY) $(HEADERS) src/memory.c $(wildcard vendor/tjpgd/*.h)
	$(CROSS)gcc $(CFLAGS) $(ARM) $(PLAY_INC) -Iport/libc -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< src/memory.c $(PLAY) -lgcc -o $@
build/preview-host: tests/preview_arm.c $(PLAY) $(HEADERS) $(wildcard vendor/tjpgd/*.h)
	$(CC) $(CFLAGS) $(SAN) $(PLAY_INC) -DHOST_TEST $< $(PLAY) -o $@
.PHONY: preview-arm
preview-arm: movie build/preview.elf build/preview-host
	$(CROSS)objcopy -O binary build/preview.elf build/preview.code
	$(PYTHON) tests/preview_arm.py
test-arm: preview-arm
.PHONY: sd
build/sd: tests/sd.c storage/sd.c $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< storage/sd.c -o $@
sd: build/sd
	./build/sd
test: sd
GP_SD := port/gp/slot.c storage/sd.c
build/slot.elf: tests/slot_arm.c tests/arm.ld $(GP_SD) $(HEADERS) src/memory.c
	$(CROSS)gcc $(CFLAGS) $(ARM) -Iport/libc -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< src/memory.c $(GP_SD) -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/slot.code
.PHONY: slot-arm
slot-arm: build/slot.elf
	$(PYTHON) tests/slot_arm.py
test-arm: slot-arm
.PHONY: pairs
build/pairs: tests/pairs.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< $(CODE) -o $@
pairs: capture build/pairs
	./build/pairs
test: pairs
.PHONY: usb-disk
build/usb-disk: tests/usb_disk.c tests/block_image.h usb/disk.c $(FS) $(HEADERS) src/settings.c | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $< usb/disk.c $(FS) src/settings.c -o $@
usb-disk: build/usb-disk
	./build/usb-disk
test: usb-disk
USB := usb/device.c usb/disk.c usb/download.c usb/remote.c
.PHONY: usb
build/usb-device: tests/usb.c tests/block_image.h $(USB) $(FS) $(HEADERS) $(CODE) | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $< $(USB) $(FS) $(CODE) -o $@
usb: build/usb-device
	./build/usb-device
	python3 tests/read_usb.py
test: usb
.PHONY: clock
build/clock: tests/clock.c $(USB) $(FS) $(HEADERS) src/settings.c src/clock.c | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $< $(USB) $(FS) src/settings.c src/clock.c -o $@
clock: build/clock
	./build/clock
test: clock
.PHONY: clock-arm
build/clock.elf: tests/clock_arm.c tests/arm.ld port/gp/clock.c src/clock.c src/settings.c src/memory.c $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/clock.c src/clock.c src/settings.c src/memory.c -lgcc -o $@
clock-arm: build/clock.elf
	$(CROSS)objcopy -O binary $< build/clock.code
	$(PYTHON) tests/clock_arm.py
test-arm: clock-arm
.PHONY: share
build/share: tests/share.c tests/block_image.h $(USB) usb/share.c $(LIBRARY) $(HEADERS) $(CODE) | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $< $(USB) usb/share.c $(LIBRARY) $(CODE) -o $@
share: build/share
	./build/share
test: share
.PHONY: test-phone
build/phone.elf: tests/phone_arm.c tests/arm.ld src/settings.c src/memory.c $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< src/settings.c src/memory.c -lgcc -o $@
test-phone: build/phone.elf share
	$(CROSS)objcopy -O binary $< build/phone.code
	$(PYTHON) tests/phone_arm.py
MONO := vendor/monocypher/src
BOOT := boot/release.c boot/banks.c $(MONO)/monocypher.c $(MONO)/optional/monocypher-ed25519.c
BOOT_INC := -I$(MONO) -I$(MONO)/optional
build/resample.inc: tools/resample.py | build
	python3 $< > $@
RUNTIME := $(BOOT) runtime/camera.c runtime/microphone.c runtime/remote.c storage/internal.c $(LIBRARY) $(USB) usb/share.c $(PLAY) $(CODE)
.PHONY: runtime
build/runtime: tests/runtime.c tests/block_image.h $(RUNTIME) $(HEADERS) $(wildcard vendor/tjpgd/*.h) | build
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $(PLAY_INC) $(BOOT_INC) $< $(RUNTIME) -o $@
runtime: build/runtime
	./build/runtime
test: runtime
.PHONY: runtime-arm
build/runtime.elf: tests/runtime_arm.c tests/fake_banks.h tests/codec_arm.h port/gp/huffman.inc port/gp/audio.c port/gp/jpeg.c tests/arm.ld $(RUNTIME) port/gp/clock.c port/gp/ep0.c port/gp/inputs.c port/gp/timer.c $(HEADERS) $(wildcard vendor/tjpgd/*.h) port/libc/string.h
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(PLAY_INC) $(BOOT_INC) -Iport/libc -nostdlib -Wl,-T,tests/arm.ld,--gc-sections,-u,control_arm,-u,runtime_audio_in,-u,runtime_audio_out,-u,runtime_video,-u,runtime_remove,-u,usb_receive,-u,usb_transmit,-u,usb_frame $< $(RUNTIME) port/gp/audio.c port/gp/jpeg.c port/gp/clock.c port/gp/ep0.c port/gp/inputs.c port/gp/timer.c -lgcc -o $@
	$(CROSS)size $@
	$(CROSS)objcopy -O binary $@ build/runtime.code
runtime-arm: runtime build/runtime.elf
	$(PYTHON) tests/volume_arm.py --runtime
test-arm: runtime-arm remote-arm video-arm still-arm
.PHONY: still-arm
still-arm: runtime build/runtime.elf
	$(PYTHON) tests/volume_arm.py --still
.PHONY: video-arm
video-arm: runtime build/runtime.elf
	python3 tools/huffman.py | cmp - port/gp/huffman.inc
	$(PYTHON) tests/volume_arm.py --video
	ffmpeg -v error -xerror -i build/arm-clip.avi -f null -
.PHONY: remote-arm
remote-arm: runtime build/runtime.elf
	$(PYTHON) tests/volume_arm.py --remote
.PHONY: wire-arm
wire-arm: runtime build/runtime.elf build/updates/.stamp
	$(PYTHON) tests/volume_arm.py --update
test-arm: wire-arm
.PHONY: display-arm
build/display.elf: tests/display_arm.c tests/arm.ld port/gp/display.c port/gp/panel_id.c src/memory.c $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/display.c port/gp/panel_id.c src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/display.code
display-arm: build/display.elf
	$(PYTHON) tests/display_arm.py
test-arm: display-arm
.PHONY: banks banks-arm
build/updates/.stamp: tests/make_updates.py | build
	python3 $<
	touch $@
build/banks: tests/banks.c tests/fake_banks.h $(BOOT) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $(BOOT_INC) -DHOST_TEST $< $(BOOT) -o $@
banks: build/banks build/updates/.stamp
	./build/banks
test: banks
build/banks.elf: tests/banks.c tests/fake_banks.h tests/arm.ld $(BOOT) $(HEADERS) src/memory.c
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(BOOT) src/memory.c -lgcc -o $@
	$(CROSS)size $@
	$(CROSS)objcopy -O binary $@ build/banks.code
banks-arm: build/banks.elf build/updates/.stamp
	$(PYTHON) tests/banks_arm.py
test-arm: banks-arm
.PHONY: download
build/download: tests/download.c tests/fake_banks.h tests/block_image.h $(RUNTIME) $(HEADERS) $(wildcard vendor/tjpgd/*.h)
	$(CC) $(CFLAGS) $(SAN) $(FS_INC) $(PLAY_INC) $(BOOT_INC) -DHOST_TEST $< $(RUNTIME) -o $@
download: build/download build/updates/.stamp
	./build/download
test: download
.PHONY: inputs-arm
build/inputs.elf: tests/inputs_arm.c tests/arm.ld port/gp/inputs.c src/memory.c $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/inputs.c src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/inputs.code
inputs-arm: build/inputs.elf
	$(PYTHON) tests/inputs_arm.py
test-arm: inputs-arm
.PHONY: sensor-arm
build/sensor.elf: tests/sensor_arm.c tests/arm.ld port/gp/sensor.c src/sensor.c src/memory.c $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/sensor.c src/sensor.c src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/sensor.code
sensor-arm: build/sensor.elf
	$(PYTHON) tests/sensor_arm.py
test-arm: sensor-arm

.PHONY: meter meter-arm
build/meter: tests/meter.c $(CODE) $(HEADERS)
	$(CC) $(CFLAGS) $(SAN) $< $(CODE) -o $@
meter: build/meter
	./build/meter
test: meter
METER := src/meter.c src/viewfinder.c src/imaging/raw.c
build/meter.elf: tests/meter_arm.c tests/arm.ld $(METER) $(HEADERS) src/memory.c
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(METER) src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/meter.code
meter-arm: build/meter.elf
	$(PYTHON) tests/meter_arm.py
test-arm: meter-arm

.PHONY: exposure-arm
LIGHT := port/gp/sensor.c port/gp/exposure.c src/sensor.c src/meter.c src/imaging/raw.c src/memory.c
build/exposure.elf: tests/exposure_arm.c tests/arm.ld $(LIGHT) $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(LIGHT) -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/exposure.code
exposure-arm: build/exposure.elf
	$(PYTHON) tests/exposure_arm.py
test-arm: exposure-arm

.PHONY: audio-arm
build/audio.elf: tests/audio_arm.c tests/arm.ld port/gp/audio.c runtime/microphone.c build/resample.inc src/memory.c $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/audio.c runtime/microphone.c src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/audio.code
audio-arm: build/audio.elf
	$(PYTHON) tests/audio_arm.py
test-arm: audio-arm

.PHONY: microphone
build/microphone: tests/microphone.c runtime/microphone.c include/microphone.h build/resample.inc
	$(CC) $(CFLAGS) $(SAN) $< runtime/microphone.c -lm -o $@
microphone: build/microphone
	./build/microphone
test: microphone

.PHONY: nor-arm
NOR := port/gp/nor.c storage/internal.c
build/nor.elf: tests/nor_arm.c tests/arm.ld $(NOR) $(BOOT) $(HEADERS) src/memory.c
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(NOR) $(BOOT) src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/nor.code
nor-arm: build/nor.elf build/updates/.stamp
	$(PYTHON) tests/nor_arm.py
test-arm: nor-arm

.PHONY: lab-client
build/lab-linux.so: diagnostics/usb_linux.c diagnostics/live.h diagnostics/replay.h $(HEADERS)
	$(CC) $(CFLAGS) -fPIC -shared $< -o $@
LAB_SRC := diagnostics/live.c diagnostics/replay.c src/screen.c src/pixels.c src/camera.c src/settings.c diagnostics/profile.c port/gp/inputs.c src/imaging/raw.c src/meter.c src/sound.c
build/lab-reference.so: diagnostics/reference.c $(LAB_SRC) $(HEADERS) $(wildcard diagnostics/*.h)
	$(CC) $(CFLAGS) -fPIC -shared -Wl,-z,defs $(filter %.c,$^) -o $@
lab-client: build/lab-linux.so build/lab-reference.so

.PHONY: lab-arm
build/lab.elf: tests/lab_arm.c tests/arm.ld $(LAB_SRC) $(HEADERS) $(wildcard diagnostics/*.h) src/memory.c
	$(CROSS)gcc $(CFLAGS) $(ARM) -Idiagnostics -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< $(LAB_SRC) src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/lab.code
lab-arm: build/lab.elf lab-client
	$(PYTHON) tests/lab_arm.py
test-arm: lab-arm

.PHONY: timer-arm
build/timer.elf: tests/timer_arm.c tests/arm.ld port/gp/timer.c $(HEADERS) src/memory.c
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/timer.c src/memory.c -lgcc -o $@
	$(CROSS)objcopy -O binary $@ build/timer.code
timer-arm: build/timer.elf
	$(PYTHON) tests/timer_arm.py
test-arm: timer-arm

# Two separately linked reset and application images. Test-only board glue.
MODEL_INC := -Itests/machine -Iport/libc $(BOOT_INC)
RESET := port/arm7/reset.S port/arm7/sample.S
STAGE := $(RESET) port/gp/panel_id.c port/gp/watchdog.c port/gp/tick.c boot/enter.c tests/machine/prepare.c port/gp/nor.c port/gp/sensor.c src/sensor.c src/memory.c $(BOOT)
MACHINE := port/arm7/start.S port/gp/watchdog.c port/gp/tick.c tests/machine/application.c port/gp/capture.c port/gp/inputs.c port/gp/sensor.c port/gp/display.c port/gp/timer.c port/gp/clock.c $(RUNTIME)
build/stage.elf: $(STAGE) tests/machine/profile.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(MODEL_INC) -nostdlib -Wl,-T,port/arm7/reset.ld,--gc-sections $(STAGE) -lgcc -o $@
	$(CROSS)size $@
build/system.elf: $(MACHINE) tests/machine/profile.h port/arm7/start.ld $(HEADERS) $(wildcard vendor/tjpgd/*.h) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(MODEL_INC) $(FS_INC) $(PLAY_INC) -nostdlib -Wl,-T,port/arm7/start.ld,--gc-sections $(MACHINE) -lgcc -o $@
	$(CROSS)size $@
build/stage.code build/system.code: build/%.code: build/%.elf
	$(CROSS)objcopy -O binary $< $@
.PHONY: machine-arm
machine-arm: build/stage.code build/system.code
	$(PYTHON) tests/machine_arm.py
test-arm: machine-arm
build/runtime build/runtime.elf build/download build/system.elf: build/resample.inc

.PHONY: capture-arm
build/capture.elf: tests/capture_arm.c port/gp/capture.c tests/arm.ld $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -nostdlib -Wl,-T,tests/arm.ld,--gc-sections $< port/gp/capture.c -lgcc -o $@
capture-arm: build/capture.elf
	$(CROSS)objcopy -O binary $< build/capture.code
	$(PYTHON) tests/capture_arm.py
test-arm: capture-arm

# Reset, report and disposable two-bank update exercise. No real flash I/O.
MINI := diagnostics/minimal
MINI_SRC := $(MINI)/checks.S $(MINI)/report.c $(MINI)/run.c
.PHONY: minimal
build/minimal.elf: $(RESET) $(MINI_SRC) $(MINI)/minimal.h $(MINI)/reset.c port/arm7/reset.ld $(HEADERS) $(BOOT) src/memory.c | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_RESET_TEST -nostdlib -Wl,-T,port/arm7/reset.ld,--gc-sections $(RESET) $(MINI_SRC) $(MINI)/reset.c $(BOOT) src/memory.c -lgcc -o $@
	$(CROSS)size $@
build/minimal.code: build/minimal.elf
	$(CROSS)objcopy -O binary $< $@
minimal: build/minimal.code
	$(PYTHON) tests/minimal_arm.py
test-arm: minimal

# Fresh ARM machine on every boot. The only persistence is a virtual SD card.
MINI_SD := $(MINI)/card.c $(MINI_SRC) $(RESET) $(BOOT) $(GP_SD) $(FS) src/settings.c src/memory.c port/gp/tick.c port/gp/watchdog.c
build/mini-card.elf: $(MINI_SD) $(MINI)/minimal.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(BOOT_INC) -Iport/libc -DMINI_RESET_TEST -nostdlib -Wl,-T,port/arm7/reset.ld,--gc-sections $(MINI_SD) -lgcc -o $@
	$(CROSS)size $@
build/mini-card.code: build/mini-card.elf
	$(CROSS)objcopy -O binary $< $@
.PHONY: minimal-card
minimal-card: build/mini-card.code
	$(PYTHON) tests/mini_card.py
test-arm: minimal-card

# Dedicated USB control interface. No disk, legacy stack, link identity or
# flash writer. The test runner supplies a private disposable link in RAM.
MINI_LINK := $(MINI_SD) $(MINI)/restart.c port/gp/ep0.c
build/mini-usb.elf: $(MINI_LINK) $(MINI)/minimal.h $(MINI)/restart.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(BOOT_INC) -Iport/libc -DMINI_RESET_TEST -DMINI_USB_TEST -nostdlib -Wl,-T,port/arm7/reset.ld,--gc-sections $(MINI_LINK) -lgcc -o $@
	$(CROSS)size $@
build/mini-usb.code: build/mini-usb.elf
	$(CROSS)objcopy -O binary $< $@
.PHONY: minimal-usb
minimal-usb: build/mini-usb.code
	$(PYTHON) tests/mini_usb.py
test-arm: minimal-usb

# Independent, synthetic power-on boundary. No SPII image or flash writer.
# Only the fixed library routines use the bounded ARM check-in. Never
# instrument the device drivers, polling loops or the calling application.
CHECKED_LIB := build/check-mono.o build/check-signatures.o
build/check-mono.o: $(MONO)/monocypher.c $(MONO)/monocypher.h | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -pg -c $< -o $@
build/check-signatures.o: $(MONO)/optional/monocypher-ed25519.c $(MONO)/optional/monocypher-ed25519.h $(MONO)/monocypher.h | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -pg -c $< -o $@
STANDALONE := $(filter-out $(MONO)/%,$(MINI_LINK)) $(MINI)/early.c $(MINI)/attach.c $(MINI)/prepare.S $(MINI)/checkin.S $(CHECKED_LIB)
build/standalone.elf: $(STANDALONE) $(MINI)/attach.h port/arm7/initial.inc $(MINI)/minimal.h $(MINI)/restart.h $(MINI)/early.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(BOOT_INC) -Iport/libc -DMINI_RESET_TEST -DMINI_USB_TEST -DMINI_EARLY_TEST -nostdlib -Wl,-T,port/arm7/reset.ld,--gc-sections $(STANDALONE) -lgcc -o $@
	$(CROSS)size $@
build/standalone.code: build/standalone.elf
	$(CROSS)objcopy -O binary $< $@
# One position-independent test with no register writes and no OS calls.
RETURN_START := $(MINI)/return.S $(MINI)/return.c port/arm7/sample.S $(MINI_SRC) $(BOOT) src/memory.c
build/return.elf: $(RETURN_START) $(MINI)/return.ld $(MINI)/minimal.h $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_RESET_TEST -fPIE -nostdlib -Wl,-T,$(MINI)/return.ld,--gc-sections $(RETURN_START) -lgcc -o $@
build/return.code: build/return.elf
	$(CROSS)objcopy -O binary $< $@
.PHONY: return-arm
return-arm: build/return.code
	$(PYTHON) tests/return_arm.py
test-arm: return-arm

# Bound watchdog check-ins during the early program. The test only runs
# with the measured mode. No service is issued if its value changes.
build/pulsed.elf: $(RETURN_START) $(MINI)/checkin.S $(MINI)/return.ld $(MINI)/minimal.h $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_RESET_TEST -DMINI_PULSE -fPIE -pg -nostdlib -Wl,--defsym=pulsed=1,-T,$(MINI)/return.ld,--gc-sections $(RETURN_START) $(MINI)/checkin.S -lgcc -o $@
build/pulsed.code: build/pulsed.elf
	$(CROSS)objcopy -O binary $< $@

.PHONY: pulsed-arm
pulsed-arm: build/pulsed.code
	$(PYTHON) tests/return_arm.py --pulse
test-arm: pulsed-arm

# Isolated entry observation. A raw instruction fragment with no boot
# container, caller or card services. Never a standalone program.
build/witness.code: $(MINI)/witness.S | build
	$(CROSS)gcc $(ARM) -c $< -o build/witness.o
	$(CROSS)objcopy -O binary build/witness.o $@
.PHONY: witness
witness: build/witness.code
	$(PYTHON) tests/witness.py

.PHONY: standalone
standalone: build/standalone.code build/first.code witness
	$(PYTHON) tests/standalone.py
test-arm: standalone

# Two isolated RAM sections only. No vectors, boot container or updater.
build/first.elf: $(MINI)/first.S port/arm7/initial.inc $(MINI)/first.ld build/pulsed.code | build
	$(CROSS)gcc $(ARM) -nostdlib -Wl,--defsym=trial_length=$$(wc -c <build/pulsed.code),-T,$(MINI)/first.ld $< -o $@
build/first.code build/qualify.code: build/%.code: build/first.elf
	$(CROSS)objcopy -j .$* -O binary $< $@
.PHONY: first-arm
first-arm: build/first.code build/qualify.code
	$(PYTHON) tests/first_arm.py
test-arm: first-arm

# Read-only card trial. Linked for a private RAM range, no boot header.
RESCUE := $(filter-out $(MONO)/%,$(RETURN_START)) $(MINI)/rescue.c $(MINI)/checkin.S $(GP_SD) port/gp/watchdog.c $(CHECKED_LIB)
build/rescue.elf: $(RESCUE) $(MINI)/return.ld $(MINI)/minimal.h $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_RESET_TEST -DMINI_PULSE -DMINI_RESCUE_TEST -nostdlib -Wl,--defsym=rescue=1,-T,$(MINI)/return.ld,--gc-sections $(RESCUE) -lgcc -o $@
	$(CROSS)size $@
build/rescue.code: build/rescue.elf
	$(CROSS)objcopy -O binary $< $@
build/rescue-entry.elf: $(MINI)/first.S port/arm7/initial.inc $(MINI)/first.ld build/rescue.code | build
	$(CROSS)gcc $(ARM) -DMINI_RESCUE_TEST -nostdlib -Wl,--defsym=rescue=1,--defsym=trial_length=$$(wc -c <build/rescue.code),-T,$(MINI)/first.ld $< -o $@
build/rescue-first.code build/rescue-qualify.code: build/rescue-%.code: build/rescue-entry.elf
	$(CROSS)objcopy -j .$* -O binary $< $@
.PHONY: rescue-arm
rescue-arm: build/rescue-first.code build/rescue-qualify.code
	$(PYTHON) tests/rescue_arm.py
test-arm: rescue-arm

# Host-paced restarts of the minimal signed test application. No device
# drivers or legacy services. Only the worker subroutines may suspend.
WARM_WORK := $(MINI)/report.c $(MINI)/run.c $(BOOT) src/memory.c
WARM_OBJ := $(patsubst %.c,build/warm/%.o,$(WARM_WORK))
build/warm/%.o: %.c $(MINI)/minimal.h $(HEADERS) $(MONO)/monocypher.h $(MONO)/optional/monocypher-ed25519.h
	mkdir -p $(@D)
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_RESET_TEST -fPIE -pg -c $< -o $@
build/warm.elf: $(MINI)/warm.c $(MINI)/warm.S $(MINI)/warm.ld $(MINI)/minimal.h port/arm7/sample.S $(MINI)/checks.S $(WARM_OBJ) $(HEADERS)
	$(CROSS)gcc $(CFLAGS) $(ARM) -DMINI_RESET_TEST -fPIE -nostdlib -Wl,-T,$(MINI)/warm.ld,--gc-sections $(filter %.c %.S %.o,$^) -lgcc -o $@
build/warm.code: build/warm.elf
	$(CROSS)objcopy -O binary $< $@
.PHONY: warm-arm
warm-arm: build/warm.code build/lab-linux.so
	$(PYTHON) tests/warm_arm.py
test-arm: warm-arm

# This returning variant discards and reinitializes the working stack
# before each application. Neither variant resets the physical board.
build/rounds.elf: $(RETURN_START) $(MINI)/checkin.S $(MINI)/return.ld $(MINI)/minimal.h $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_RESET_TEST -DMINI_PULSE -DMINI_REENTER -fPIE -pg -nostdlib -Wl,--defsym=pulsed=1,-T,$(MINI)/return.ld,--gc-sections $(RETURN_START) $(MINI)/checkin.S -lgcc -o $@
build/rounds.code: build/rounds.elf
	$(CROSS)objcopy -O binary $< $@

# Swap signed test programs in the card model without rewriting startup.
BUNDLE := $(MINI)/return.S $(MINI)/rescue.c $(MINI)/bundle.c $(MINI)/invoke.S $(MINI)/checkin.S port/arm7/sample.S boot/release.c $(GP_SD) port/gp/watchdog.c src/memory.c $(CHECKED_LIB)
build/bundle.elf: $(BUNDLE) $(MINI)/return.ld $(MINI)/bundle.h $(MINI)/minimal.h $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_CARD_TRIAL -DMINI_PULSE -nostdlib -Wl,--defsym=rescue=1,-T,$(MINI)/return.ld,--gc-sections $(BUNDLE) -lgcc -o $@
build/bundle.code: build/bundle.elf
	$(CROSS)objcopy -O binary $< $@
build/bundle-entry.elf: $(MINI)/first.S port/arm7/initial.inc $(MINI)/first.ld build/bundle.code | build
	$(CROSS)gcc $(ARM) -DMINI_CARD_TRIAL -DMINI_RESCUE_TEST -nostdlib -Wl,--defsym=card_trial=1,--defsym=rescue=1,--defsym=trial_length=$$(wc -c <build/bundle.code),-T,$(MINI)/first.ld $< -o $@
build/bundle-first.code build/bundle-qualify.code: build/bundle-%.code: build/bundle-entry.elf
	$(CROSS)objcopy -j .$* -O binary $< $@
.PHONY: bundle-arm
bundle-arm: build/rounds.code build/bundle-first.code build/bundle-qualify.code build/rescue-first.code build/rescue-qualify.code build/first.code build/qualify.code
	$(PYTHON) tests/bundle_arm.py
	$(PYTHON) tests/bundle_volume.py
test-arm: bundle-arm

.PHONY: trial-transition
trial-transition: bundle-arm build/battery.code build/bridge-first.code build/bridge-qualify.code
	$(PYTHON) tests/trial_transition.py
test-arm: trial-transition

# One-time handoff to a signed, separately linked startup model in RAM.
# No boot image, external writer, assigned keys or real tuning values.
build/chain.elf: $(MINI)/binding.h $(STANDALONE) $(MINI)/attach.h port/arm7/initial.inc $(MINI)/minimal.h $(MINI)/restart.h $(MINI)/early.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(BOOT_INC) -Iport/libc -DMINI_RESET_TEST -DMINI_USB_TEST -DMINI_EARLY_TEST -DMINI_CHAIN_TEST -nostdlib -Wl,--defsym=card_stage=1,-T,port/arm7/reset.ld,--gc-sections $(STANDALONE) -lgcc -o $@
build/bridge.elf: $(MINI)/binding.h $(BUNDLE) $(MINI)/return.ld $(MINI)/bundle.h $(MINI)/minimal.h $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(BOOT_INC) -DMINI_CARD_TRIAL -DMINI_PULSE -DMINI_CHAIN_TEST -nostdlib -Wl,--defsym=rescue=1,-T,$(MINI)/return.ld,--gc-sections $(BUNDLE) -lgcc -o $@
build/bridge.code build/chain.code: build/%.code: build/%.elf
	$(CROSS)objcopy -O binary $< $@
build/bridge-entry.elf: $(MINI)/first.S port/arm7/initial.inc $(MINI)/first.ld build/bridge.code | build
	$(CROSS)gcc $(ARM) -DMINI_CARD_TRIAL -DMINI_RESCUE_TEST -nostdlib -Wl,--defsym=card_trial=1,--defsym=rescue=1,--defsym=trial_length=$$(wc -c <build/bridge.code),-T,$(MINI)/first.ld $< -o $@
build/bridge-first.code build/bridge-qualify.code: build/bridge-%.code: build/bridge-entry.elf
	$(CROSS)objcopy -j .$* -O binary $< $@

# Same signed handoff, with no USB driver or commands in the guest.
BATTERY := $(filter-out $(MONO)/%,$(MINI_SD)) $(MINI)/battery.c $(MINI)/checkin.S $(CHECKED_LIB)
build/survey.elf: $(MINI)/binding.h $(MINI)/survey.h $(MINI)/survey.c $(BATTERY) $(MINI)/minimal.h $(MINI)/early.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(BOOT_INC) -Iport/libc -DMINI_RESET_TEST -DMINI_EARLY_TEST -DMINI_CHAIN_TEST -DMINI_BATTERY_TEST -DMINI_SURVEY_TEST -nostdlib -Wl,--defsym=card_stage=1,--defsym=chain_restore=0x111004,-T,port/arm7/reset.ld,--gc-sections $(BATTERY) $(MINI)/survey.c -lgcc -o $@
build/survey.code: build/survey.elf
	$(CROSS)objcopy -O binary $< $@
build/measured.elf: private CFLAGS += -DMINI_MEASURE_TEST
build/battery.elf build/measured.elf: $(MINI)/binding.h $(BATTERY) $(MINI)/minimal.h $(MINI)/early.h port/arm7/reset.ld $(HEADERS) | build
	$(CROSS)gcc $(CFLAGS) $(ARM) $(FS_INC) $(BOOT_INC) -Iport/libc -DMINI_RESET_TEST -DMINI_EARLY_TEST -DMINI_CHAIN_TEST -DMINI_BATTERY_TEST -nostdlib -Wl,--defsym=card_stage=1,--defsym=chain_restore=0x111004,-T,port/arm7/reset.ld,--gc-sections $(BATTERY) -lgcc -o $@
build/battery.code build/measured.code: build/%.code: build/%.elf
	$(CROSS)objcopy -O binary $< $@

.PHONY: measured-startup card-startup survey-startup
survey-startup: build/survey.code build/bridge-first.code build/bridge-qualify.code build/rescue-first.code
	$(PYTHON) tests/survey_arm.py
	python3 tests/survey_test.py
test-arm: survey-startup

measured-startup: build/measured.code build/bridge-first.code build/bridge-qualify.code build/rescue-first.code
	$(PYTHON) tests/measure_arm.py
	python3 tests/measure_report.py
test-arm: measured-startup

card-startup: build/battery.code build/chain.code build/bridge-first.code build/bridge-qualify.code build/rescue-first.code
	$(PYTHON) tests/chain.py
	python3 tests/chain_report_test.py
test-arm: card-startup

.PHONY: hybrid-kit
hybrid-kit:
	$(PYTHON) hybrid/kit.py
	$(PYTHON) hybrid/firmware/build_payload.py --legacy-033

.PHONY: test-hybrid
test-hybrid: hybrid-kit build/checks-8.module build/reserved-8.module
	$(PYTHON) hybrid/tests/camera.py
	$(PYTHON) hybrid/tests/camera.py --legacy-033
	$(PYTHON) hybrid/tests/playback.py
	$(PYTHON) migration/checked_boot.py
	$(PYTHON) migration/log_state.py

.PHONY: test-hybrid-mirror
test-hybrid-mirror: hybrid-kit
	$(PYTHON) hybrid/firmware/build_payload.py --single-map-lab -o build/hybrid/single-map.lab
	$(PYTHON) migration/mirror_audit.py
	$(PYTHON) migration/usb_ownership.py
	$(PYTHON) migration/mirror.py
	$(PYTHON) migration/mirror_edge.py

.PHONY: hybrid-remote-lab test-hybrid-remote
hybrid-remote-lab: hybrid-kit
	$(PYTHON) hybrid/firmware/build_payload.py --bench-remote -o build/hybrid/remote.lab
	$(PYTHON) hybrid/firmware/build_payload.py --trial-remote -o build/hybrid/remote-trial.lab
	$(PYTHON) hybrid/firmware/build_payload.py --candidate-remote -o build/hybrid/remote-candidate.lab
	cmp build/hybrid/v008.arm build/hybrid/remote-candidate.lab

test-hybrid-remote: hybrid-remote-lab
	$(PYTHON) migration/card_transfer.py
	$(PYTHON) hybrid/tests/camera.py --candidate-remote
	$(PYTHON) migration/remote_memory.py --candidate-remote
	$(PYTHON) migration/remote_usb.py --candidate-remote
	$(PYTHON) migration/remote_video.py --candidate-remote
	$(PYTHON) migration/remote_raw.py --candidate-remote
	$(PYTHON) migration/remote_replug.py --candidate-remote
	$(PYTHON) migration/remote_busy_replug.py
	$(PYTHON) migration/remote_entry.py --candidate-remote
	$(PYTHON) migration/remote_probe.py
	$(PYTHON) migration/remote_timing.py
	$(PYTHON) migration/remote_recovery.py
	$(PYTHON) migration/remote_navigation.py
	$(PYTHON) migration/remote_shortcuts.py
	$(PYTHON) migration/remote_files.py
	$(PYTHON) migration/remote_wake.py
	$(PYTHON) migration/remote_wake.py --resume
	$(PYTHON) migration/remote_gallery_controls.py
	$(PYTHON) migration/remote_gallery_rotation.py
	$(PYTHON) migration/remote_gallery_sparse.py
	$(PYTHON) migration/remote_gallery_sparse.py --single
	$(PYTHON) migration/remote_gallery_sparse.py --replug ready
	$(PYTHON) migration/remote_gallery_sparse.py --replug chatter
	$(PYTHON) migration/remote_gallery_error.py
	$(PYTHON) migration/remote_gallery_movie.py
	$(PYTHON) migration/remote_gallery_pause.py
	$(PYTHON) migration/remote_gallery_pause.py --physical
	$(PYTHON) migration/remote_gallery_disconnect.py
	$(PYTHON) migration/remote_gallery_disconnect.py --stay
	@set -e; for scenario in single physical empty; do \
		$(PYTHON) migration/remote_gallery_noop.py --case $$scenario; \
	done
	@set -e; for scenario in ready silent late press chatter two; do \
		$(PYTHON) migration/remote_gallery_recovery.py --case $$scenario; \
		$(PYTHON) migration/remote_gallery_recovery.py --case $$scenario --video; \
	done
	$(PYTHON) migration/remote_settings_replug.py
	$(PYTHON) migration/remote_settings_replug.py --reserved
	$(PYTHON) migration/remote_settings_replug.py --immediate
	$(PYTHON) migration/remote_settings_replug.py --immediate --reserved
	$(PYTHON) migration/remote_restart.py --candidate-remote
	$(PYTHON) migration/remote_memory.py --bench

.PHONY: test-install-cycle
test-install-cycle: hybrid-kit
	$(PYTHON) migration/install_cycle.py

.PHONY: test-stock
test-stock: hybrid-kit build/checks-8.module
	$(PYTHON) migration/stock_backup.py
	$(PYTHON) migration/update_evidence.py
	$(PYTHON) migration/battery_evidence.py
	$(PYTHON) migration/battery_live.py
