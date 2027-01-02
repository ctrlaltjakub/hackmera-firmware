/* Based on the v008 RAW request and validation code from EX RAW+.
   Keep the packed frame until the photo completion callback. Develop it into
   the native output buffer. The stock capture task still runs for file and
   gallery bookkeeping, but its later frame is replaced before compression. */
#include "fw.h"
#include "mods.h"

#define fw_shutter ((int (*)(void))FW_PHOTO_SHUTTER)
#define fw_free    ((void (*)(void *))FW_FREE)
#define fw_ticks   ((u32 (*)(void))FW_TICKS)
#define fw_mkdir   ((int (*)(const char *))FW_MKDIR)

static int enabled, raw_on;
int raw_probe_hooked(void) { return enabled; }            /* shutter hook installed (raw_pair) */
int raw_probe_enabled(void) { return enabled && raw_on; } /* save a DNG */
void raw_probe_set(int on) { raw_on = on != 0; }

#if FW_ID_WORD == 0x000DA8E5u
#define V008_OFFLINE
#include "one/pair.c"
#define PAUSE_ONE() fw_delay(1)
#include "one/once.h"
#ifndef FW_MAIN_POOL
#define FW_MAIN_POOL 0x10B094u
#endif
#include "scan.h"

#define irq_off     ((U (*)(void))0xEFA10)   /* returns the old CPSR with IRQ and FIQ masked */
#define irq_restore ((void (*)(U))0xEFA30)
#define SET_WORD(a, v) (*(volatile U *)(a) = (v))
#define CARD_ABSENT (*(volatile unsigned char *)(FW_CARD_STATE + 4) == 0xFF)
#define CTX FW_EDGE_CTX_PTR

enum { STALE_TICKS = 1500, LOG_LINES = 12, LINE = 112, SAMPLE_STRIDE = 1024 };

static Shot shot;
static void *raw_alloc;
static volatile B *raw_block;
static U raw_sample, t_press, t_jpeg, t_developed, t_graded;
static int pending, quarantined, developed, jpeg_only;
static int exposure_mode, exposure_width;
static U shots, pairs, skips;
#ifdef HM_REMOTE_CANDIDATE
_Static_assert((int)LOG_LINES==(int)HM_NOTES && (int)LINE==(int)HM_NOTE_BYTES,"RAW log workspace");
#define lines ((char (*)[LINE])(hm_grade_workspace+1))
#else
static char lines[LOG_LINES][LINE];
#endif
static int line_next, line_count;
int raw_headroom(u32 bytes){
    u32 nodes;
    return pending && largest_gap(&nodes)>=bytes;
}

static void note(const char *fmt, U a, U b, U c, U d)
{
    if(jpeg_only)return;
    fw_sprintf(lines[line_next], fmt, a, b, c, d);
    line_next = (line_next + 1) % LOG_LINES;
    if (line_count < LOG_LINES) line_count++;
}

/* Photo driver and allocator state, for the gallery question. */
static void state_log(const char *label)
{
    u32 nodes = 0; U gap = largest_gap(&nodes);
    U rec = 0;
    for (U i = 0; i < 24; i += 4) rec |= WORD(0x149338 + i);
    fw_sprintf(lines[line_next], "%s b%d r%x m%08x cb%x o%x gap%07x n%d\r\n", (U)label,
               BYTE(0x11033a), rec, RAM32(CTX + 0x10), RAM32(CTX + 0x28), RAM32(CTX + 0x2c),
               gap, nodes);
    line_next = (line_next + 1) % LOG_LINES;
    if (line_count < LOG_LINES) line_count++;
}

static void write_log(void)
{
    char text[160];
    int fd = fw_open("C:\\RAWPAIR.TXT", O_CREATE_TRUNC_RW);
    if (fd < 0) return;
    int n = fw_sprintf(text, "Hackmera %s (%s) RAW+JPEG\r\nshots=%d pairs=%d skipped=%d%s\r\n",
                       (u32)CEX_VERSION, (u32)FW_BUILD_NAME, shots, pairs, skips,
                       (u32)(quarantined ? " RAW OFF (see below)" : ""));
    fw_write(fd, text, n);
    for (int i = 0; i < line_count; i++) {
        const char *s = lines[(line_next - line_count + i + LOG_LINES) % LOG_LINES];
        int len = 0;
        while (s[len]) len++;
        fw_write(fd, s, len);
    }
    fw_delay(5);
    fw_close(fd);
}

