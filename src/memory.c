/* ARM GCC emits these calls even when assigning ordinary C structures. */
#include <stddef.h>
#if !__STDC_HOSTED__
void *memcpy(void *dest,const void *src,size_t len) {
    unsigned char *p=dest;
    const unsigned char *q=src;
    while(len--) *p++=*q++;
    return dest;
}
void *memset(void *dest,int value,size_t len) {
    unsigned char *p=dest;
    while(len--) *p++=value;
    return dest;
}
void *memmove(void *dest,const void *src,size_t len) {
    unsigned char *p=dest;
    const unsigned char *q=src;
    if(p<q) return memcpy(dest,src,len);
    while(len) { --len; p[len]=q[len]; }
    return dest;
}
#endif
#if !__STDC_HOSTED__
int memcmp(const void *a,const void *b,size_t n) {
    const unsigned char *p=a,*q=b;
    while(n--) {
        int d=*p++-*q++;
        if(d) return d;
    }
    return 0;
}
char *strchr(const char *s,int value) {
    do {
        if(*s==(char)value) return (char *)s;
    } while(*s++);
    return NULL;
}
size_t strlen(const char *s) {
    const char *p=s;
    while(*p) ++p;
    return (size_t)(p-s);
}
#endif
