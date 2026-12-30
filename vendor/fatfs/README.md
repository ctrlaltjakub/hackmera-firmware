# ChaN FatFs R0.16

[Upstream](https://elm-chan.org/fsw/ff/) and [maintenance patches](https://elm-chan.org/fsw/ff/patches.html). The source files retain ChaN’s copyright and distribution terms. This component is independent of the Hackmera licence. Patches 1 and 2 applied in order. Two local mount checks reject invalid sector and cluster shifts before use, and calculate the exFAT data extent in 64 bits. Newlines and trailing whitespace normalized. Configuration enables formatting, creation dates, file locking, UTF-8 long names, the Unicode table for code page 437, exFAT, GPT reading and a free-space recount. A single event loop owns the filesystem and its static working buffer. Cards have 512-byte logical sectors. Camera writes still use simple 8.3 names.

| Source file | SHA-256 before extraction or application |
| --- | --- |
| [ff16.zip](https://elm-chan.org/fsw/ff/arc/ff16.zip) | 99f7dc1f7e095356e4a9e3dbe29959090d8b948afe2bbc5441e52fdf4b85449e |
| [ff16p1.diff](https://elm-chan.org/fsw/ff/patch/ff16p1.diff) | 7996ddc3135f3d534a8153f7d75d587030e5c8551b003c3b7ee823ffb7fc64bf |
| [ff16p2.diff](https://elm-chan.org/fsw/ff/patch/ff16p2.diff) | 5cd39f1fc299f0f1dec9fa1ce544dc0bc048b2f6eb3b8161476ed20f9cf1e290 |
