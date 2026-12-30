from pathlib import Path
import zlib
from PIL import Image
for stem, expected in [('hd',(1280,720)),('small',(320,240))]:
    with Image.open(f'build/{stem}.jpg') as photo:
        photo.load()
        assert photo.size==expected
        assert photo.getpixel((0,20))[0]<50
        assert photo.getpixel((photo.width-1,20))[0]>200
p=Path('build/info.bin').read_bytes()
assert len(p)==64 and p[:4]==b'HMU1' and zlib.crc32(p[:60])==int.from_bytes(p[60:],'little')
print('PASS  Independently decoded 720p and 240p MJPEG and verified 64-byte information record')
