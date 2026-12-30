/* v008 USB Remote. The development kit uses the combined profile.
   Older profiles remain available to reproduce bench results. */
#include "mods.h"

#ifndef HM_REMOTE_BENCH
#error Select an explicit Remote build profile.
#endif

#define CALL0(addr) ((void(*)(void))(addr))()
#define REGISTER ((void(*)(u32,u32,u32,u32))0x2ae98)
#define TRANSMIT ((int(*)(const u8*,unsigned))0x888e0)
#define REQUEST ((const volatile u16 *)0x11a2f0)
#define TICKS RAM32(0x1a2178)
#define NATIVE_USB RAM32(0x11fb28)
#define ATTACHED (!CARD_OUT && !NATIVE_USB)
#define USABLE (ATTACHED && *(volatile u8*)0x10cd21==5)
#define FENCE() __asm__ volatile("":::"memory")

enum { IDLE, NORMAL, SELECTED, MIRROR, LOCKED, ARMED, FILES };
#ifdef HM_REMOTE_CANDIDATE
static volatile u32 armed;
#endif
extern volatile int usb_shot;
static volatile u32 choice,configured;
static volatile u32 session,frame;
static u32 status[16];
#ifdef HM_REMOTE_CANDIDATE
/* One boot only. Each six-word sample contains raw power arrival, probe
   entry/exit ticks, bus RESET count/last tick and total power drops.
   [2..7] holds the last attempt without SETUP, [8..13] the current one.
   No card access. A retry is a new probe with the original timeout. */
volatile u32 probes[16];
#define PLUG_TICK probes[8]
#define RESETS probes[11]
#define RESET_TICK probes[12]
#define DROPS probes[13]
static void probe_bus(u32 event){
    if(event==2){
        RESET_TICK=TICKS;
        ++RESETS;
    }
    ((void(*)(u32))0x2adfc)(event);
}
#endif
static u32 *crc;

enum { WIDTH=160, HEIGHT=80, PIXELS=WIDTH*HEIGHT, BYTES=PIXELS*2 };
typedef struct {
    u32 data[BYTES/4];
    u32 sum, mode, where, gen;
} Shot;
static Shot *pool;
static Shot *volatile latest,*volatile frozen;

static u32 checksum(const void *start,u32 n){
    const u8 *p=start;
    u32 v=~0u;
    while(n--)v=crc[(v^*p++)&255]^(v>>8);
    return ~v;
}

extern volatile int menu;
#ifdef HM_REMOTE_CANDIDATE
volatile int drawn_menu=-2;
int remote_mirroring(void){return choice==MIRROR;}
/* Bind controls to the displayed file and playback state. Never treat a
   decoding or changing thumbnail as ready just because a file exists. */
static u32 gallery_place(void){
    if(CARD_OUT)return 0;
    volatile u8 *browser=(volatile u8 *)RAM32(0x91a4);
    volatile u8 *media=(volatile u8 *)RAM32(0x9b74);
    u32 type=media[8];
    u32 count=*(volatile u16 *)(browser+10), number=*(volatile u16 *)(media+2);
    u32 flags=browser[4];
    if(browser[1]!=1)return 0;
    /* A thumbnail is submitted with flag 2. Keep the file identity for
       that frame. No input or USB retry until playback has settled. */
    if(flags==2)flags=0;
    if(!count && !flags)return 0x40000;
    /* v008 copies the four digits in the filename at 0x45fc. Deletions
       leave gaps, so MOVI0047 can even be the only file on the card. */
    if(!count || number>9999 || count!=*(volatile u16 *)(media+4))return 0;
    if(flags && !(type==3 && (flags==4 || flags==12)))return 0;
    if(type!=1 && type!=3)return 0;
    return (type<<16)|(flags<<24)|number;
}
#endif
static u32 mode(void){
    if(SCREEN==0x10d)return 2;
#ifdef HM_REMOTE_CANDIDATE
    if(SCREEN==0x102 && menu>=0)return 11;
#endif
    if(SCREEN==0x102)return 3;
    if(SCREEN==0x101)return (*(volatile u8*)0x110294&10)==2?5:4;
    if(SCREEN==0x104)return 6;
    return 1;
}