static U pattern(U i) { return (i * 0x9E3779B1u) ^ 0x5A5AA5A5u; }

static U sample_hash(void)
{
    U h = 2166136261u;
    for (U i = GUARD; i < GUARD + SIZE; i += SAMPLE_STRIDE)
        h = (h ^ *(volatile U *)(raw_block + i)) * 16777619u;
    return h;
}

static void release(void)
{
    if (raw_alloc && !quarantined) fw_free(raw_alloc);
    raw_alloc = 0;
    raw_block = 0;
    pending = 0;
}

static int clear_record(void)
{
    int ok = 0;
    U cpsr = irq_off();
    if (finished_once(&shot)) {
        for (U i = 0; i < 24; i += 4) SET_WORD(0x149338 + i, 0);
        ok = 1;
    }
    irq_restore(cpsr);
    return ok && unused_record();
}

/* The one-shot sequence with only what must precede the JPEG. Codes match once.h. */
static U fast_once(void)
{
    if (!ready_once()) return 1;
    if (!wait_frames(1, 60) || !ready_once()) return 2;   /* also lets the preview go black */
    if (!dma_prepare(shot.block, NEED)) return 3;
    if (!ready_once()) return 4;
    U clamp = REG(0x208), threshold = REG(0x230);
    if ((clamp & 0x1fff) != 0x1320 || (threshold & 0x9ff) != 0x8a0) return 14;
    shot.state = HELD;
    SET_MODE(0x50000);
    if (WORD(0x1492ec) != 0x50000) return 5;
    ISSUE(&shot);
    U tries = 200;
    while (tries-- && !finished_once(&shot)) PAUSE_ONE();
    if (!finished_once(&shot)) return 6;
    if (!photo_quiet() || !restore_and_check()) return 7;
    if (!finished_once(&shot) || !normal_route() || REG(0x208) != clamp ||
        REG(0x230) != threshold || REG(0x308) != PARK || REG(0x324) != 0 || !calibration_ok())
        return 8;
    if (!sync_cpu(shot.block, NEED)) return 9;
    raw_sample = sample_hash();
    return 0;
}

/* Returns 1 to go on with the JPEG, 0 to skip it. */
static int take_raw(void)
{
    if (quarantined) { skips+=!jpeg_only; return 1; }
    if (pending) {
        if (fw_ticks() - t_press < STALE_TICKS) {
            note("shot %d: previous RAW still waiting, JPEG only\r\n", shots, 0, 0, 0);
            skips+=!jpeg_only;
            return 1;
        }
        note("shot %d: dropped a RAW with no JPEG\r\n", shots, 0, 0, 0);
        release();
    }
    if (CARD_ABSENT || !ready_once()) {
        note("shot %d: camera not ready for RAW, JPEG only\r\n", shots, 0, 0, 0);
        skips+=!jpeg_only;
        return 1;
    }
    raw_alloc = fw_malloc(NEED + 32);
    U a = ((U)raw_alloc + 31) & ~31u;
    if (!raw_alloc || a < 0x1a0000 || a > 0x800000 - NEED) {
        note("shot %d: no memory for RAW (%08x), JPEG only\r\n", shots, (U)raw_alloc, 0, 0);
        if (raw_alloc) fw_free(raw_alloc);
        raw_alloc = 0;
        skips+=!jpeg_only;
        return 1;
    }
    raw_block = (volatile B *)a;
    for (U i = 0; i < NEED / 4; i++) ((volatile U *)a)[i] = pattern(i);
    for (U i = 0; i < sizeof shot; i++) ((B *)&shot)[i] = 0;
    shot.req = (Request){0, 10, 0, 0, 1280, HEIGHT, 0, a + GUARD, 0, 0};
    shot.block = raw_block;
    shot.state = ARMED;

    U result = fast_once();
    if (result == 0) {
        pending = 1;
        if (!clear_record()) {
            quarantined = 1;
            note("shot %d: record not cleared, RAW off after this\r\n", shots, 0, 0, 0);
        }
        return 1;
    }
    if (result <= 4 || result == 14) {          /* nothing was requested */
        note("shot %d: RAW not started (code %d), JPEG only\r\n", shots, result, 0, 0);
        release();
        skips+=!jpeg_only;
        return 1;
    }
    quarantined = 1;                            /* after the mode switch: keep the buffer */
    pending = 0;
    skips+=!jpeg_only;
    int route = normal_route() && photo_quiet();
    note("shot %d: RAW failed (code %d), JPEG %s\r\n", shots, result,
         (U)(route ? "taken" : "skipped, power off"), 0);
    return route;
}


