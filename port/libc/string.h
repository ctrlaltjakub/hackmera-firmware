#ifndef HM_STRING_H
#define HM_STRING_H
#include <stddef.h>
void *memcpy(void *,const void *,size_t);
void *memset(void *,int,size_t);
void *memmove(void *,const void *,size_t);
int memcmp(const void *,const void *,size_t);
char *strchr(const char *,int);
size_t strlen(const char *);
#endif