/* One short-lived intent, never a keyboard or a raw event stream. A USB
   interrupt can only reserve a validated ticket. The USB task posts a
   private marker and the UI task rechecks the physical buttons, mode,
   cursor and cable before translating it to one ordinary local tap. */
enum { INTENT=0x70e4, PENDING=1, SENT, BUSY, EXPIRED, LOCAL };
static volatile u32 command,result,posted,ticket,when,epoch,stamp,consumed,rx;
static volatile u32 offer_mode,offer_where,offer_stamp,offer_time,offer_event;
static volatile u32 last_buttons;
#ifdef HM_REMOTE_CANDIDATE
static volatile u32 last_contact;
#endif
enum { ENTRY_NONE, ENTRY_HELD, ENTRY_RELEASED };
static volatile u32 entry,release_tick;

static u32 place(void){
    if(SCREEN==0x10d)return *(volatile u8 *)(RAM32(0x25058)+1);
#ifdef HM_REMOTE_CANDIDATE
    if(SCREEN==0x102 && menu>=0)return menu;
    if(SCREEN==0x104)return gallery_place();
#endif
    if(SCREEN==0x102)return active;
    return 0;
}
static u32 buttons(void){
    return (~RAM32(0xc0000000)&28) | (~RAM32(0xc0000040)&128) | (RAM32(0xd0000068)&1);
}
static int available(u32 m){
#ifdef HM_REMOTE_CANDIDATE
    if(saving_state)return 0;
#endif
    if(choice!=MIRROR || !configured || entry || !(RAM32(0xd0000068)&4) || !USABLE ||
       buttons() || busy || mode()!=m)return 0;
    if(m==2)return place()>=1 && place()<=3;
    if(m==3)return menu==-1 && !*(volatile u8*)FW_PHOTO_BUSY;
#ifdef HM_REMOTE_CANDIDATE
    if(m==11)return (u32)menu<SETTING_ROWS && !*(volatile u8*)FW_PHOTO_BUSY;
    if(m==6)return gallery_place()!=0 && *(volatile u8 *)(RAM32(0x91a4)+4)!=2;
#endif
    if(m==4){
        u8 s=*(volatile u8*)0x110294;
        return s==0 || s==4;
    }
    return m==5;
}
#ifdef HM_REMOTE_CANDIDATE
/* A separate, one-way transfer from an awake, stationary Menu. Never map
   a key or a timeout to this request. Recheck after releasing Remote. */
#define FILES_MAGIC 0x31464d48u
static int idle_menu(void);
static int files_ready(void){
    return idle_menu() && !posted && !saving_state && !buttons() &&
           !*(volatile u8*)FW_PHOTO_BUSY && !*(volatile u8*)0x110294 &&
           !*(volatile u8*)0x10ce42 && (RAM32(0xd0000068)&4);
}
#endif
static void forget(void){
    rx=consumed=command=result=frame=0;
    frozen=0;
    epoch++;
    /* A queued marker must be drained, even if its session is gone. */
}
/* Version 1 byte 35. A camera with restricted controls never accepts
   a Power key (0). Back (5) can stop playback, leave settings or exit to the menu. */
enum { BACK=0x7063 };
static u32 allowed(u32 m,u32 where){
#ifdef HM_REMOTE_CANDIDATE
    if(m==2)return where>=1 && where<=3 ? 0x1e : 0;
    if(m==3)return 0x3e;
    if(m==11)return can_edit_row(row_id(where))?0x3c:0x2c;
    if(m==6){
        if(where==0x40000)return 0x20;
        if(where>>24)return 0x22;
        u32 arrows=*(volatile u16 *)(RAM32(0x91a4)+10)>1 ? 0x0c:0;
        return arrows | (where>>16==3 ? 0x22:0x20);
    }
#else
    if(m==2)return where==1 || where==2 ? 0x1e : 0x0c;
    if(m==3)return 0x2e;
#endif
    if(m==4)return *(volatile u8*)0x110294==0?0x22:0x02;
    return m==5?0x02:0;
}
#ifdef HM_REMOTE_CANDIDATE
/* HKS1 augments byte 35 without changing it for older phones.
   Byte 52 adds taps, byte 53 adds holds, using the same key numbers. */
