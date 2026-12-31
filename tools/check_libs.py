"""Fails the build if a library in the APK needs another one that is neither in it nor part of Android."""
import zipfile,io,subprocess,tempfile,os,re,sys
z=zipfile.ZipFile(sys.argv[1]); have=set(); need={}
def scan(name,data):
    have.add(name.split('/')[-1])
    with tempfile.NamedTemporaryFile() as f:
        f.write(data); f.flush()
        o=subprocess.run(['readelf','-d',f.name],capture_output=True,text=True).stdout
    for n in re.findall(r'NEEDED.*\[(.*)\]',o): need.setdefault(n,set()).add(name)
for n in z.namelist():
    if n.endswith('.so'): scan(n,z.read(n))
    if n.endswith('.imy'):
        y=zipfile.ZipFile(io.BytesIO(z.read(n)))
        for m in y.namelist():
            if m.endswith('.so'): scan(m,y.read(m))
system={'libc.so','libm.so','libdl.so','liblog.so','libz.so','libandroid.so','libjnigraphics.so'}
missing={n:sorted(v) for n,v in need.items() if n not in have and n not in system}
if missing: sys.exit(f'Missing libraries: {missing}')
print('All libraries are there.')
