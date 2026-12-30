/* Synthetic controller exercise. No physical tuning values, clock routing,
 * legacy calls, interrupt handlers, production USB identity or disk access.
 * The harness supplies a powered, idle controller, link and pin routing.
 * Test values must never be applied to an attached physical controller. */
#include "attach.h"
#ifndef MINI_EARLY_TEST
#error "Only the isolated startup model can use this test"
#endif

enum {
    PORT_A=0, PORT_B=0x10/4, COMMAND=0x20/4, DATA=0x24/4,
    OWNER=0x80/4, INIT=0x140/4, PIPE_A=0x330/4, PIPE_B=0x500/4,
    ENABLE=0x404/4, PENDING=0x400/4, BUS_RESET=1, SETUP=4, COUNT=0x350/4, CONTROL=0x34c/4,
    CLEAR=1u<<18, REQUEST=1u<<29, READY=1u<<30, DEVICE=1u<<27,
    POLLS=4096, EXAMPLES=6
};
static volatile u32 *const u=(volatile u32 *)0xd1100000;
static volatile const u32 *const power=(volatile const u32 *)0xd0000068;
static volatile const u32 *const timer=(volatile const u32 *)0xc0020060;
static volatile const u32 *const mode=(volatile const u32 *)0xd0000028;

/* The fixture is filled only inside the model. The same link and its
 * private state survive two branches to the program's reset vector. */
struct {
    u32 identity;
    u8 values[EXAMPLES],reserved[2];
    u32 started;
} attach_fixture={.identity=0xffffffffu};

static bool valid(void) {
    return *power==0x24 && *mode==0x8005 && *timer==0xa061;
}
static bool wait_for(unsigned reg,u32 mask,bool high) {
    /* Never service a watchdog from a wait loop. Even stalled time
     * cannot make a stuck controller hold the CPU indefinitely. */
    for(unsigned i=0;i<POLLS;i++) {
        if(!valid()) return false;
        u32 value=u[reg];
        if(value==0xffffffffu) return false;
        if(((value&mask)!=0)==high) return true;
    }
    return false;
}
static bool ready(unsigned port,u32 initial) {
    u[port]=initial;
    u[port]=initial|REQUEST;
    if(!wait_for(port,READY,true)) return false;
    /* In both snapshots the request bit had cleared. An acknowledgement
     * need not stay high on both ports after the handshake. */
    return wait_for(port,REQUEST,false);
}
static bool pulse(unsigned reg,u32 mask) {
    u32 saved=u[reg];
    if(saved&mask || !valid()) return false;
    u[reg]=saved|mask;
    u[reg]=saved;
    return u[reg]==saved;
}
static bool round_trip(unsigned index,u8 value) {
    /* Dummy test slots, not a physical transceiver profile. */
    u[DATA]=(index<<8)|value;
    u[COMMAND]=7;
    if(!wait_for(COMMAND,1,false)) return false;
    u[DATA]=index<<8;
    u[COMMAND]=5;
    return wait_for(COMMAND,1,false) && (u[DATA]&255)==value;
}
static bool settled(void) {
    u32 a=u[PORT_A],b=u[PORT_B];
    return (a==DEVICE || a==(DEVICE|READY)) && b==(DEVICE|READY);
}
bool test_attach(bool resume) {
    if(attach_fixture.identity!=0x32564d48 || !valid() ||
       attach_fixture.reserved[0] || attach_fixture.reserved[1]) return false;
    for(unsigned i=0;i<EXAMPLES;i++)
        if(attach_fixture.values[i]!=(0xa5u^i)) return false;
    /* A host can start reading the next report while this same program
     * is still loading from the card. Only a new setup or reset belongs
     * to the idle link. Never inherit packet completions or other work. */
    if(resume) return attach_fixture.started==1 && !(u[OWNER]|u[ENABLE]) &&
                     !(u[PENDING]&~(BUS_RESET|SETUP)) && !(u[COMMAND]&1) && settled();
    if(attach_fixture.started || u[OWNER] || u[ENABLE] || u[PENDING] ||
       u[PORT_A] || u[PORT_B] || u[COMMAND] || u[INIT] || u[PIPE_A] ||
       u[PIPE_B] || u[CONTROL] || u[COUNT]) return false;
    u[OWNER]=CLEAR;
    if(!wait_for(OWNER,CLEAR,false) || u[OWNER]) return false;
    if(!pulse(INIT,2) || !ready(PORT_A,0)) return false;
    u[PORT_A]=DEVICE;
    for(unsigned i=0;i<EXAMPLES;i++)
        if(!round_trip(i,attach_fixture.values[i])) return false;
    if(!valid() || u[ENABLE] || u[PENDING]) return false;
    attach_fixture.started=1;
    return true;
}
bool test_bus_reset(void) {
    return attach_fixture.started==1 && valid() &&
           pulse(PIPE_A,1) && ready(PORT_A,DEVICE) &&
           pulse(PIPE_B,1) && ready(PORT_B,DEVICE) && settled() && valid();
}