static u32 shortcuts(u32 m,u32 taps){
    if(!taps)return 0;
    if(m==2 || m==3)return 0x1000; /* Hold Play */
    if(m==11)return 2;            /* Shutter closes Quick settings */
    if(m==4 && (taps&32))return 16; /* Play while Video is idle */
    return 0;
}
#endif
static u32 check_press(void){
    if(TICKS-offer_time>150 || session!=ticket || offer_mode!=mode() ||
       offer_where!=place())return EXPIRED;
    /* Both idle Video actions must also be idle at dispatch. The
       transitional state 4 still reports Video, with Shutter only. */
    if((offer_event==BACK || (offer_mode==4 && offer_event==0x7061)) &&
       !(allowed(offer_mode,offer_where)&32))return BUSY;
    return epoch!=offer_stamp || !available(offer_mode)?BUSY:SENT;
}
/* A short Up on the home screen generates a tap on release. Consume
   exactly the release used to connect. A long hold can have no tap at
   all, so stop waiting after 200 ms or the next physical press. */
static void entry_buttons(u32 pressed){
    if(!entry)return;
    if(choice!=MIRROR || SCREEN!=0x10d || (pressed&~16u)){
        entry=ENTRY_NONE;
    }else if(entry==ENTRY_HELD && !pressed){
        release_tick=TICKS;
        entry=ENTRY_RELEASED;
    }else if(entry==ENTRY_RELEASED && (pressed || TICKS-release_tick>20)){
        entry=ENTRY_NONE;
    }
}
int remote_input(u32 *msg){
    u32 event=*msg;
    if(event==INTENT){
        u32 decision=posted && result==PENDING ? check_press():0;
        if(decision==SENT){
            *msg=offer_event;
            epoch++;
        }
        if(decision && result==PENDING)result=decision;
        posted=0;
        return decision!=SENT;
    }
    if((event>=0x7000 && event<=0x700a) || (event>=0x7060 && event<=0x7066) ||
       event==0x70e1 || event==0x70e2 || event==0x5014){
        entry_buttons(buttons());
        int consumed_up=event==0x7003 && entry==ENTRY_RELEASED;
        entry=ENTRY_NONE;
        if(consumed_up)return 1;
#ifdef HM_REMOTE_CANDIDATE
        last_contact=TICKS;
#endif
        epoch++;
    }
    return 0;
}

static void dispatch(void){
    if(posted || result!=PENDING)return;
    u32 decision=check_press();
    if(decision!=SENT){
        if(result==PENDING)result=decision;
        return;
    }
    /* The receiver can run before the posting call returns. */
    posted=1;
    FENCE();
    if(((int(*)(u32,u32,u32,u32,u32))0x25990)(RAM32(0x110e48),INTENT,0,0,0)!=0){
        if(result==PENDING)result=BUSY;
        posted=0;
    }
}
static void receive_press(u32 event){
    u32 request=rx;
    if(!request){
        ((void(*)(u32))0x2ad94)(event);
        return;
    }
    rx=0;
    u32 packet[6];
    CALL0(0x88890);
    if(event!=0x16 || ((u32(*)(void))0x889e8)()!=24 ||
       ((int(*)(void*,u32))0x889f4)(packet,24)!=0 ||
       !frozen || consumed==frame || posted || result==PENDING ||
       packet[0]!=request || packet[1]!=session || packet[2]!=frame ||
       packet[3]!=(command==~0u?1:command+1) || packet[4]>>16!=frozen->mode ||
       (packet[4]&255)>5 ||
       (packet[4]&0xff00)>0x100 || packet[5]!=checksum(packet,20)){
        CALL0(0x8887c);
        return;
    }
    u32 key=packet[4]&255, m=frozen->mode;
    u32 code=0;
#ifdef HM_REMOTE_CANDIDATE
    if(request==FILES_MAGIC){
        if(packet[4]!=0x20000 || epoch!=stamp ||
           TICKS-when>150 || !available(2) || !files_ready() || place()!=frozen->where){
            CALL0(0x8887c);
            return;
        }
        /* Commit once. No follow-up poll is necessary. Further Remote
           requests are refused and this is never posted as a button. */
        RAM32(0x10cd88)=0;
        FENCE();
        choice=FILES;
        CALL0(0x888a4);
        return;
    }
    /* All events are local UI actions. Never forward a raw button code.
       Menu item 3 opens the Photo shortcut, not the native Format page. */
    static const u16 tap[]={0,0x7001,0x7003,0x7002,0x7061,BACK};
    code=tap[key];
    if(m==2 && (key==1 || key==4))code=frozen->where==3?0x70e1:0x7001;
    if(m==6 && (key==2 || key==3))code=0x7002+key;
    if(m==11 && key==5)code=0x70e2;
    u32 taps=(status[8]>>24)|status[13];
    if(packet[4]&0x100){
        if(m==3 && key==2)code=0x70e2;
        else code=key==4 && (status[13]&0x1000) ? 0x70e1:0;
    }
    if(!(taps&(1u<<key)))code=0;
#else
    /* This proof intentionally excludes power, all holds, delete,
       format and entry into settings. Unsupported taps do nothing. */
    if(m==2 || m==3){
        if(key==2)code=0x7003;
        if(key==3)code=0x7002;
    }
    if(m==2 && (key==1 || key==4) && frozen->where<=2)code=0x7001;
    if((m==3 || m==4 || m==5) && key==1)code=0x7001;
    if(key==5)code=BACK;
    if(!((status[8]>>24)&(1u<<key)))code=0;
    if(packet[4]&0x100)code=0; /* A hold must never become a tap. */
#endif
    command=packet[3];
    consumed=frame;
    ticket=session;
    offer_event=code;
    offer_stamp=stamp;
    offer_mode=m;
    offer_where=frozen->where;
#ifdef HM_REMOTE_CANDIDATE
    /* Recheck the state named by this status, even if it changed since. */
    if(m==6)offer_where=status[11];
#endif
    offer_time=when;
    u32 decision=check_press();
    FENCE();
    result=!code?LOCAL:decision==SENT?PENDING:decision;
    CALL0(0x888a4);
}

