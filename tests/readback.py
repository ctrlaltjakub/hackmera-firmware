from pathlib import Path
from PIL import Image, ExifTags

photos = sorted(Path("build").glob("PICT????.JPG"))
assert len(photos) == 14
for path in photos:
    with Image.open(path) as photo:
        photo.load()
        assert photo.size == (1440, 1080)
        meta = photo.getexif()
        assert meta[305] == "Hackmera"
        assert meta[270].startswith("Hackmera2/")
        assert meta.get_ifd(ExifTags.IFD.Exif)[36867] == "2026:12:28 21:30:51"
        identity=meta.get_ifd(ExifTags.IFD.Exif)[42016]
        assert len(identity)==32 and int(identity,16)
        raw=path.with_suffix(".DNG")
        if raw.exists():
            with raw.open("rb") as f:
                h=f.read(1024)
                assert h[832:864]==identity.encode()
                assert h[512:661]==meta[270].encode()
        if path.stem == "PICT0000":
            # Swatches in the fixture are red, amber, magenta, green, blue and violet.
            for position, expected in [(0, 0), (3, 1), (4, 2)]:
                color = photo.getpixel((position * 240 + 120, 400))
                assert max(range(3), key=lambda i: color[i]) == expected, color
print("PASS  Independent JPEG decode and EXIF metadata")
