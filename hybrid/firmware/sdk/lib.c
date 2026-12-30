#include <stdarg.h>
#include "fw.h"

void *memcpy(void *d, const void *s, unsigned n);

/* This build logs counts only. There are no per-simulation entries. */
#ifdef HM_REMOTE_CANDIDATE
/* The startup record and first-input line fit in 320 bytes. Leave
   space for later diagnostics and keep the module within 64 KiB. */
static char log_buf[704];
#else
static char log_buf[1024];
#endif
static int log_len;

/* Formats one entry with the firmware's sprintf. Up to four word-sized arguments. */
void hm_log(const char *fmt, ...)
{
    va_list ap;
    u32 a, b, c, d;
    if (log_len > (int)sizeof(log_buf) - 160) return;
    va_start(ap, fmt);
    a = va_arg(ap, u32); b = va_arg(ap, u32); c = va_arg(ap, u32); d = va_arg(ap, u32);
    va_end(ap);
    log_len += fw_sprintf(log_buf + log_len, fmt, a, b, c, d);
}

#ifdef HM_REMOTE_CANDIDATE
/* Truncating a file on v008 can leave the second FAT stale. Keep the
   allocation for ordinary reports and settings. Refusals must remain
   exact and unpadded. A size query failure must never cause truncation. */
int fw_slot(const char *path,unsigned limit,unsigned *length)
{
    int fd = limit ? fw_open(path, 2) : -1;  /* existing, read/write */
    if(fd >= 0){
        u32 st[16];
        int error = ((int (*)(int, void *))FW_FSTAT)(fd, st);
        if(!error && st[1]<=limit){
            if(length && *length<st[1])*length=st[1];
            return fd;
        }
        if(fw_close(fd) || error)return -1;
    }
    return fw_open(path, O_CREATE_TRUNC_RW);
}

static int identical(int fd,unsigned n)
{
    char b[32];
    const char *p=log_buf;
    while(n){
        int count=n<sizeof(b)?n:sizeof(b);
        if(fw_read(fd,b,count)!=count)return 0;
        for(int j=0;j<count;j++)if(b[j]!=*p++)return 0;
        n-=count;
    }
    return fw_read(fd,b,1)==0;
}

void log_flush(enum LogReport report)
{
    unsigned n=log_len;
    const char *path="C:\\HACKLOG.TXT";
    int fd=fw_slot(path,report==LOG_REFUSED?0:512,&n);
    if(fd<0)return;
    for(unsigned i=log_len;i<n;i++)log_buf[i]=' ';
    /* Write a report the reader rejects. Flush, reopen and compare the
       entire report before publishing the initial letter on this handle.
       The SD controller may still retain old data after power loss. A
       report alone is never evidence that the new build is running. */
    char first=log_buf[0];
    log_buf[0]='!';
    int ok=fw_write(fd,log_buf,n)==(int)n;
    fw_delay(5);
    if(fw_close(fd)==0 && ok && hm_stage_commit(report!=LOG_FOLLOW_UP))
        fd=fw_open(path,2);
    else fd=-1;
    if(fd>=0)ok=identical(fd,n);
    log_buf[0]=first;
    if(fd<0)return;
    if(ok && ((int (*)(int,int,int))FW_LSEEK)(fd,0,0)==0)
        fw_write(fd,log_buf,1);
    fw_delay(5);
    fw_close(fd);
}
#else
void log_flush(void)
{
    int fd = fw_open("C:\\HACKLOG.TXT", O_CREATE_TRUNC_RW);
    if (fd < 0) return;
    fw_write(fd, log_buf, log_len);
    fw_delay(5);  /* the firmware waits like this before closing written files */
    fw_close(fd);
}
#endif

int patch32(u32 addr, u32 expect, u32 value)
{
    if (RAM32(addr) != expect) {
        log_printf("  skip 0x%05x: expected 0x%08x, found 0x%08x\r\n", addr, expect, RAM32(addr));
        return 0;
    }
    RAM32(addr) = value;
    return 1;
}

static char cfg_buf[6144];   /* HACK.INI is about 5.3 KB; a longer file is read but never written back */
static int cfg_len, cfg_cut;   /* cfg_cut: the file did not fit, so never write it back */

void cfg_load(void)
{
    int fd = fw_open("C:\\HACK.INI", O_RDONLY);
    if (fd < 0) {
        log_printf("no HACK.INI, using defaults\r\n");
        return;
    }
    cfg_len = fw_read(fd, cfg_buf, sizeof(cfg_buf) - 1);
    fw_close(fd);
    if (cfg_len < 0) cfg_len = 0;
    cfg_buf[cfg_len] = 0;
    log_printf("read HACK.INI (%d bytes)\r\n", cfg_len);
    if (cfg_len == (int)sizeof(cfg_buf) - 1) {
        cfg_cut = 1;
        log_printf("WARNING: HACK.INI is too long; settings after %d bytes are ignored, and "
                   "changes made on the camera are not saved\r\n", cfg_len);
    }
}

