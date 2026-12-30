#ifndef HM_FILM_H
#define HM_FILM_H
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef unsigned int u32;
typedef struct {
    int8_t brightness, contrast, shadows, highlights, fade;
    int8_t saturation, warmth, tint, cool, amber;
    int8_t grain, size, vignette, red, green, blue;
} Look;
typedef struct {
    u16 rows[4][1280];
    u8 triple[2880];
    u8 prev[2880];
    u8 lut[3][1024];
} Scratch;
typedef struct {
    int8_t exposure,black,white,mid,toe,shoulder,vibrance,sharp,clarity,denoise;
    int8_t shadow_hue,shadow_tone,light_hue,light_tone,balance,texture;
    int8_t mix[8][3];
} Extra;
_Static_assert(sizeof(Extra)==40,"extended adjustments");
u32 hm_seed(const u8*,int,int);
int hm_seeded(u8*,int,int,const Look*,u32);
int hm_grade(u8*,int,int,const Look*,const Extra*);
int hm_apply(u8 *gp, int w, int h, const Look *look);
int hm_raw(const u8 *raw, u8 *gp, int width, Scratch *scratch);
int hm_scratch(void);
/* Shared by the independent camera viewfinder and still processor. */
void hm_balance(const u8 *raw,Scratch *scratch);
unsigned hm_brightness(unsigned sample);
void hm_from_rgba(const u8 *rgba,u8 *gp,int w,int h);
void hm_to_rgba(const u8 *gp,u8 *rgba,int w,int h);
#endif
