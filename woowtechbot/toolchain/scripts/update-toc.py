import sys, time
import uno
from com.sun.star.beans import PropertyValue
src, dst, pipe = sys.argv[1:4]
def prop(name, value):
    p = PropertyValue(); p.Name = name; p.Value = value; return p
local = uno.getComponentContext()
resolver = local.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", local)
ctx = None
for _ in range(240):
    try:
        ctx = resolver.resolve(f"uno:pipe,name={pipe};urp;StarOffice.ComponentContext"); break
    except Exception:
        time.sleep(0.25)
if ctx is None:
    sys.exit("LibreOffice did not start")
desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
doc = desktop.loadComponentFromURL(uno.systemPathToFileUrl(src), "_blank", 0, (prop("Hidden", True),))
if doc is None:
    sys.exit("could not open " + src)
indexes = doc.getDocumentIndexes()
for i in range(indexes.getCount()):
    indexes.getByIndex(i).update()
doc.getTextFields().refresh()
for i in range(indexes.getCount()):  # page numbers settle after the first layout
    indexes.getByIndex(i).update()
count = indexes.getCount()  # read before close(): the document object is gone afterwards
ext = dst.rsplit(".", 1)[-1].lower()
filt = {"docx": "MS Word 2007 XML", "odt": "writer8", "doc": "MS Word 97", "pdf": "writer_pdf_Export"}.get(ext, "MS Word 2007 XML")
doc.storeToURL(uno.systemPathToFileUrl(dst), (prop("FilterName", filt),))
doc.close(True)
print(f"updated {count} index(es)")
try:
    desktop.terminate()
except Exception:
    pass