/* The display task is the sole producer. The interrupt can only pin
   latest. It cannot change latest while a different slot is being drawn. */
void remote_display(u16 *f,u16 *dest,u32 wait,u32 flags){
    if(pool && (choice==MIRROR || SCREEN==0x10d) &&
       !((u32)f&3) && (u32)f>=0x200000 && (u32)f<=0x230000-BYTES){
        Shot *out=pool;
        while(out==latest || out==frozen)out++;
        out->gen=epoch;
        out->where=place();
        const u32 *words=(const u32*)f;
        for(u32 i=0;i<BYTES/4;i++)out->data[i]=words[i];
        out->mode=mode();
#ifdef HM_REMOTE_CANDIDATE
        /* Never operate on a row that was not actually drawn. */
        if((out->mode==11 || out->mode==3) && drawn_menu!=menu)out->mode=1;
#endif
        out->sum=checksum(out->data,BYTES);
        FENCE();
        latest=out;
#ifdef HM_REMOTE_CANDIDATE
        /* The native synchronous draw completes before this task returns.
           Keep the banner off the mirrored frame and cached menu artwork. */
        if(armed && out->mode==2 && wait==1){
            remote_prompt(f);
            ((void(*)(u16 *,u16 *,u32,u32))0x153cc)(f,dest,wait,flags);
            for(u32 i=0;i<160*14/2;i++)((u32*)f)[i]=out->data[i];
            return;
        }
#endif
    }
    ((void(*)(u16 *,u16 *,u32,u32))0x153cc)(f,dest,wait,flags);
}

/* Only constant-time pointer publication and a short status checksum
   occur during a request. Native completion sends later 64-byte packets. */
static void answer(const void *src,u32 size){
    if(size>REQUEST[3])size=REQUEST[3];
    u32 sent=TRANSMIT(src,size);
    RAM32(0x11a2e8)=(u32)src+sent;
    RAM32(0x11a2ec)=size-sent;
}

static void configure(u32 value){
    configured=value;
#ifdef HM_REMOTE_CANDIDATE
    /* Releasing the Android interface after the accepted transfer can
       unconfigure Remote. Keep the physical-input stamp until teardown. */
    if(choice==FILES)return;
#endif
    if(!++session)session++;
    forget();
}

