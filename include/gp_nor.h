#ifndef HM_GP_NOR_H
#define HM_GP_NOR_H
#include "boot.h"
#include "internal.h"

/* Standalone reader. The caller must own the controller and run from RAM
 * throughout. Never share this with a live storage task or execute in place. */
enum { NOR_BYTES=2*1024*1024, NOR_PAGE=256 };
typedef struct {
    u32 jedec;
    bool active;
} GpNor;

/* Silence, unstable identification, a busy part and an unsupported density
 * all leave the reader inactive. No programming or unprotect capability. */
bool gp_nor_begin(GpNor *chip,bool owned);
void gp_nor_end(GpNor *chip);
bool gp_nor_read(GpNor *chip,unsigned offset,void *buffer,unsigned n);
Banks gp_bank_reader(GpNor *chip);
Internal gp_pocket_reader(GpNor *chip);
#endif
