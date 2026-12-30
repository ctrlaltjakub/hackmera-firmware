"""Control regression suite. Only detached, synthetic camera states."""
from buttons import (Controls, POWER, SHUTTER, UP, DOWN, PLAY, NO_CARD, NO_SENSOR,
                     OFF, WRAP, FILES, EMPTY, FILM)


def startups(c):
    # Every supported combination of sensor, card, battery, mock contents,
    # timer boundary, custom simulation and power state.
    for flags in range(128):
        c.reset(flags).expect(count=2 if flags&FILES else 0)
        if flags&OFF:
            c.press(POWER, 3023).expect(mode="off")
            c.press(POWER, 3024)
        c.expect(mode="splash").wait(620)
        if flags&EMPTY:
            c.expect(mode="splash").wait(1380).expect(mode="shutdown")
            c.wait(450).done("shutdown").expect(mode="off")
            continue
        c.expect(mode="menu").press(SHUTTER)
        if flags&NO_SENSOR:
            c.expect(mode="menu",notice=1)
            continue
        c.expect(mode="photo").press(UP).expect(film=12 if flags&FILM else 11)
        c.press(DOWN).expect(film=0).press(SHUTTER)
        if flags&NO_CARD and flags&FILES:
            c.expect(job="none",notice=4)
        else:
            c.expect(job="photo").done("photo").expect(count=3 if flags&FILES else 1)


def safeguards(c):
    # Include partial overlaps on both sides of the debounce threshold.
    for action in ("delete","all","format"):
        for arrow in (UP,DOWN):
            for accept in (PLAY,SHUTTER):
                for gap in (0,1,23,24,25,100):
                    c.reset(FILES|WRAP).wait(620)
                    if action=="format":
                        c.press(UP).press(PLAY).press(UP).press(PLAY)
                    else:
                        c.press(PLAY).press(PLAY).done("load").press(PLAY,2024)
                        if action=="all":c.press(DOWN)
                        c.press(SHUTTER)
                    c.expect(mode="confirm",choice=0)
                    c.sample(0,arrow).wait(gap).sample(0,arrow|accept).wait(30)
                    c.sample(0,accept).wait(50).sample(0,0).wait(23).expect(suppressed=1)
                    c.wait(1).expect(mode="confirm",suppressed=0,job="none",choice=0,count=2)
                    c.press(arrow).expect(choice=1).press(POWER)
                    c.expect(count=2,job="none",mode="options" if action=="format" else "playback")


def durations(c):
    for duration in range(24):
        c.reset().wait(620).sample(0,SHUTTER).wait(duration)
        c.sample(0,0).wait(24).expect(mode="menu",job="none")
    for duration in (24,25,100,699,700,701,723,724,725,1999,2000,2023,2024,2025):
        c.reset(FILES).wait(620).press(SHUTTER).press(PLAY,duration)
        if duration>=724:
            c.expect(mode="photo",flash=1,job="none")
        else:
            c.expect(mode="playback",flash=0,job="load").done("load")
            c.press(PLAY).expect(mode="photo")
        c.press(PLAY).done("load").press(PLAY,duration)
        c.expect(mode="delete" if duration>=2024 else "photo",job="none")
    for delay in (1,24,100,999,2048,5000):
        c.reset().wait(620).press(SHUTTER).press(SHUTTER).expect(mode="saving")
        c.wait(delay).press(SHUTTER).press(POWER,2024).expect(job="photo",pending=1)
        c.done("photo").expect(count=1,mode="shutdown").wait(450)
        c.done("shutdown").expect(mode="off")


def regressions(c):
    for check in (startups,safeguards,durations):
        check(c)
    return c.steps,c.checks


if __name__=="__main__":
    print("PASS  %d detached control samples and %d state checks" % regressions(Controls()))