#define ALIGNED __attribute__((aligned(4)))
#ifdef HM_REMOTE_TRIAL
/* Read the running camera's existing v008 disk device descriptor. This
   check only detects a changed layout. The board check runs before us. */
static u8 device[20] ALIGNED;
static int trial_identity(void){
    const volatile u8 *disk=(const volatile u8 *)0xffd14;
    for(u32 i=0;i<18;i++)device[i]=disk[i];
    if(hash32(device,18)!=0x95b8c945 || *(volatile u16*)0x107dfa!=0x9109)return 0;
    device[16]=0; /* The disk's serial index aliases its product name. */
    return 1;
}
#endif
static void setup(u32 event){
#ifndef HM_REMOTE_TRIAL
    static const u8 device[] ALIGNED={
        18,1,0,2,0,0,0,64,0xff,0xff,0xfe,0xff,0,1,1,2,0,1,0,0};
#endif
    static const u8 cfg[] ALIGNED={9,2,18,0,1,1,0,0x80,50,9,4,0,0,0,255,72,1,0,0,0};
    static const u8 language[] ALIGNED={4,3,9,4};
    static const u8 maker[] ALIGNED={18,3,'H',0,'a',0,'c',0,'k',0,'m',0,'e',0,'r',0,'a',0,0,0};
    static const u8 name[] ALIGNED={32,3,'H',0,'a',0,'c',0,'k',0,'m',0,'e',0,'r',0,'a',0,
                                  ' ',0,'R',0,'e',0,'m',0,'o',0,'t',0,'e',0};
    if(event!=1)return;
    rx=0;
    CALL0(0x2ac84);
    RAM32(0x11a2ec)=0;
    u32 type=REQUEST[0],value=REQUEST[1],idx=REQUEST[2],size=REQUEST[3];
    if(type==0x0680 && size){
        if(!idx && value==0x100)return answer(device,18);
        if(!idx && value==0x200)return answer(cfg,18);
        if(!idx && value==0x300)return answer(language,4);
        if((!idx || idx==0x409) && value==0x301)return answer(maker,18);
        if((!idx || idx==0x409) && value==0x302)return answer(name,32);
    }
    /* A single bus-powered interface, alternate setting 0, control
       endpoint only. Leave address application to the USB controller. */
    static const u32 zero=0,one=1;
    if(type==0x0500 && !idx && !size && value<128 && !configured){
        CALL0(0x888a4);
        return;
    }
    if(type==0x0900 && !idx && !size && value<=1){
        configure(value);
        CALL0(0x888a4);
        return;
    }
    if(type==0x0880 && !value && !idx && size==1)
        return answer(configured?&one:&zero,1);
    if(!value && size==2 && ((!idx && (type==0x80 || (configured && type==0x81))) ||
       (type==0x82 && (idx==0 || idx==0x80))))return answer(&zero,2);
    if(configured && !value && !idx){
        if(type==0x0a81 && size==1)return answer(&zero,1);
        if(type==0x0b01 && !size){
            CALL0(0x888a4);
            return;
        }
    }
    /* During capture the native card task temporarily changes 5 to 0.
       Keep the frozen screen readable while available() blocks input.
       A tap already in flight must receive a definitive busy response. */
    if(choice==MIRROR && configured && ATTACHED && session){
        if(value==1 && !idx && size==24 && frozen &&
           !posted && result!=PENDING && consumed!=frame){
            if(type==0x5740)rx=0x314b4d48;
#ifdef HM_REMOTE_CANDIDATE
            if(type==0x5840 && status[14]==FILES_MAGIC)rx=FILES_MAGIC;
#endif
            if(rx){
                CALL0(0x889a8);
                return;
            }
        }
        if(type==0x55c0 && value==1 && !idx && size==64 && latest){
#ifdef HM_REMOTE_CANDIDATE
            /* The v008 button scanner at 0x747c clears this aligned idle
               counter only on native activity. Count a foreground preview
               request too. No heartbeat after the app closes, no fake key,
               no change to physical power or low battery handling. */
            RAM32(0x10cd88)=0;
#endif
            frozen=latest;
            if(!++frame)frame++;
            status[0]=0x31524d48;
            status[1]=session;
            status[2]=frame;
            status[3]=frozen->sum;
            status[4]=1|(WIDTH<<16);
            when=TICKS;
            stamp=frozen->gen;
            u32 where=frozen->where;
#ifdef HM_REMOTE_CANDIDATE
            /* v008 can finish drawing the pause icon before setting 0x08
               at 0xac40, with no later frame. Only accept that transition
               on this exact movie. The published frame remains immutable. */
            if(frozen->mode==6 && where>>16==0x0403 &&
               place()==(where|0x08000000))where|=0x08000000;
            /* A short local Play can be ignored without any redraw. A
               new request may rebind the same idle thumbnail after input
               settles. Old packets and queued taps keep their old stamp. */
            if(frozen->mode==6 && stamp!=epoch && when-last_contact>=25 &&
               !last_buttons && where==place() && available(6))
                stamp=epoch;
#endif
            u32 lock=posted || stamp!=epoch || !available(frozen->mode) ||
                     where!=place() || result==PENDING;
            status[5]=HEIGHT|(frozen->mode<<16)|(lock<<24);
            status[6]=TICKS*10;
            status[7]=command;
            status[8]=0x0003ff00|result;
            u32 taps=lock?0:allowed(frozen->mode,where);
            status[8]|=(0x80 | taps)<<24;
#ifdef HM_REMOTE_CANDIDATE
            /* The v008 menu pulses the selected icon. Its full pixel sum
               changes even with the cursor still. Name the selection from
               this same frozen frame, never from a later live cursor. */
            status[9]=frozen->mode==2 && frozen->where>=1 && frozen->where<=3
                ? (0x31534d00u | frozen->where) : 0;
            status[10]=0x31564e48; /* HNV1, navigation with an explicit allowlist */
            /* Keep a gesture bound to the displayed file and playback
               state while the pixels of a playing movie keep changing. */
            status[11]=frozen->mode==6?where:0;
            status[12]=0x31534b48; /* HKS1 */
            status[13]=shortcuts(frozen->mode,taps);
            status[14]=frozen->mode==2 && taps==0x1e && files_ready()?FILES_MAGIC:0;
#endif
            status[15]=checksum(status,60);
            return answer(status,64);
        }
        if(type==0x56c0 && frozen && value==(frame&65535) && idx<50 && size==512)
            return answer(frozen->data+idx*128,512);
    }
    CALL0(0x8887c);
}

