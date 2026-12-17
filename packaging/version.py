"""Write the details Windows shows for putback.exe (Task Manager, Properties): python packaging/version.py v1.2.3 OUT"""
import re, sys
from pathlib import Path

text = sys.argv[1] if len(sys.argv) > 1 else ""
nums = ([int(x) for x in re.findall(r"\d+", text)] + [0, 0, 0, 0])[:4]
version = ".".join(map(str, nums[:3]))
fields = {"CompanyName": "9kkd", "FileDescription": "putback", "FileVersion": version, "InternalName": "putback",
          "LegalCopyright": "MIT license", "OriginalFilename": "putback.exe", "ProductName": "putback",
          "ProductVersion": version}
Path(sys.argv[2]).write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={tuple(nums)}, prodvers={tuple(nums)}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [{', '.join(f'StringStruct({k!r}, {v!r})' for k, v in fields.items())}])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