static int pair_shutter(void)
{
    if (pending || (raw_on && quarantined) || busy) {notice=90; return -1;}
    t_press=fw_ticks();
    record_start(t_press);
    /* A high-detail JPEG needs the same packed frame, independently of
       whether the photographer asked to keep it. Latch that choice here. */
    jpeg_only=!raw_on;
    if(jpeg_only && (!detail_requested() || quarantined))return fw_shutter();
    if(!jpeg_only)shots++;
    busy=1; developed=0;
    t_jpeg=t_developed=t_graded=t_press;
    if(!jpeg_only && shots<=2)state_log("before");
    int lamp=hm_flash((const volatile u8 *)RAM32(0x1e184));
    if(lamp) LIGHT(1,2);
    int ok=take_raw();
    if(lamp) LIGHT(0,2);
    if(!ok || !pending) {
        /* take_raw only reports success without a frame if the original
           path is safe. Keep JPEG shooting available on a tight heap. */
        if(jpeg_only && ok){busy=0;return fw_shutter();}
        notice=90;
        if(!jpeg_only){write_log();hm_commit();}
        busy=0;
        return -1;
    }
    int r=fw_shutter();
    if(r<0) {release();busy=0;notice=90;}
    return r;
}
static int photo_number(void)
{
    static const char prefix[] = "C:\\DCIM\\PICT";
    const volatile char *p = (const volatile char *)FW_PHOTO_PATH;
    int i, n = 0;
    for (i = 0; prefix[i]; i++) if (p[i] != prefix[i]) return -1;
    for (p += i, i = 0; i < 4; i++, p++) {
        if (*p < '0' || *p > '9') return -1;
        n = n * 10 + (*p - '0');
    }
    return n;
}

/* Integrity checks moved off the shutter path. 0 = good. */
static U verify(void)
{
    if (!sync_cpu(raw_block, NEED)) return 9;
    if (sample_hash() != raw_sample) return 11;          /* written after completion */
    volatile U *w = (volatile U *)raw_block;
    for (U i = 0; i < GUARD / 4; i++)
        if (w[i] != pattern(i) || w[(GUARD + SIZE) / 4 + i] != pattern((GUARD + SIZE) / 4 + i))
            return 12;
    for (U i = GUARD / 4; i < (GUARD + HEIGHT * ROW) / 4; i += 8) {
        U j = 0;
        while (j < 8 && w[i + j] == pattern(i + j)) j++;
        if (j == 8) return 13;
    }
    return 0;
}

#define HM_DNG_DEFINE
#include "dng_header.h"

static void put32(B *b, U off, U v)
{
    for (int i = 0; i < 4; i++) b[off + i] = v >> (8 * i);
}