static void bus(u32 event){
    if(event==3){
        /* The controller may complete configuration itself. The disk
           handler would start bulk traffic on nonexistent endpoints. */
        if(!configured)configure(1);
        return;
    }
    if(event==2)configure(0);
    ((void(*)(u32))0x2adfc)(event);
}

/* Record intent on the first observation of USB power. The regular
   debouncer still decides when to post the cable event to the USB task. */
static int held_up(void){return buttons()==16;}
static __attribute__((noinline)) int idle_menu(void){
    return SCREEN==0x10d && !busy && !usb_shot && USABLE;
}
#ifdef HM_REMOTE_CANDIDATE
/* The existing long-Up event runs on the key scanner. Offer one connection
   without having to grip the button while inserting a cable. Never save a
   request on the card or switch modes on a connected host. */
void remote_arm(void){
    if(pool && choice==IDLE && idle_menu() && held_up() &&
       !(RAM32(0xd0000068)&4))armed=TICKS;
}
#endif
void remote_cable(int dc){
#ifdef HM_REMOTE_CANDIDATE
    if(!dc && PLUG_TICK){ ++DROPS; PLUG_TICK=0; }
    if(dc && !PLUG_TICK)PLUG_TICK=TICKS;
#endif
    if(!pool)return;
#ifdef HM_REMOTE_CANDIDATE
    if(armed){
        /* Preserve the invitation across any cable chatter before the
           original 18-sample USB debounce accepts the connection. */
        if(!idle_menu() ||
           (!dc && TICKS-armed>=2000) || (buttons()&~16u))armed=0;
        else if(dc && choice==IDLE)choice=ARMED;
    }
#endif
    if(choice==MIRROR || choice==FILES){
        u32 pressed=buttons();
        if(dc)entry_buttons(pressed);
        else entry=ENTRY_NONE;
        if(!dc || (pressed && pressed!=last_buttons))epoch++;
#ifdef HM_REMOTE_CANDIDATE
        if(pressed || last_buttons)last_contact=TICKS;
        /* Remote can already be configured while the app is closed and
           the LCD sleeps. Repeat the scanner's cable wake (0x7b08) only
           within the same 150-tick window as a fresh gesture. No key
           or display queue call from the USB interrupt. */
        else if(dc && frame && *(volatile u8*)0x10ce42 && TICKS-when<=150){
            *(volatile u8*)0x10ce42=0;
            ((void(*)(int))0x23154)(1);
        }
#endif
        last_buttons=pressed;
    }
    if(!dc){
        if(choice!=MIRROR && choice!=FILES)choice=IDLE;
        return;
    }
    if(choice==IDLE)
        choice=idle_menu() && held_up()?SELECTED:NORMAL;
}