static int is_space(char c) { return c == ' ' || c == '\t'; }

static int lower(char c) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }

/* True if s (up to a space, '#', or line end) equals word, ignoring case. */
static int word_is(const char *s, const char *word)
{
    while (*word && lower(*s) == *word) s++, word++;
    return !*word && (!*s || is_space(*s) || *s == '\r' || *s == '\n' || *s == '#');
}

/* Returns the text after "name =" on the matching line, or 0. */
static const char *cfg_find(const char *name)
{
    const char *p = cfg_buf, *end = cfg_buf + cfg_len;
    while (p < end) {
        const char *line = p, *n = name;
        while (p < end && *p != '\n') p++;
        p++;
        while (is_space(*line)) line++;
        while (*n && lower(*line) == *n) line++, n++;
        if (*n) continue;
        while (is_space(*line)) line++;
        if (*line++ != '=') continue;
        while (is_space(*line)) line++;
        return line;
    }
    return 0;
}

/* Parses a decimal number at *s, advancing it; returns 0 if there is none. */
static int parse_num(const char **s, int *out)
{
    const char *p = *s;
    int neg = *p == '-', v = 0;
    if (neg || *p == '+') p++;
    if (*p < '0' || *p > '9') return 0;
    while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
    *out = neg ? -v : v;
    *s = p;
    return 1;
}

int cfg_int(const char *name, int def)
{
    const char *line = cfg_find(name);
    int v;
    if (!line) return def;
    if (word_is(line, "on") || word_is(line, "yes") || word_is(line, "true")) return 1;
    if (word_is(line, "off") || word_is(line, "no") || word_is(line, "false")) return 0;
    return parse_num(&line, &v) ? v : def;
}

int cfg_word(const char *name, const char *words, int stride, int n, int def)
{
    const char *line = cfg_find(name);
    int i, v;
    if (!line) return def;
    for (i = 0; i < n; i++)
        if (word_is(line, words + i * stride)) return i;
    return parse_num(&line, &v) ? v : def;
}

int cfg_ints(const char *name, int *out, int n)
{
    const char *line = cfg_find(name);
    int i = 0;
    if (!line) return 0;
    while (i < n) {
        while (is_space(*line) || *line == ',') line++;
        if (!parse_num(&line, &out[i])) break;
        i++;
    }
    return i;
}

static void move_bytes(char *dst, const char *src, int n)
{
    if (dst < src) {
        while (n-- > 0) *dst++ = *src++;
    } else {
        dst += n;
        src += n;
        while (n-- > 0) *--dst = *--src;
    }
}

/* Finds the line setting name (commented out with '#' if commented); end gets the line end. */
static char *cfg_line(const char *name, int commented, char **end)
{
    char *p = cfg_buf, *stop = cfg_buf + cfg_len;
    while (p < stop) {
        char *line = p, *q = p;
        const char *n = name;
        while (p < stop && *p != '\n') p++;
        while (is_space(*q)) q++;
        if (commented && *q++ != '#') {
            p++;
            continue;
        }
        while (*n && lower(*q) == *n) q++, n++;
        if (!*n && (is_space(*q) || *q == '=')) {
            *end = p > line && p[-1] == '\r' ? p - 1 : p;
            return line;
        }
        p++;
    }
    return 0;
}

int cfg_set(const char *name, const char *value)
{
    char text[96], *end, *line;
    int len, fd;
    if (cfg_cut) return 0;              /* writing back would drop the part that was not read */
    len = fw_sprintf(text, "%s = %s", name, value);

    line = cfg_line(name, 0, &end);
    if (!line) line = cfg_line(name, 1, &end);
    if (line) {
        int delta = len - (int)(end - line);
        if (cfg_len + delta >= (int)sizeof(cfg_buf)) return 0;
        move_bytes(end + delta, end, cfg_buf + cfg_len - end);
        memcpy(line, text, len);
        cfg_len += delta;
    } else {
        if (cfg_len + len + 2 >= (int)sizeof(cfg_buf)) return 0;
        if (cfg_len && cfg_buf[cfg_len - 1] != '\n') cfg_buf[cfg_len++] = '\n';
        memcpy(cfg_buf + cfg_len, text, len);
        cfg_len += len;
        cfg_buf[cfg_len++] = '\n';
    }
    cfg_buf[cfg_len] = 0;

    fd = fw_open("C:\\HACK.INI", O_CREATE_TRUNC_RW);
    if (fd < 0) return 0;
    fw_write(fd, cfg_buf, cfg_len);
    fw_delay(5);
    fw_close(fd);
    return 1;
}

/* GCC may emit calls to these even with -ffreestanding. */
void *memset(void *s, int c, unsigned n)
{
    unsigned char *p = s;
    while (n--) *p++ = (unsigned char)c;
    return s;
}

void *memcpy(void *d, const void *s, unsigned n)
{
    unsigned char *dp = d;
    const unsigned char *sp = s;
    while (n--) *dp++ = *sp++;
    return d;
}