/* Only a small strip is needed for writing 16-bit DNG samples. */
static int save_raw(int number) {
    char name[28];
    B *head=fw_malloc(20480);
    if(!head)return 0;
    for(U i=0;i<DNG_HEADER_LEN;i++)head[i]=dng_header[i];
    /* TIFF ImageDescription records the actual source geometry and recipe.
       Names are camera-safe ASCII. Never bake film processing into the DNG strip. */
    B *label=head+DNG_FILM_OFF;
    if(exposure_width==960){label[10]='9';label[11]='6';}
    label[14]='0'+exposure_mode/10;label[15]='0'+exposure_mode%10;
    if(exposure_mode>=12 && exposure_mode<12+config.count){
        const Film *film=&config.list[exposure_mode-12];
        for(int i=0;i<19 && film->name[i];i++)label[17+i]=film->name[i];
        const char digits[]="0123456789abcdef";
        for(int i=0;i<56;i++){
            B n=i<16?((const B *)&film->look)[i]:((const B *)&grades[exposure_mode-12])[i-16];
            label[37+2*i]=digits[n>>4];label[38+2*i]=digits[n&15];
        }
    }
    const B *pixels=(const B*)raw_block+GUARD;
    U r=0,g=0,b=0;
    for(int y=0;y<720;y+=16) for(int x=0;x<1280;x+=16) {
        const B *p=pixels+y*ROW+(x>>2)*5;
        int bb=p[0]+((p[1]&3)<<8);
        int gg=(p[1]>>2)+((p[2]&15)<<6);
        p+=ROW;
        gg=(gg+p[0]+((p[1]&3)<<8))/2;
        int rr=(p[1]>>2)+((p[2]&15)<<6);
        if(gg>20&&gg<972&&bb<972&&rr<972){r+=rr;g+=gg;b+=bb;}
    }
    if(r>1000&&g>1000&&b>1000){
        put32(head,DNG_NEUTRAL_OFF,r*1000/g*1000);
        put32(head,DNG_NEUTRAL_OFF+16,b*1000/g*1000);
    }
    fw_sprintf(name,"C:\\RAW\\PICT%04d.DNG",number);
    int fd=create_new(name);
    if(fd<0 && fw_mkdir("C:\\RAW")>=0)fd=create_new(name);
    int ok=fd>=0 && fw_write(fd,head,DNG_HEADER_LEN)==DNG_HEADER_LEN;
    for(int y=0;ok&&y<720;y+=8) {
        u16 *q=(u16*)head;
        const B *p=pixels+y*ROW;
        for(int i=0;i<ROW*8/5;i++,p+=5,q+=4){
            q[0]=p[0]+((p[1]&3)<<8);q[1]=(p[1]>>2)+((p[2]&15)<<6);
            q[2]=(p[2]>>4)+((p[3]&63)<<4);q[3]=(p[3]>>6)+(p[4]<<2);
        }
        ok=fw_write(fd,head,20480)==20480;
    }
    if(fd>=0){fw_delay(5);ok=fw_close(fd)==0 && ok;}
    fw_free(head);
    return ok;
}
int raw_develop(u8 *buf,int w,int h) {
    if(!pending)return 0;
    t_jpeg=fw_ticks();
    if(!((w==800 && h==600)||(w==960 && h==720))||!buf||verify()) {notice=90;return 0;}
    Scratch *s=fw_malloc(sizeof(Scratch));
    if(!s){notice=90;return 0;}
    exposure_mode=active;exposure_width=w;
    developed=hm_raw((const u8*)raw_block+GUARD,buf,w,s);
    fw_free(s);
    t_developed=fw_ticks();
    note("shot %d: width %d develop %dms ok %d\r\n",shots,w,(t_developed-t_jpeg)*10,developed);
    return developed;
}
void raw_graded(void){if(pending)t_graded=fw_ticks();}
void raw_probe_finish(u32 status) {
    if(!pending)return;
    U t_record=fw_ticks();
    int n=photo_number();
    U bad=verify();
    if(bad && bad!=13)quarantined=1;
    if(jpeg_only){
        if(bad || status)notice=90;
        release();
        return;
    }
    int ok=!bad && n>=0 && developed && save_raw(n);
    if(!ok || status)notice=90;
    else pairs++;
    U t_saved=fw_ticks();
    if(developed)note("prepare %dms grade %dms jpeg+record %dms verify+dng %dms\r\n",
        (t_jpeg-t_press)*10,(t_graded-t_developed)*10,(t_record-t_graded)*10,(t_saved-t_record)*10);
    note("PICT%04d: dng %d jpg %d total %dms\r\n",n,ok,!status,(t_saved-t_press)*10);
    release();
    write_log();
}
#ifdef HM_DIRECT_BENCH
#include "direct.h"
#endif
void raw_probe_apply(void) {
    if(WORD(0x107260)!=0x149338 || WORD(0xde760)!=0xda8e5)return;
    u32 site=FW_PHOTO_SHUTTER_CALL;
    enabled=patch32(site,FW_WORD_PHOTO_SHUTTER_CALL,branch(site,(u32)pair_shutter));
    raw_on=state.raw;
#ifdef HM_DIRECT_BENCH
    if(enabled)direct_install();
#endif
}
#else
int raw_develop(u8 *buf,int w,int h){(void)buf;(void)w;(void)h;return 0;}
void raw_graded(void){}
void raw_probe_finish(u32 status){(void)status;}
void raw_probe_apply(void){}
#endif