#ifdef HM_REMOTE_CANDIDATE
/* One normal (non-Remote) handshake. v008 clears its request byte
   at entry and tears down its provisional controller before returning. */
static __attribute__((noinline)) int normal_probe(void){
    RESETS=RESET_TICK=0;
    RAM32(0x6a8c)=(u32)probe_bus;
    probes[9]=TICKS;
    int ret=((int(*)(void))0x655c)();
    probes[10]=TICKS;
    RAM32(0x6a8c)=0x2adfc;
    probes[14]=ret;
    if(!*(volatile u8*)0x10c4b0){
        /* v008 normally withdraws its USB connection in the SETUP
           callback at 0x652c. On timeout it only turns off interrupts.
           Leave a real gap before retrying instead of reinitializing a
           controller that still presents the earlier connection. */
        if(session && !ret)CALL0(0x8a170);
        probes[1]++;
        for(u32 i=2;i<8;i++)probes[i]=probes[i+6];
    }
    return ret;
}

/* The Fairphone missed setup after an immediate reset in both Menu and
   Gallery. Allow one more native handshake in that exact case, only for
   the same stationary cursor. Never override a successful setup.
   User input, camera activity or even a short power drop cancels it. */
static u32 retry_target(void){
    if(choice!=NORMAL || busy || saving_state || usb_shot || !USABLE || buttons() || posted ||
       !(RAM32(0xd0000068)&4) || *(volatile u8*)0x10c4b0)return 0;
    if(SCREEN==0x10d)return place();
    if(SCREEN!=0x104 || *(volatile u8 *)(RAM32(0x91a4)+4))return 0;
    u32 file=gallery_place();
    return file>>24?0:file;
}
#endif

/* Use the native controller and its own task. */
static int probe(void){
#ifdef HM_REMOTE_CANDIDATE
    /* A low sample can follow an accepted attach before the USB task
       handles it. An outstanding invitation is never a disk request. */
    if(choice==IDLE && armed)return 0;
#endif
    if(choice==NORMAL || choice==IDLE){
#ifdef HM_REMOTE_CANDIDATE
        u32 drops=DROPS, input=epoch;
        u32 retry=session ? retry_target():0;
        int ret=normal_probe();
        if(retry && ret==0 && RESETS==1 && RESET_TICK-probes[9]<=5 &&
           probes[10]-probes[9]>=100 && retry_target()==retry){
            fw_delay(25);
            if(input==epoch && drops==DROPS && retry_target()==retry)return normal_probe();
        }
        return ret;
#else
        return ((int(*)(void))0x655c)();
#endif
    }
    int requested=choice==SELECTED && held_up();
#ifdef HM_REMOTE_CANDIDATE
    if(choice==ARMED)requested=armed && !(buttons()&~16u);
    armed=0;
#endif
    if(!requested || !idle_menu()){
        choice=LOCKED;
        return 0;
    }
#ifdef HM_REMOTE_TRIAL
    if(!trial_identity()){
        choice=LOCKED;
        return 0;
    }
#endif
#ifdef HM_REMOTE_CANDIDATE
    int switching=0;
#endif
    choice=MIRROR;
    configured=0;
    forget();
    session=TICKS|1;
    CALL0(0x89f5c);
    /* Use the same direct control dispatch as the provisional probe.
       Neither file-transfer nor webcam task queues exist in this mode. */
    ((void(*)(int))0x89f50)(1);
    REGISTER(0,(u32)setup,0x2ad0c,(u32)receive_press);
    REGISTER(4,(u32)bus,0,0);
    if(((int(*)(void))0x89f7c)()!=-1){
        CALL0(0x8a1f4);
        if(((int(*)(u32))0x89eac)(0xe00a8)!=-1){
            entry=ENTRY_HELD;
            while(((int(*)(void))0x6d5c)()){
#ifdef HM_REMOTE_CANDIDATE
                if(choice==FILES){
                    switching=1;
                    fw_delay(25); /* Complete the outgoing control transfer. */
                    break;
                }
#endif
                dispatch();
                fw_delay(2);
            }
            CALL0(0x89f00);
#ifdef HM_REMOTE_CANDIDATE
            /* Remote has no native SETUP handoff. Release the port on
               unplug, before the next attach can start a storage probe. */
            CALL0(0x8a170);
#endif
        }
    }
    ((void(*)(int))0x89f50)(0);
    REGISTER(0,0,0,0);
    REGISTER(4,0,0,0);
    CALL0(0x2b0c0);
    entry=ENTRY_NONE;
    configured=0;
    forget();
    latest=0;
#ifdef HM_REMOTE_CANDIDATE
    if(switching){
        /* The native controller is released. The gap allows re-enumeration.
           forget() advanced the input stamp once. Any other input, a drop
           in power or a changed Menu cancels the one native probe. */
        fw_delay(25);
        if(epoch==stamp+1 && files_ready() && place()==(status[9]&255)){
            choice=LOCKED;
            return normal_probe();
        }
    }
    /* The cable can come back before the next button scan. Record an
       already-low supply now, after the Remote controller has stopped. */
    choice=(RAM32(0xd0000068)&4)?LOCKED:IDLE;
#else
    choice=LOCKED;
#endif
    return 0;
}

void remote_prepare(void){
    if(RAM32(0x36a00)!=branch(0x36a00,0x655c) || RAM32(0x16368)!=branch(0x16368,0x153cc) ||
       RAM32(0x119980) || NATIVE_USB ||
#ifdef HM_REMOTE_CANDIDATE
       /* Includes the scanner's data base literal, reset and timeout paths. */
       hash32((const u8*)0x7334,868)!=0xe3f7f27d ||
       RAM32(0x89e08)!=0xd1100000 ||
       hash32((const u8*)0x23154,612)!=0x158e0ccd ||
       hash32((const u8*)0x8a170,20)!=0x8696a655 ||
       RAM32(0x6a8c)!=0x2adfc || RAM32(0x6a84)!=0x10c4b0 ||
#endif
       hash32((const u8*)0x655c,276)!=0xfb76712e ||
       hash32((const u8*)0x153cc,64)!=0x1bd0283e ||
       hash32((const u8*)0x2ae98,84)!=0xd1a4be59 ||
       hash32((const u8*)0x2ad0c,356)!=0xd1f1d25f ||
       hash32((const u8*)0x2ac84,40)!=0xbc6ac647 ||
       hash32((const u8*)0x888e0,200)!=0xa4fdf788 ||
       hash32((const u8*)0x889a8,224)!=0x1268930a ||
       hash32((const u8*)0x89f50,12)!=0x72147659 ||
       hash32((const u8*)0x2aa04,56)!=0x65a8c917 ||
       hash32((const u8*)0x89eac,44)!=0xd1b3f107 ||
       hash32((const u8*)0x89f7c,496)!=0x8e402d03 ||
       hash32((const u8*)0x8a1f4,64)!=0x9afb170b ||
       hash32((const u8*)0x89f00,36)!=0x73cd277b)return;
    /* The three slots and checksum table live as long as the USB hooks.
       Allocate once before publishing either hook. */
    pool=fw_malloc(3*sizeof(Shot)+256*sizeof(u32));
    if(!pool)return;
    crc=(u32*)(pool+3);
    for(u32 i=0;i<256;i++){
        u32 v=i;
        for(u32 k=0;k<8;k++)v=(v>>1)^((v&1)?0xedb88320u:0);
        crc[i]=v;
    }
    RAM32(0x36a00)=branch(0x36a00,(u32)probe);
    RAM32(0x16368)=branch(0x16368,(u32)remote_display);
    log_printf("Remote available.\r\n");
}
